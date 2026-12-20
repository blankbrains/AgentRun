from __future__ import annotations

import copy
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

import yaml

from ..config import Settings
from ..engine.tools import PLAN_TOOL_NAME, READ_ONLY_TOOLS, TOOL_DEFINITIONS
from ..prompts import resolve_system_prompt
from ..runtime_config import DEFAULT_RUN_CONFIG, deep_merge, normalize_run_config
from .hooks import HookBus
from .plan import PlanTool
from .plugins import EmitEvent, LoadedPlugins, PluginContext, load_plugins
from .policies import (
    DEFAULT_PROTECTED_PATHS,
    ApprovalPolicy,
    LoopGuardPolicy,
    ParallelismPolicy,
    PermissionPolicy,
    PermissionRule,
    ToolPolicy,
    WhitelistPolicy,
)
from .spec import HarnessConfigError, HarnessSpec

logger = logging.getLogger(__name__)

_ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-(.*?))?\}")
KNOWN_TOOL_NAMES: frozenset[str] = frozenset(
    str(item["function"]["name"]) for item in TOOL_DEFINITIONS
)

# Used only when config/harness.yaml is absent, so the service still boots.
_FALLBACK_CODING_PROFILE: dict[str, Any] = {
    "display_name": "Coding Fix Harness",
    "description": "Built-in Python bug-fix harness (fallback profile).",
    "kind": "coding",
    "tools": sorted(KNOWN_TOOL_NAMES),
    "read_only_tools": sorted(READ_ONLY_TOOLS),
    "plan_tool": True,
    "verification": True,
    "prompt_preset": "coding",
    "approval": {"enabled": False, "tools": ["run_command"]},
    "loop_guard": {"max_repeated_calls": 3, "max_blocks": 3},
    "parallelism": {"read_only": True},
}


def _expand_env(value: Any) -> Any:
    if isinstance(value, str):
        return _ENV_PATTERN.sub(lambda m: os.environ.get(m.group(1), m.group(2) or ""), value)
    if isinstance(value, list):
        return [_expand_env(v) for v in value]
    if isinstance(value, dict):
        return {k: _expand_env(v) for k, v in value.items()}
    return value


def _as_str_list(value: Any, field_name: str, profile: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise HarnessConfigError(f"harness profile '{profile}': '{field_name}' must be a list")
    return [str(item) for item in value if str(item).strip()]


def _build_spec(
    name: str, data: dict[str, Any], default_protected_paths: list[str] | None = None
) -> HarnessSpec:
    if not isinstance(data, dict):
        raise HarnessConfigError(f"harness profile '{name}' must be a mapping")

    tools = _as_str_list(data.get("tools"), "tools", name)
    if not tools:
        tools = sorted(KNOWN_TOOL_NAMES)
    unknown = [t for t in tools if t not in KNOWN_TOOL_NAMES]
    if unknown:
        raise HarnessConfigError(
            f"harness profile '{name}': unknown tool(s) {unknown}; known: {sorted(KNOWN_TOOL_NAMES)}"
        )

    read_only = _as_str_list(data.get("read_only_tools"), "read_only_tools", name)
    if not read_only:
        read_only = [t for t in tools if t in READ_ONLY_TOOLS]
    read_only = [t for t in read_only if t in tools]

    approval_raw = data.get("approval") or {}
    if not isinstance(approval_raw, dict):
        raise HarnessConfigError(f"harness profile '{name}': 'approval' must be a mapping")
    approval_tools = _as_str_list(approval_raw.get("tools"), "approval.tools", name)
    if "tools" not in approval_raw:
        approval_tools = ["run_command"]
    invalid_approval = [t for t in approval_tools if t not in KNOWN_TOOL_NAMES and t != PLAN_TOOL_NAME]
    if invalid_approval:
        raise HarnessConfigError(
            f"harness profile '{name}': approval references unknown tool(s) {invalid_approval}"
        )

    memory_raw = data.get("memory") or {}
    loop_guard_raw = data.get("loop_guard") or {}
    parallelism_raw = data.get("parallelism") or {}
    for key, val in (
        ("memory", memory_raw),
        ("loop_guard", loop_guard_raw),
        ("parallelism", parallelism_raw),
    ):
        if not isinstance(val, dict):
            raise HarnessConfigError(f"harness profile '{name}': '{key}' must be a mapping")

    plugins = _as_str_list(data.get("plugins"), "plugins", name)
    system_prompt = data.get("system_prompt")
    if system_prompt is not None and not isinstance(system_prompt, str):
        raise HarnessConfigError(f"harness profile '{name}': 'system_prompt' must be a string")

    permissions: list[dict[str, Any]] = []
    raw_perms = data.get("permissions") or []
    if not isinstance(raw_perms, list):
        raise HarnessConfigError(f"harness profile '{name}': 'permissions' must be a list")
    for idx, item in enumerate(raw_perms):
        if not isinstance(item, dict):
            raise HarnessConfigError(f"harness profile '{name}': permissions[{idx}] must be a mapping")
        action = str(item.get("action") or "").lower()
        if action not in ("allow", "ask", "deny"):
            raise HarnessConfigError(
                f"harness profile '{name}': permissions[{idx}].action must be allow/ask/deny"
            )
        tool = str(item.get("tool") or "*")
        if tool not in ("*", PLAN_TOOL_NAME) and tool not in KNOWN_TOOL_NAMES:
            raise HarnessConfigError(
                f"harness profile '{name}': permissions[{idx}] references unknown tool '{tool}'"
            )
        path = item.get("path")
        if path is not None and not isinstance(path, str):
            raise HarnessConfigError(f"harness profile '{name}': permissions[{idx}].path must be a string")
        command = item.get("command")
        if command is not None:
            if not isinstance(command, str):
                raise HarnessConfigError(
                    f"harness profile '{name}': permissions[{idx}].command must be a string regex"
                )
            try:
                re.compile(command)
            except re.error as exc:
                raise HarnessConfigError(
                    f"harness profile '{name}': permissions[{idx}].command has invalid regex: {exc}"
                ) from exc
        permissions.append(
            {
                "action": action,
                "tool": tool,
                "path": path,
                "command": command,
                "reason": str(item.get("reason") or ""),
            }
        )

    protected_paths_raw = data.get("protected_paths")
    protected_paths: list[str] | None = None
    if protected_paths_raw is not None:
        protected_paths = _as_str_list(protected_paths_raw, "protected_paths", name)
    elif default_protected_paths is not None:
        protected_paths = list(default_protected_paths)

    return HarnessSpec(
        name=name,
        display_name=str(data.get("display_name") or name),
        description=str(data.get("description") or ""),
        kind=str(data.get("kind") or "generic"),
        tools=tools,
        read_only_tools=read_only,
        plan_tool=bool(data.get("plan_tool", True)),
        verification=bool(data.get("verification", True)),
        memory=dict(memory_raw),
        approval={
            "enabled": bool(approval_raw.get("enabled", False)),
            "tools": approval_tools,
        },
        permissions=permissions,
        protected_paths=protected_paths,
        loop_guard=dict(loop_guard_raw),
        parallelism=dict(parallelism_raw),
        system_prompt=system_prompt,
        prompt_preset=str(data.get("prompt_preset") or "coding"),
        plugins=plugins,
        metadata=dict(data.get("metadata") or {}),
    )


def _load_profiles(settings: Settings) -> tuple[str, dict[str, HarnessSpec], set[str]]:
    path = settings.harness_path
    raw: dict[str, Any] = {}
    if path.exists():
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except Exception as exc:
            raise HarnessConfigError(f"invalid harness config {path}: {exc}") from exc
        raw = _expand_env(raw)
    else:
        logger.warning("harness config %s not found; using built-in coding profile", path)
    profiles_raw = raw.get("profiles") if isinstance(raw, dict) else None
    if not isinstance(profiles_raw, dict) or not profiles_raw:
        profiles_raw = {"coding": dict(_FALLBACK_CODING_PROFILE)}
    default_name = str((raw or {}).get("default_profile") or "coding")
    if default_name not in profiles_raw:
        raise HarnessConfigError(
            f"default harness profile '{default_name}' is not defined in {path}"
        )
    default_protected = raw.get("default_protected_paths") if isinstance(raw, dict) else None
    if isinstance(default_protected, list):
        default_protected_list = [str(p).strip() for p in default_protected if str(p).strip()]
    else:
        default_protected_list = None
    specs = {
        name: _build_spec(name, data, default_protected_list) for name, data in profiles_raw.items()
    }
    # Server-side plugin allowlist: every plugin declared by any profile plus
    # any explicit top-level allowed_plugins entries. Request-time config may
    # only reference plugins from this set, never arbitrary import paths.
    allowed_plugins: set[str] = set()
    for spec in specs.values():
        allowed_plugins.update(spec.plugins)
    top_allowed = raw.get("allowed_plugins") if isinstance(raw, dict) else None
    if isinstance(top_allowed, list):
        allowed_plugins.update(str(item).strip() for item in top_allowed if str(item).strip())
    return default_name, specs, allowed_plugins


def allowed_plugin_specs(settings: Settings) -> set[str]:
    """Plugin specs that request-time configs are allowed to reference."""
    try:
        _, _, allowed = _load_profiles(settings)
    except HarnessConfigError:
        return set()
    if not settings.harness_path.exists():
        return set()
    return allowed


def list_harness_profiles(settings: Settings) -> dict[str, Any]:
    """Public catalog for ``GET /harness/profiles`` (no secrets live in profiles)."""
    default_name, specs, _ = _load_profiles(settings)
    return {
        "default": default_name,
        "profiles": [spec.public_dict() for spec in specs.values()],
    }


@dataclass
class HarnessRuntime:
    """Assembled, ready-to-use harness for one run."""

    spec: HarnessSpec
    config: dict[str, Any]
    system_prompt: str
    allowed_tools: tuple[str, ...]
    approval: ApprovalPolicy
    permissions: PermissionPolicy
    loop_guard: LoopGuardPolicy
    parallelism: ParallelismPolicy
    whitelist: WhitelistPolicy
    plan_tool: PlanTool
    hooks: HookBus
    plugins: LoadedPlugins
    plugin_context: PluginContext
    extra_policies: list[ToolPolicy] = field(default_factory=list)
    max_loop_blocks: int = 3

    @property
    def name(self) -> str:
        return self.spec.name

    @property
    def planning_enabled(self) -> bool:
        return bool((self.config.get("planning") or {}).get("enabled", True))

    @property
    def verification_enabled(self) -> bool:
        return bool((self.config.get("verification") or {}).get("enabled", True))

    @property
    def memory_cfg(self) -> dict[str, Any]:
        return self.config.get("memory") or {}

    @property
    def tools_cfg(self) -> dict[str, Any]:
        return self.config.get("tools") or {}

    @property
    def approval_cfg(self) -> dict[str, Any]:
        return self.config.get("approval") or {}

    def public_dict(self) -> dict[str, Any]:
        data = self.spec.public_dict()
        data["resolved"] = {
            "planning_enabled": self.planning_enabled,
            "verification_enabled": self.verification_enabled,
            "approval": copy.deepcopy(self.approval_cfg),
            "memory_enabled": bool(self.memory_cfg.get("enabled", True)),
            "memory_tool_enabled": bool(self.memory_cfg.get("tool", True))
            and bool(self.memory_cfg.get("enabled", True)),
            "protected_paths": list(self.permissions.protected_paths),
            "permission_rules": len(self.permissions.rules),
            "plugins_loaded": [item["spec"] for item in self.plugins.items],
        }
        return data


async def _noop_emit(event_type: str, payload: dict[str, Any]) -> None:  # pragma: no cover
    return None


def _resolve_overrides(config: dict[str, Any], spec: HarnessSpec) -> dict[str, Any]:
    """Merge a run's config with the active harness profile.

    Security invariant: **the profile is a server-side policy ceiling**. A run
    request may tighten governance (pose more approvals, lower loop thresholds,
    narrow tools) but can never loosen what the profile enforces:

    * approval enabled by profile stays enabled (extra gated tools are allowed);
    * verification required by profile cannot be disabled by the request;
    * write-protected paths, memory write/tool switches disabled by profile
      stay disabled;
    * loop guard repeat threshold and parallelism can only be made stricter.
    """
    effective = copy.deepcopy(config)
    default = DEFAULT_RUN_CONFIG
    hcfg = config.get("harness") if isinstance(config.get("harness"), dict) else {}
    marker = hcfg.get("explicit") if isinstance(hcfg.get("explicit"), list) else None

    def is_explicit(section: str) -> bool:
        if marker is not None:
            return section in marker
        return config.get(section) != default.get(section)

    # --- approval: profile gate cannot be disabled, request can only add tools
    spec_approval = spec.approval or {}
    spec_gate_on = bool(spec_approval.get("enabled", False))
    req_approval = effective.get("approval") if is_explicit("approval") else {}
    req_approval = req_approval if isinstance(req_approval, dict) else {}
    gate_tools: set[str] = set()
    if spec_gate_on:
        gate_tools.update(str(t) for t in (spec_approval.get("tools") or ["run_command"]))
    req_gate_on = bool(req_approval.get("enabled", False))
    if req_gate_on:
        gate_tools.update(str(t) for t in (req_approval.get("tools") or ["run_command"]))
    effective["approval"] = {
        "enabled": bool(spec_gate_on or req_gate_on),
        "tools": sorted(gate_tools) if gate_tools else ["run_command"],
    }

    # --- planning: profile capability switch wins when disabled
    if spec.plan_tool:
        if is_explicit("planning"):
            effective["planning"] = {"enabled": bool((effective.get("planning") or {}).get("enabled", True))}
        else:
            effective["planning"] = {"enabled": True}
    else:
        effective["planning"] = {"enabled": False}

    # --- verification: profile can require it; request may enable but not disable
    if spec.verification:
        effective["verification"] = {**(effective.get("verification") or {}), "enabled": True}
    elif not is_explicit("verification"):
        effective["verification"] = {**(effective.get("verification") or {}), "enabled": False}

    # --- memory: merge tunables, then enforce profile-disabled switches
    spec_memory = spec.memory or {}
    merged_memory = deep_merge(default["memory"], spec_memory)
    if is_explicit("memory"):
        merged_memory = deep_merge(merged_memory, effective.get("memory") or {})
    if spec_memory.get("enabled", True) is False:
        merged_memory["enabled"] = False
    if spec_memory.get("write_enabled", True) is False:
        merged_memory["write_enabled"] = False
    if spec_memory.get("tool", True) is False:
        merged_memory["tool"] = False
    effective["memory"] = merged_memory

    # --- tools / loop guard / parallelism: request may only tighten
    tools_cfg = copy.deepcopy(default["tools"])
    if "max_repeated_calls" in spec.loop_guard:
        tools_cfg["max_repeated_calls"] = spec.loop_guard["max_repeated_calls"]
    if "read_only" in spec.parallelism:
        tools_cfg["parallel_readonly"] = bool(spec.parallelism["read_only"])
    if is_explicit("tools"):
        req_tools = effective.get("tools") or {}
        try:
            req_repeat = int(req_tools.get("max_repeated_calls", tools_cfg["max_repeated_calls"]))
        except (TypeError, ValueError):
            req_repeat = tools_cfg["max_repeated_calls"]
        tools_cfg["max_repeated_calls"] = min(int(tools_cfg["max_repeated_calls"]), req_repeat)
        if not req_tools.get("parallel_readonly", True):
            tools_cfg["parallel_readonly"] = False
    effective["tools"] = tools_cfg
    return effective


def resolve_harness(
    config: dict[str, Any],
    settings: Settings,
    *,
    emit_event: Callable[[str, dict[str, Any]], Awaitable[None]] | None = None,
) -> HarnessRuntime:
    """Build the harness runtime from the active profile + per-run overrides."""
    default_name, profiles, allowed_plugins = _load_profiles(settings)
    hcfg = config.get("harness") if isinstance(config.get("harness"), dict) else {}
    wanted = str(hcfg.get("profile") or default_name or "coding")
    if wanted not in profiles:
        raise HarnessConfigError(
            f"unknown harness profile '{wanted}'; available: {', '.join(sorted(profiles))}"
        )
    spec = profiles[wanted]

    effective = normalize_run_config(_resolve_overrides(config, spec))

    allowed = [t for t in spec.tools if t in KNOWN_TOOL_NAMES]
    planning_enabled = bool(effective["planning"]["enabled"])
    approval_cfg = effective["approval"]
    approval = ApprovalPolicy(
        enabled=bool(approval_cfg.get("enabled", False)),
        tools=tuple(str(t) for t in (approval_cfg.get("tools") or [])),
    )
    permission_rules = [
        PermissionRule(
            action=rule["action"],
            tool=rule.get("tool") or "*",
            path=rule.get("path"),
            command=rule.get("command"),
            reason=rule.get("reason") or "",
        )
        for rule in spec.permissions
    ]
    protected_paths = (
        list(spec.protected_paths)
        if spec.protected_paths is not None
        else list(DEFAULT_PROTECTED_PATHS)
    )
    permissions = PermissionPolicy(rules=permission_rules, protected_paths=protected_paths)
    loop_guard = LoopGuardPolicy(int(effective["tools"].get("max_repeated_calls", 3)))
    read_only = frozenset(t for t in spec.read_only_tools if t in allowed) or frozenset(
        t for t in READ_ONLY_TOOLS if t in allowed
    )
    parallelism = ParallelismPolicy(
        enabled=bool(effective["tools"].get("parallel_readonly", True)),
        read_only_tools=read_only,
    )
    whitelist = WhitelistPolicy(
        set(allowed), plan_tool=PLAN_TOOL_NAME if planning_enabled else None
    )

    hooks = HookBus()
    plugin_specs = list(spec.plugins)
    for extra in hcfg.get("plugins") or []:
        extra_str = str(extra).strip()
        if not extra_str:
            continue
        if extra_str not in allowed_plugins:
            raise HarnessConfigError(
                f"plugin '{extra_str}' is not enabled on the server; "
                "declare it under a harness profile or allowed_plugins in harness.yaml"
            )
        if extra_str not in plugin_specs:
            plugin_specs.append(extra_str)
    try:
        plugins, plugin_ctx = load_plugins(
            plugin_specs, profile=spec, hooks=hooks, emit_event=emit_event or _noop_emit
        )
    except HarnessConfigError:
        raise

    system_prompt = resolve_system_prompt(spec.prompt_preset, spec.system_prompt)
    raw_blocks = spec.loop_guard.get("max_blocks", 3)
    try:
        max_blocks = max(1, min(10, int(raw_blocks)))
    except (TypeError, ValueError):
        max_blocks = 3

    return HarnessRuntime(
        spec=spec,
        config=effective,
        system_prompt=system_prompt,
        allowed_tools=tuple(allowed),
        approval=approval,
        permissions=permissions,
        loop_guard=loop_guard,
        parallelism=parallelism,
        whitelist=whitelist,
        plan_tool=PlanTool(),
        hooks=hooks,
        plugins=plugins,
        plugin_context=plugin_ctx,
        extra_policies=list(plugins.policies),
        max_loop_blocks=max_blocks,
    )
