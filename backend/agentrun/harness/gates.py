"""Governance gates that used to live inside the agent loop.

Three small helpers keep ``engine/loop.py`` as a thin orchestrator:

* ``ApprovalGate`` - decides which tool calls need human approval, renders the
  pending-approval payload (risk + preview), and interprets operator decisions.
* ``VerificationGate`` - turns a raw ``verify_task`` result into the structured
  verification record, tampering report and model feedback text.
* ``build_memory_block`` - merges long-term memories and the ``/memories``
  directory index into the block injected at the tail of the prompt.

The loop still owns the control flow (checkpoint, pause, resume); these gates
own the policy/data shaping so business scenarios can swap behavior without
editing the engine.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from ..engine.tools import ToolExecutionResult
from ..prompts import build_verification_feedback
from ..providers.base import ToolCall
from .policies import ApprovalPolicy, PermissionPolicy
from .risk import assess_risk, tool_preview


class ApprovalGate:
    """Human-in-the-loop policy: which calls are gated and what the operator sees."""

    def __init__(self, approval: ApprovalPolicy, permissions: PermissionPolicy):
        self.approval = approval
        self.permissions = permissions

    def requires_approval(self, call: ToolCall, *, replay: bool = False) -> bool:
        """A call is gated if the approval policy names its tool, or a permission
        ``ask`` rule matches it. Replay and malformed calls are never gated."""
        if self.approval.requires(call, replay_mode=replay):
            return True
        if not replay and not call.parse_error and self.permissions.requires_approval(call):
            return True
        return False

    def gated_calls(self, tool_calls: list[ToolCall], *, replay: bool = False) -> list[ToolCall]:
        return [c for c in tool_calls if self.requires_approval(c, replay=replay)]

    def build_pending(
        self, step: int, tool_calls: list[ToolCall], gated: list[ToolCall], created_at: str
    ) -> dict[str, Any]:
        """Checkpoint payload stored while the run waits for the operator."""
        return {
            "step": step,
            "created_at": created_at,
            "tool_calls": [c.to_dict() for c in tool_calls],
            "gated_ids": [c.id for c in gated],
            "risks": {c.id: assess_risk(c.name, c.arguments) for c in gated},
            "previews": {c.id: tool_preview(c.name, c.arguments) for c in gated},
        }

    @staticmethod
    def requested_trace(step: int, gated: list[ToolCall], message: str = "") -> dict[str, Any]:
        """Payload for the ``approval.requested`` trace event."""
        return {
            "step": step,
            "tool_calls": [
                {
                    "id": c.id,
                    "name": c.name,
                    "arguments": c.arguments,
                    "risk": assess_risk(c.name, c.arguments),
                    "preview": tool_preview(c.name, c.arguments),
                }
                for c in gated
            ],
            "message": message or "Tool calls require operator approval before execution",
        }

    @staticmethod
    def required_hook(step: int, gated: list[ToolCall], profile: str) -> dict[str, Any]:
        return {
            "step": step,
            "tool_calls": [{"id": c.id, "name": c.name} for c in gated],
            "profile": profile,
        }

    @staticmethod
    def decisions_from_rows(rows: list[Any], gated_ids: list[str]) -> tuple[dict[str, dict[str, str]], bool]:
        """Map approval rows to decisions for the gated calls.

        Returns ``(decisions, complete)``. Only calls with a recorded decision
        count; the run resumes when every gated call has one.
        """
        decisions = {
            row.tool_call_id: {"decision": row.decision, "comment": row.comment or ""}
            for row in rows
        }
        if any(cid not in decisions for cid in gated_ids):
            return decisions, False
        return decisions, True

    @staticmethod
    def undecided_gated_ids(pending: dict[str, Any], decided_ids: set[str]) -> list[str]:
        """Gated call ids in a pending-approval payload without a decision yet."""
        gated_ids = [str(i) for i in (pending.get("gated_ids") or [])]
        return [cid for cid in gated_ids if cid not in decided_ids]

    @staticmethod
    def rejected_result(call: ToolCall, comment: str = "") -> ToolExecutionResult:
        """Result fed back to the model when the operator rejects a call."""
        reason = f"Tool call rejected by operator{': ' + comment if comment else ''}"
        return ToolExecutionResult(
            content=json.dumps(
                {"ok": False, "error": reason, "error_type": "approval_rejected"}, ensure_ascii=False
            ),
            is_error=True,
            duration_ms=0,
            meta={"approval_rejected": True},
        )

@dataclass
class VerificationOutcome:
    verification: dict[str, Any]
    tampered: list[str] = field(default_factory=list)
    passed: bool = False
    feedback: str = ""


class VerificationGate:
    """Shapes verification results and produces the feedback loop text."""

    def __init__(self, command: str, max_output_chars: int = 20000):
        self.command = command
        self.max_output_chars = max_output_chars

    def build(
        self,
        data: dict[str, Any],
        *,
        attempt: int,
        replayed: bool = False,
        output_limit: int = 4000,
    ) -> VerificationOutcome:
        passed = bool(data.get("passed"))
        output = str(data.get("output") or "")
        verification = {
            "command": self.command,
            "passed": passed,
            "exit_code": data.get("exit_code"),
            "timed_out": bool(data.get("timed_out", False)),
            "duration_ms": int(data.get("duration_ms") or 0),
            "output": output if len(output) <= output_limit else output[: output_limit - 60] + "\n...[truncated]...",
            "attempt": attempt,
            "replayed": replayed,
            "tampered_protected": list(data.get("tampered_protected") or []),
        }
        return VerificationOutcome(
            verification=verification,
            tampered=list(data.get("tampered_protected") or []),
            passed=passed,
        )

    def feedback(self, outcome: VerificationOutcome, failures: int) -> str:
        """User message returned to the model after a failed verification."""
        return build_verification_feedback(
            failures,
            self.command,
            outcome.verification.get("exit_code"),
            outcome.verification.get("output") or "",
            max_output_chars=self.max_output_chars,
        )

    @staticmethod
    def tampered_trace(step: int, tampered: list[str], profile: str) -> dict[str, Any]:
        return {
            "step": step,
            "tool_name": "verification",
            "reason": "protected test-harness files were modified and restored from baseline: "
            + ", ".join(tampered),
            "error_type": "protected_path",
            "source": "verification",
            "profile": profile,
        }

    def result_trace(self, outcome: VerificationOutcome, step: int) -> dict[str, Any]:
        verification = outcome.verification
        output = verification.get("output") or ""
        return {
            "step": step,
            "attempt": verification.get("attempt"),
            "command": verification.get("command"),
            "passed": verification.get("passed"),
            "exit_code": verification.get("exit_code"),
            "timed_out": verification.get("timed_out"),
            "duration_ms": verification.get("duration_ms"),
            "output": output,
            "replayed": verification.get("replayed"),
            "tampered_protected": list(outcome.tampered),
        }

    def finished_hook(self, outcome: VerificationOutcome, step: int, profile: str) -> dict[str, Any]:
        verification = outcome.verification
        return {
            "step": step,
            "attempt": verification.get("attempt"),
            "passed": verification.get("passed"),
            "exit_code": verification.get("exit_code"),
            "duration_ms": verification.get("duration_ms"),
            "replayed": verification.get("replayed"),
            "profile": profile,
        }


def build_memory_block(
    retrieval_block: str,
    tool_index: str,
    *,
    scope: str,
) -> tuple[str, dict[str, Any] | None]:
    """Merge long-term memory recall with the /memories directory index.

    Returns ``(block, trace_payload)``; ``trace_payload`` is None when the
    memory tool produced no files.
    """
    block = retrieval_block
    trace: dict[str, Any] | None = None
    if tool_index:
        header = (
            "[Memory notes under /memories - use the memory tool to view or update; "
            "save reusable findings before context compaction]"
        )
        note = header + "\n" + tool_index
        block = (block + "\n\n" + note) if block else note
        trace = {"scope": scope, "source": "memory_tool", "files": tool_index[:600]}
    return block, trace
