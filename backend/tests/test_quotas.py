from __future__ import annotations

import asyncio
import time

import pytest

from agentrun.quotas import ProjectQuotaLimits, QuotaExceeded, evaluate_quota


def _limits(**overrides) -> ProjectQuotaLimits:
    base = ProjectQuotaLimits(project_id="billing")
    for key, value in overrides.items():
        setattr(base, key, value)
    return base


def test_unlimited_quota_never_raises():
    evaluate_quota(_limits(), {"active_runs": 1000, "runs_last_hour": 1000, "month_cost_usd": 1e9}, pending_runs=50)


def test_concurrent_run_quota_counts_pending_batch():
    limits = _limits(max_concurrent_runs=5)
    # 3 active + 2 new = 5 -> allowed
    evaluate_quota(limits, {"active_runs": 3, "runs_last_hour": 0, "month_cost_usd": 0}, pending_runs=2)
    with pytest.raises(QuotaExceeded) as exc:
        evaluate_quota(limits, {"active_runs": 4, "runs_last_hour": 0, "month_cost_usd": 0}, pending_runs=2)
    assert exc.value.dimension == "max_concurrent_runs"
    assert exc.value.project_id == "billing"


def test_hourly_rate_quota():
    limits = _limits(max_runs_per_hour=10)
    evaluate_quota(limits, {"active_runs": 0, "runs_last_hour": 8, "month_cost_usd": 0}, pending_runs=2)
    with pytest.raises(QuotaExceeded) as exc:
        evaluate_quota(limits, {"active_runs": 0, "runs_last_hour": 9, "month_cost_usd": 0}, pending_runs=2)
    assert exc.value.dimension == "max_runs_per_hour"


def test_monthly_cost_quota_blocks_further_runs():
    limits = _limits(monthly_cost_usd=25.0)
    evaluate_quota(limits, {"active_runs": 0, "runs_last_hour": 0, "month_cost_usd": 24.99})
    with pytest.raises(QuotaExceeded) as exc:
        evaluate_quota(limits, {"active_runs": 0, "runs_last_hour": 0, "month_cost_usd": 25.0})
    assert exc.value.dimension == "monthly_cost_usd"


def test_llm_delta_text_is_redacted_before_streaming():
    from agentrun.engine.loop import AgentEngine
    from agentrun.engine.state import RunState

    class _Events:
        def __init__(self):
            self.calls = []

        async def emit(self, run_id, event_type, payload=None, **kwargs):
            self.calls.append((event_type, payload or {}))
            return {}

    engine = object.__new__(AgentEngine)
    engine.run_id = "00000000-0000-0000-0000-000000000002"
    engine.state = RunState()
    engine.events = _Events()
    engine._delta_buffer = {}
    engine._delta_chars = 0
    engine._delta_flushed_at = time.monotonic()

    async def main():
        await engine._on_llm_delta("content", "use key sk-abcdefghijklmnop1234 here")
        await engine._flush_llm_deltas()

    asyncio.run(main())
    assert len(engine.events.calls) == 1
    event_type, payload = engine.events.calls[0]
    assert event_type == "llm.delta"
    assert "sk-abcdefghijklmnop1234" not in payload["text"]
    assert "[REDACTED]" in payload["text"]
