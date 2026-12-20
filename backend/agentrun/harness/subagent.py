"""Built-in ``spawn_agent`` tool: delegate a scoped sub-task to a child agent.

Design (mirrors Claude Code / Codex sub-agent semantics):

* The child runs a **separate, isolated message history** (its own context
  window) so exploration noise never pollutes the parent transcript.
* Only a **summary** (final answer) returns to the parent.
* The child is restricted to **read-only tools** plus the shared sandbox, has
  its own step/token budget and cannot spawn further children (depth limit).
* Every child LLM call is accounted to the same run (tokens/cost) so budgets
  stay authoritative.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any

from ..engine.tools import ToolExecutionResult
from ..providers.base import ChatRequest, ChatResponse, Message, ToolCall

SPAWN_AGENT_TOOL_NAME = "spawn_agent"

SPAWN_AGENT_TOOL_DEFINITION: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": SPAWN_AGENT_TOOL_NAME,
        "description": (
            "Delegate a focused, self-contained sub-task (e.g. 'find where retry logic lives' "
            "or 'read module X and summarize its public API') to a child agent with its own "
            "context window. The child can only use read-only tools; you receive only its final "
            "summary. Use this to keep your own context clean when exploring a large codebase."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "task": {
                    "type": "string",
                    "description": "Clear, self-contained instruction for the child agent.",
                },
                "context": {
                    "type": "string",
                    "description": "Optional extra context the child needs (default '').",
                },
                "max_steps": {
                    "type": "integer",
                    "description": "Maximum child turns (1-8, default 4).",
                },
            },
            "required": ["task"],
            "additionalProperties": False,
        },
    },
}

# Tools a child agent is ever allowed to call. Enforced in two places: the
# child only *sees* read-only tools, and ``_run_child_tool`` rejects anything
# outside this set -- so ``spawn_agent``, ``edit_file`` and ``run_command`` are
# structurally impossible inside a child (no nested sub-agents).
CHILD_ALLOWED_TOOLS: frozenset[str] = frozenset({"search_code", "read_file"})


@dataclass
class SubAgentResult:
    summary: str
    steps: int
    tokens: int
    error: str | None = None


def _child_system_prompt() -> str:
    return (
        "You are a focused read-only research sub-agent working inside a sandboxed repository at /workspace. "
        "Use only the read-only tools provided (search_code, read_file). Do not modify files or run commands. "
        "Answer the instruction with a concise, concrete summary citing file paths and line numbers. "
        "Stop calling tools and reply when you have enough evidence."
    )


class SubAgentRunner:
    """Runs one child agent loop with isolated context and read-only tools."""

    def __init__(
        self,
        *,
        provider: Any,
        model: str,
        tool_proxy: Any,
        read_only_tools: list[str],
        max_steps: int = 4,
        max_output_tokens: int = 1024,
        parent_step: int = 0,
        on_usage: Any = None,
    ):
        self.provider = provider
        self.model = model
        self.tool_proxy = tool_proxy
        # Never grant anything beyond the child allowlist, even if a caller
        # passes a wider list (defence in depth against nested delegation).
        self.read_only_tools = [t for t in read_only_tools if t in CHILD_ALLOWED_TOOLS]
        self.max_steps = max(1, min(8, int(max_steps)))
        self.max_output_tokens = max_output_tokens
        self.parent_step = parent_step
        self.on_usage = on_usage  # Callable[[ChatResponse], None] optional accounting hook

    async def run(self, task: str, context: str = "", *, step_index: int = 0) -> SubAgentResult:
        messages: list[Message] = [
            Message(role="system", content=_child_system_prompt()),
            Message(role="user", content=self._child_prompt(task, context)),
        ]
        tools = [
            item
            for item in self._tool_definitions()
            if item["function"]["name"] in self.read_only_tools
        ]
        tokens = 0
        steps = 0
        started = time.perf_counter()
        for _ in range(self.max_steps):
            steps += 1
            request = ChatRequest(
                messages=messages,
                tools=tools,
                model=self.model,
                temperature=None,
                max_tokens=self.max_output_tokens,
                metadata={
                    "subagent": True,
                    "parent_step": self.parent_step,
                    "step_index": step_index + steps - 1,
                },
            )
            try:
                response: ChatResponse = await self.provider.chat(request)
            except Exception as exc:  # noqa: BLE001 - child failure must not crash the parent
                return SubAgentResult(
                    summary=f"sub-agent failed: {type(exc).__name__}: {exc}",
                    steps=steps,
                    tokens=tokens,
                    error=str(exc),
                )
            tokens += int(getattr(response.usage, "total_tokens", 0) or 0)
            if self.on_usage is not None:
                try:
                    self.on_usage(response)
                except Exception:  # noqa: BLE001
                    pass
            messages.append(
                Message(
                    role="assistant",
                    content=response.content or "",
                    tool_calls=list(response.tool_calls),
                    reasoning_content=response.reasoning_content,
                )
            )
            if not response.tool_calls:
                return SubAgentResult(
                    summary=(response.content or "").strip(),
                    steps=steps,
                    tokens=tokens,
                )
            for call in response.tool_calls:
                result = await self._run_child_tool(call, step_index + steps - 1)
                messages.append(Message(role="tool", tool_call_id=call.id, name=call.name, content=result))
        # Ran out of child steps: return the last assistant text as best effort.
        last_text = next(
            (m.content for m in reversed(messages) if m.role == "assistant" and m.content),
            "",
        )
        return SubAgentResult(
            summary=(last_text or "").strip() or f"sub-agent hit its {self.max_steps}-step limit",
            steps=steps,
            tokens=tokens,
        )

    def _tool_definitions(self) -> list[dict[str, Any]]:
        from ..engine.tools import TOOL_DEFINITIONS

        return [item for item in TOOL_DEFINITIONS]

    async def _run_child_tool(self, call: ToolCall, step_index: int) -> str:
        if call.name not in self.read_only_tools or call.name not in CHILD_ALLOWED_TOOLS:
            return json.dumps(
                {
                    "ok": False,
                    "error": f"tool '{call.name}' is not available to a read-only sub-agent",
                    "error_type": "tool_not_allowed",
                },
                ensure_ascii=False,
            )
        try:
            result = await self.tool_proxy.execute(call.name, call.arguments, step_index)
        except Exception as exc:  # noqa: BLE001
            return json.dumps({"ok": False, "error": str(exc), "error_type": "subagent_tool_error"}, ensure_ascii=False)
        return result.content

    @staticmethod
    def _child_prompt(task: str, context: str) -> str:
        text = f"Sub-task: {task.strip()}"
        if context.strip():
            text += f"\n\nContext:\n{context.strip()}"
        return text


def spawn_result_json(result: SubAgentResult, max_chars: int = 6000) -> str:
    summary = result.summary or ""
    if len(summary) > max_chars:
        summary = summary[: max_chars - 60] + "\n...[summary truncated]..."
    return json.dumps(
        {
            "ok": result.error is None,
            "summary": summary,
            "steps": result.steps,
            "tokens": result.tokens,
            "error": result.error,
        },
        ensure_ascii=False,
    )
