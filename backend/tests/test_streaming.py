from __future__ import annotations

import asyncio
import time

from agentrun.engine.loop import AgentEngine, _DELTA_FLUSH_CHARS
from agentrun.engine.state import RunState


class _FakeEvents:
    def __init__(self):
        self.calls: list[tuple[str, str, dict, dict]] = []

    async def emit(self, run_id, event_type, payload=None, **kwargs):
        self.calls.append((str(run_id), event_type, payload or {}, kwargs))
        return {}


def _bare_engine() -> AgentEngine:
    """Engine instance carrying only the delta-coalescing state (no DB/provider)."""
    engine = object.__new__(AgentEngine)
    engine.run_id = "00000000-0000-0000-0000-000000000001"
    engine.state = RunState()
    engine.events = _FakeEvents()
    engine._delta_buffer = {}
    engine._delta_chars = 0
    engine._delta_flushed_at = time.monotonic()
    return engine


def test_deltas_are_coalesced_until_flush_and_never_traced():
    engine = _bare_engine()

    async def main():
        await engine._on_llm_delta("content", "hel")
        await engine._on_llm_delta("content", "lo")
        await engine._on_llm_delta("reasoning", "th")
        # below the char threshold and no time elapsed -> nothing emitted yet
        assert engine.events.calls == []
        await engine._flush_llm_deltas()
        await engine._flush_llm_deltas()  # second flush is a no-op

    asyncio.run(main())
    assert len(engine.events.calls) == 2
    kinds = {payload["kind"]: payload["text"] for _, _, payload, _ in engine.events.calls}
    assert kinds == {"content": "hello", "reasoning": "th"}
    # streaming deltas are SSE-only: never persisted to the trace table
    assert all(kwargs.get("publish_trace") is False for _, _, _, kwargs in engine.events.calls)
    assert all(event == "llm.delta" for _, event, _, _ in engine.events.calls)
    assert engine._delta_buffer == {} and engine._delta_chars == 0


def test_deltas_flush_when_char_budget_is_reached():
    engine = _bare_engine()

    async def main():
        await engine._on_llm_delta("content", "x" * (_DELTA_FLUSH_CHARS + 1))

    asyncio.run(main())
    assert len(engine.events.calls) == 1
    assert engine.events.calls[0][2]["text"].startswith("x" * 10)
    assert engine._delta_buffer == {}


def test_reset_drops_pending_and_resets_timer():
    engine = _bare_engine()

    async def main():
        await engine._on_llm_delta("content", "partial")
        engine._reset_llm_deltas()

    asyncio.run(main())
    assert engine._delta_buffer == {} and engine._delta_chars == 0
    assert engine.events.calls == []
