from __future__ import annotations

import asyncio

import pytest

from agentrun.context.compactor import model_compact
from agentrun.providers.base import ChatRequest, ChatResponse, Message, ToolCall, Usage


def _round(step: int, size: int = 40) -> list[Message]:
    assistant = Message(
        role="assistant",
        content=f"Step {step} analysis",
        tool_calls=[ToolCall(id=f"call_{step}", name="read_file", arguments={"path": f"app/m{step}.py"})],
    )
    tool = Message(
        role="tool",
        tool_call_id=f"call_{step}",
        name="read_file",
        content=f"file content for step {step} " * size,
    )
    return [assistant, tool]


def _history(rounds: int = 6) -> list[Message]:
    messages = [
        Message(role="system", content="You are a coding agent."),
        Message(role="user", content="Fix the bug."),
    ]
    for step in range(rounds):
        messages.extend(_round(step))
    return messages


def test_model_compact_replaces_older_rounds_and_keeps_recent_tail():
    captured: list[ChatRequest] = []

    async def fake_llm(request: ChatRequest) -> ChatResponse:
        captured.append(request)
        return ChatResponse(
            content="Goal: fix bug\nWhat: inspected app/m0..m2\nRemaining: edit app/service.py",
            usage=Usage(100, 60, 160),
        )

    history = _history(6)
    result = asyncio.run(
        model_compact(
            history,
            keep_recent_rounds=2,
            summary_token_budget=300,
            call_llm=fake_llm,
        )
    )
    assert result is not None
    assert result["dropped_rounds"] == 4
    assert "Remaining: edit app/service.py" in result["summary"]
    new_messages = result["messages"]
    # Stable prefix untouched, summary is a user message, recent tail verbatim.
    assert new_messages[0].role == "system"
    assert new_messages[0].content == "You are a coding agent."
    assert new_messages[1].role == "user" and new_messages[1].content == "Fix the bug."
    assert new_messages[2].role == "user"
    assert "[Compacted earlier history" in new_messages[2].content
    tool_ids = [m.tool_call_id for m in new_messages if m.role == "tool"]
    assert "call_4" in tool_ids and "call_5" in tool_ids
    assert "call_0" not in tool_ids
    # The summarizer saw a single user prompt, no tools.
    assert len(captured) == 1 and captured[0].tools == []
    assert "Transcript of earlier rounds" in captured[0].messages[0].content
    # Pairing invariant must hold.
    pending: set[str] = set()
    for msg in new_messages:
        if msg.role == "assistant":
            assert not pending
            pending = {c.id for c in msg.tool_calls}
        elif msg.role == "tool":
            assert msg.tool_call_id in pending
            pending.discard(msg.tool_call_id)


def test_model_compact_returns_none_for_short_history_or_llm_failure():
    async def fake_llm(request: ChatRequest) -> ChatResponse:
        raise RuntimeError("provider down")

    short = _history(1)
    assert asyncio.run(model_compact(short, keep_recent_rounds=3, summary_token_budget=200, call_llm=fake_llm)) is None
    assert asyncio.run(model_compact(_history(5), keep_recent_rounds=2, summary_token_budget=200, call_llm=fake_llm)) is None


def test_model_compaction_is_off_by_default_and_configurable():
    from agentrun.runtime_config import normalize_run_config

    default_cfg = normalize_run_config({})
    assert default_cfg["context"]["enable_model_compaction"] is False
    enabled = normalize_run_config({"context": {"enable_model_compaction": True}})
    assert enabled["context"]["enable_model_compaction"] is True
