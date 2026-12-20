from __future__ import annotations

import fnmatch
import json
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Literal, Protocol

from ..engine.state import RunState
from ..engine.tools import READ_ONLY_TOOLS
from ..providers.base import ToolCall


@dataclass
class ToolPolicyDecision:
    action: Literal["allow", "block"] = "allow"
    reason: str = ""
    error_type: str = "policy_blocked"


class ToolPolicy(Protocol):
    """Extension contract: an external policy may veto a tool call before execution."""

    name: str

    def evaluate(self, call: ToolCall, state: RunState) -> ToolPolicyDecision | None:
        ...


@dataclass
class PermissionRule:
    """Declarative rule evaluated before a tool call, Claude-Code style.

    ``action`` is one of allow / ask / deny. Rules match on tool name plus an
    optional path glob (write tools) or command regex (run_command). Deny always
    wins over ask/allow.
    """

    action: Literal["allow", "ask", "deny"]
    tool: str = "*"
    path: str | None = None
    command: str | None = None
    reason: str = ""

    def matches(self, call: ToolCall) -> bool:
        if self.tool not in ("*", call.name):
            return False
        args = call.arguments if isinstance(call.arguments, dict) else {}
        if self.path is not None:
            if call.name not in ("edit_file", "read_file", "search_code"):
                return False
            raw = _normalize_rel_path(args.get("path") or args.get("cwd") or "")
            if not raw:
                return False
            pattern = self.path
            matched = fnmatch.fnmatchcase(raw, pattern)
            if not matched and "/" not in pattern:
                matched = fnmatch.fnmatchcase(PurePosixPath(raw).name, pattern)
            if not matched:
                return False
        if self.command is not None:
            if call.name != "run_command":
                return False
            command = str(args.get("command") or "")
            try:
                if not re.search(self.command, command):
                    return False
            except re.error:
                return False
        return True


def _normalize_rel_path(raw: Any) -> str:
    value = str(raw or "").strip().replace("\\", "/")
    while value.startswith("./"):
        value = value[2:]
    return value.strip("/")


WRITE_TOOLS = frozenset({"edit_file"})

DEFAULT_PROTECTED_PATHS: tuple[str, ...] = (
    "tests/**",
    "conftest.py",
    "pytest.ini",
    "tox.ini",
    "setup.cfg",
    "pyproject.toml",
    "sitecustomize.py",
    "usercustomize.py",
    ".git/**",
    ".env",
    ".env.*",
)


@dataclass
class PermissionPolicy:
    """Rule engine: allow / ask / deny + protected paths.

    * ``protected_paths`` are always deny for file-writing tools.
    * ``ask`` rules require human approval in addition to ``ApprovalPolicy``.
    * ``deny`` beats ``ask`` beats ``allow``; unmatched calls fall through to
      the tool whitelist and plugin policies.
    * ``escalate_commands``: shell commands matching the built-in deny list are
      not rejected outright (the regex list is only defence-in-depth) but are
      escalated to human approval, Claude-Code style.
    """

    rules: list[PermissionRule] = field(default_factory=list)
    protected_paths: list[str] = field(default_factory=lambda: list(DEFAULT_PROTECTED_PATHS))
    escalate_commands: bool = False
    escalated_command_pattern: str = ""

    def _protected_hit(self, call: ToolCall) -> str | None:
        if call.name not in WRITE_TOOLS:
            return None
        args = call.arguments if isinstance(call.arguments, dict) else {}
        path = _normalize_rel_path(args.get("path"))
        if not path:
            return None
        for pattern in self.protected_paths:
            if fnmatch.fnmatchcase(path, pattern) or (
                "/" not in pattern and fnmatch.fnmatchcase(PurePosixPath(path).name, pattern)
            ):
                return pattern
        return None

    def _matching(self, call: ToolCall) -> list[PermissionRule]:
        matched: list[PermissionRule] = []
        for rule in self.rules:
            try:
                if rule.matches(call):
                    matched.append(rule)
            except Exception:  # noqa: BLE001 - malformed rule must not crash a run
                continue
        return matched

    def requires_approval(self, call: ToolCall) -> bool:
        matched = self._matching(call)
        if any(r.action == "deny" for r in matched):
            return False
        if any(r.action == "ask" for r in matched):
            return True
        if self.escalate_commands and call.name == "run_command":
            command = str((call.arguments or {}).get("command") or "")
            if self.escalated_command_pattern and re.search(self.escalated_command_pattern, command):
                return True
        return False

    def evaluate(self, call: ToolCall, state: RunState) -> ToolPolicyDecision | None:
        protected = self._protected_hit(call)
        if protected is not None:
            return ToolPolicyDecision(
                action="block",
                reason=f"path '{call.arguments.get('path')}' is protected ({protected}); modify application code instead",
                error_type="protected_path",
            )
        matched = self._matching(call)
        for rule in matched:
            if rule.action == "deny":
                return ToolPolicyDecision(
                    action="block",
                    reason=rule.reason or f"permission rule denied {call.name}",
                    error_type="permission_denied",
                )
        # ask rules are enforced by the approval gate, not by blocking here
        return None


class WhitelistPolicy:
    """Built-in policy: only tools declared by the active harness profile may run."""

    name = "whitelist"

    def __init__(self, allowed: set[str], plan_tool: str | None = None):
        self.allowed = set(allowed)
        self.plan_tool = plan_tool

    def evaluate(self, call: ToolCall, state: RunState) -> ToolPolicyDecision | None:
        if self.plan_tool and call.name == self.plan_tool:
            return None
        if call.name in self.allowed:
            return None
        return ToolPolicyDecision(
            action="block",
            reason=f"tool '{call.name}' is not enabled by the active harness profile",
            error_type="tool_not_allowed",
        )


@dataclass
class ApprovalPolicy:
    """Human-in-the-loop gate: tools listed here pause the run before execution."""

    enabled: bool = False
    tools: tuple[str, ...] = ()

    def requires(self, call: ToolCall, *, replay_mode: bool = False) -> bool:
        if replay_mode or call.parse_error or not self.enabled:
            return False
        return call.name in self.tools

    def gated(self, calls: list[ToolCall], *, replay_mode: bool = False) -> list[ToolCall]:
        return [c for c in calls if self.requires(c, replay_mode=replay_mode)]


@dataclass
class LoopCheck:
    blocked: bool
    signature: str
    preview: str
    repeats: int


class LoopGuardPolicy:
    """Blocks identical repeated tool calls ("doom loop" guard)."""

    name = "loop_guard"

    def __init__(self, max_repeated_calls: int = 3, window: int = 12):
        self.max_repeated_calls = max(2, int(max_repeated_calls))
        self.window = window

    def signature(self, call: ToolCall) -> str:
        try:
            args = json.dumps(call.arguments or {}, sort_keys=True, ensure_ascii=False)
        except Exception:  # pragma: no cover - defensive
            args = str(call.arguments)
        return f"{call.name}:{args}"

    def check(self, state: RunState, call: ToolCall) -> LoopCheck:
        """Count *consecutive* identical calls (a genuine doom loop).

        Counting identical calls anywhere in a rolling window false-positives
        on legitimate re-reads: an agent that reads a file, edits it, and reads
        it again to verify (a long approval-gated loop can repeat this several
        times) is not looping. Only an unbroken run of the same signature counts.
        """
        signature = self.signature(call)
        consecutive = 0
        for entry in reversed(state.tool_call_log[-self.window :]):
            if entry.get("signature") != signature:
                break
            consecutive += 1
        try:
            preview = json.dumps(call.arguments or {}, ensure_ascii=False)[:160]
        except Exception:  # pragma: no cover - defensive
            preview = str(call.arguments)[:160]
        return LoopCheck(
            blocked=consecutive >= self.max_repeated_calls,
            signature=signature,
            preview=preview,
            repeats=consecutive,
        )


@dataclass
class ParallelismPolicy:
    """Governs which tool calls may be batched concurrently (read-only tools only)."""

    enabled: bool = True
    read_only_tools: frozenset[str] = frozenset(READ_ONLY_TOOLS)

    def can_parallel(self, call: ToolCall, *, replay_mode: bool = False) -> bool:
        if not self.enabled or replay_mode or call.parse_error:
            return False
        return call.name in self.read_only_tools
