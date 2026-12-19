from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Literal, Protocol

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
        signature = self.signature(call)
        recent = state.tool_call_log[-self.window :]
        repeats = sum(1 for entry in recent if entry.get("signature") == signature)
        try:
            preview = json.dumps(call.arguments or {}, ensure_ascii=False)[:160]
        except Exception:  # pragma: no cover - defensive
            preview = str(call.arguments)[:160]
        return LoopCheck(
            blocked=repeats >= self.max_repeated_calls,
            signature=signature,
            preview=preview,
            repeats=repeats,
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
