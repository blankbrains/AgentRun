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
    ApprovalPolicy,
    LoopGuardPolicy,
    ParallelismPolicy,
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


def _build_spec(name: str, data: dict[str, Any]) -> HarnessSpec:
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
        loop_guard=dict(loop_guard_raw),
        parallelism=dict(parallelism_raw),
        system_prompt=system_prompt,
        prompt_preset=str(data.get("prompt_preset") or "coding"),
        plugins=plugins,
        metadata=dict(data.get("metadata") or {}),
    )


def _load_profiles(settings: Settings) -> tuple[str, dict[str, HarnessSpec]]:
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
    specs = {name: _build_spec(name, data) for name, data in profiles_raw.items()}
    return default_name, specs


def list_harness_profiles(settings: Settings) -> dict[str, Any]:
    """Public catalog for ``GET /harness/profiles`` (no secrets live in profiles)."""
    default_name, specs = _load_profiles(settings)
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
            "plugins_loaded": [item["spec"] for item in self.plugins.items],
        }
        return data


async def _noop_emit(event_type: str, payload: dict[str, Any]) -> None:  # pragma: no cover
    return None


def _resolve_overrides(config: dict[str, Any], spec: HarnessSpec) -> dict[str, Any]:
    """Profile provides defaults; any run config section that differs from the
    global defaults is treated as an explicit per-run override and wins."""
    effective = copy.deepcopy(config)
    default = DEFAULT_RUN_CONFIG
    hcfg = config.get("harness") if isinstance(config.get("harness"), dict) else {}
    marker = hcfg.get("explicit") if isinstance(hcfg.get("explicit"), list) else None

    def is_explicit(section: str) -> bool:
        # Primary source: normalizer-recorded marker (precise even when the
        # explicit value equals the global default). Fallback for hand-built
        # configs: treat any non-default section as an explicit override.
        if marker is not None:
            return section in marker
        return config.get(section) != default.get(section)

    if not is_explicit("approval") and spec.approval:
        effective["approval"] = deep_merge(default["approval"], spec.approval)

    if not is_explicit("planning"):
        effective["planning"] = {"enabled": bool(spec.plan_tool)}

    if not is_explicit("verification") and not spec.verification:
        effective["verification"] = {**(effective.get("verification") or {}), "enabled": False}

    if not is_explicit("memory") and spec.memory:
        effective["memory"] = deep_merge(default["memory"], spec.memory)

    if not is_explicit("tools") and (spec.loop_guard or spec.parallelism):
        merged_tools = copy.deepcopy(default["tools"])
        if "max_repeated_calls" in spec.loop_guard:
            merged_tools["max_repeated_calls"] = spec.loop_guard["max_repeated_calls"]
        if "read_only" in spec.parallelism:
            merged_tools["parallel_readonly"] = bool(spec.parallelism["read_only"])
        effective["tools"] = merged_tools
    return effective


def resolve_harness(
    config: dict[str, Any],
    settings: Settings,
    *,
    emit_event: Callable[[str, dict[str, Any]], Awaitable[None]] | None = None,
) -> HarnessRuntime:
    """Build the harness runtime from the active profile + per-run overrides."""
    default_name, profiles = _load_profiles(settings)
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
        if extra_str and extra_str not in plugin_specs:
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
