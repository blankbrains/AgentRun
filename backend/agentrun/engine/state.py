from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..providers.base import Message


@dataclass
class RunState:
    step_index: int = 0
    messages: list[Message] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0
    llm_calls: int = 0
    total_llm_latency_ms: int = 0
    modified_files: list[str] = field(default_factory=list)
    file_changes: list[dict[str, Any]] = field(default_factory=list)
    commands: list[dict[str, Any]] = field(default_factory=list)
    last_verification: dict[str, Any] | None = None
    verification_failures: int = 0
    tool_snapshots_written: int = 0
    started_at: str | None = None
    last_error: str | None = None
    # Harness governance state
    plan: list[dict[str, Any]] = field(default_factory=list)
    plan_revision: int = 0
    tool_call_log: list[dict[str, Any]] = field(default_factory=list)
    loop_blocks: int = 0
    pending_approval: dict[str, Any] | None = None

    def runtime_state(self) -> dict[str, Any]:
        return {
            "step_index": self.step_index,
            "tokens": {
                "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "total_tokens": self.total_tokens,
            },
            "modified_files": self.modified_files,
            "file_changes": self.file_changes,
            "commands": self.commands,
            "last_verification": self.last_verification,
            "verification_failures": self.verification_failures,
            "plan": self.plan,
        }

    def record_file_change(self, path: str, operation: str, summary: str = "") -> None:
        if path not in self.modified_files:
            self.modified_files.append(path)
        self.file_changes.append({"path": path, "operation": operation, "summary": summary[:200]})
        if len(self.file_changes) > 30:
            self.file_changes = self.file_changes[-30:]

    def record_tool_call(self, signature: str, name: str, arguments_preview: str = "") -> None:
        self.tool_call_log.append(
            {"signature": signature, "name": name, "arguments": arguments_preview[:160]}
        )
        if len(self.tool_call_log) > 40:
            self.tool_call_log = self.tool_call_log[-40:]

    def record_command(self, command: str, exit_code: int | None, summary: str = "") -> None:
        self.commands.append({"command": command[:300], "exit_code": exit_code, "summary": summary[:200]})
        if len(self.commands) > 20:
            self.commands = self.commands[-20:]

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": 1,
            "step_index": self.step_index,
            "messages": [m.to_dict() for m in self.messages],
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "cost_usd": self.cost_usd,
            "llm_calls": self.llm_calls,
            "total_llm_latency_ms": self.total_llm_latency_ms,
            "modified_files": self.modified_files,
            "file_changes": self.file_changes,
            "commands": self.commands,
            "last_verification": self.last_verification,
            "verification_failures": self.verification_failures,
            "tool_snapshots_written": self.tool_snapshots_written,
            "started_at": self.started_at,
            "last_error": self.last_error,
            "plan": self.plan,
            "plan_revision": self.plan_revision,
            "tool_call_log": self.tool_call_log,
            "loop_blocks": self.loop_blocks,
            "pending_approval": self.pending_approval,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RunState":
        return cls(
            step_index=int(data.get("step_index", 0)),
            messages=[Message.from_dict(m) for m in data.get("messages") or []],
            prompt_tokens=int(data.get("prompt_tokens", 0)),
            completion_tokens=int(data.get("completion_tokens", 0)),
            total_tokens=int(data.get("total_tokens", 0)),
            cost_usd=float(data.get("cost_usd", 0.0) or 0.0),
            llm_calls=int(data.get("llm_calls", 0)),
            total_llm_latency_ms=int(data.get("total_llm_latency_ms", 0)),
            modified_files=list(data.get("modified_files") or []),
            file_changes=list(data.get("file_changes") or []),
            commands=list(data.get("commands") or []),
            last_verification=data.get("last_verification"),
            verification_failures=int(data.get("verification_failures", 0)),
            tool_snapshots_written=int(data.get("tool_snapshots_written", 0)),
            started_at=data.get("started_at"),
            last_error=data.get("last_error"),
            plan=list(data.get("plan") or []),
            plan_revision=int(data.get("plan_revision", 0)),
            tool_call_log=list(data.get("tool_call_log") or []),
            loop_blocks=int(data.get("loop_blocks", 0)),
            pending_approval=data.get("pending_approval"),
        )
