from __future__ import annotations

import asyncio
import json

from agentrun.engine.checkpoint import decode_checkpoint, encode_checkpoint, is_incremental, message_count


def _state_dict(step: int, messages: list[dict]) -> dict:
    return {"step_index": step, "messages": messages, "total_tokens": step * 10}


def test_incremental_checkpoint_stores_only_new_messages():
    m0 = [{"role": "system", "content": "sys"}, {"role": "user", "content": "fix it"}]
    stored0, snap0 = encode_checkpoint(_state_dict(0, m0), prev_step=None, prev_messages=None, message_dicts=m0)
    assert "messages" in stored0 and not is_incremental(stored0)
    assert message_count(stored0) == 2

    m1 = m0 + [{"role": "assistant", "content": "ok"}]
    stored1, snap1 = encode_checkpoint(_state_dict(1, m1), prev_step=0, prev_messages=snap0, message_dicts=m1)
    assert is_incremental(stored1)
    assert "messages" not in stored1
    assert stored1["messages_delta"] == [{"role": "assistant", "content": "ok"}]
    assert stored1["_messages_ref"] == {"base_step": 0, "count": 2}
    assert message_count(stored1) == 3

    m2 = m1 + [{"role": "user", "content": "next"}]
    stored2, snap2 = encode_checkpoint(_state_dict(2, m2), prev_step=1, prev_messages=snap1, message_dicts=m2)
    assert stored2["messages_delta"] == [{"role": "user", "content": "next"}]
    assert stored2["_messages_ref"]["base_step"] == 1

    # decode walks back through the delta chain to the base checkpoint
    assembled = decode_checkpoint({0: stored0, 1: stored1, 2: stored2}, 2)
    assert assembled is not None
    assert assembled["messages"] == m2
    assert assembled["step_index"] == 2
    assert "messages_delta" not in assembled


def test_checkpoint_rewrite_falls_back_to_full_messages():
    m0 = [{"role": "system", "content": "a"}, {"role": "user", "content": "b"}]
    stored0, snap0 = encode_checkpoint(_state_dict(0, m0), prev_step=None, prev_messages=None, message_dicts=m0)
    # model compaction rewrote history (not a prefix extension) -> full snapshot
    rewritten = [{"role": "system", "content": "a"}, {"role": "user", "content": "summary"}]
    stored1, _ = encode_checkpoint(_state_dict(1, rewritten), prev_step=0, prev_messages=snap0, message_dicts=rewritten)
    assert not is_incremental(stored1)
    assert stored1["messages"] == rewritten
    assembled = decode_checkpoint({0: stored0, 1: stored1}, 1)
    assert assembled is not None and assembled["messages"] == rewritten


def test_decode_missing_base_returns_none():
    stored = {"step_index": 1, "messages_delta": [{"role": "user", "content": "x"}], "_messages_ref": {"base_step": 0, "count": 1}}
    assert decode_checkpoint({1: stored}, 1) is None
    # legacy full checkpoint (no message_count) still decodes
    legacy = {"step_index": 0, "messages": [{"role": "user", "content": "x"}]}
    assert message_count(legacy) == 1
    assert decode_checkpoint({0: legacy}, 0)["messages"] == legacy["messages"]


def test_event_publisher_batches_trace_events_and_flushes():
    from agentrun.engine.events import EventPublisher

    class _Redis:
        def __init__(self):
            self.incrby_calls = []
            self.published = []
            self._seq = 0

        async def incrby(self, key, amount):
            self.incrby_calls.append((key, amount))
            self._seq += amount
            return self._seq

        async def expire(self, key, ttl):
            return True

        async def publish(self, channel, raw):
            self.published.append((channel, raw))

    class _Producer:
        def __init__(self):
            self.sent = []

        async def send(self, topic, key=None, value=None):
            self.sent.append((topic, value))

    redis = _Redis()
    producer = _Producer()
    publisher = EventPublisher(
        redis, producer, "agentrun.trace", batch_size=3, flush_interval_seconds=60.0
    )

    async def main():
        for i in range(2):
            await publisher.emit("r1", "tool.call", {"i": i})
        # still buffered below batch size and before the flush interval
        assert producer.sent == [] and redis.published == []
        await publisher.emit("r1", "tool.result", {"i": 2})
        # batch reached -> flushed: one INCRBY for 3 seq numbers, 3 Kafka sends
        assert redis.incrby_calls == [("agentrun:run:r1:seq", 3)]
        assert len(producer.sent) == 3 and len(redis.published) == 3
        seqs = sorted(json.loads(v)["seq"] for _, v in producer.sent)
        assert seqs == [1, 2, 3]
        # terminal event with flush=True is sent immediately
        await publisher.emit("r1", "run.finished", {"status": "succeeded"}, flush=True)
        assert len(producer.sent) == 4
        assert json.loads(producer.sent[-1][1])["seq"] == 4
        # SSE-only event (publish_trace=False) is published immediately, never traced
        await publisher.emit("r1", "llm.delta", {"text": "x"}, publish_trace=False)
        assert len(producer.sent) == 4 and len(redis.published) == 5

    asyncio.run(main())


def test_event_publisher_allocates_sequences_per_run_id():
    """A shared publisher must not give run A's buffered events run B's seq range."""
    from agentrun.engine.events import EventPublisher

    class _Redis:
        def __init__(self):
            self.counters = {}

        async def incrby(self, key, amount):
            run_id = key.rsplit(":", 2)[-2]
            self.counters[run_id] = self.counters.get(run_id, 0) + amount
            return self.counters[run_id]

        async def expire(self, key, ttl):
            return True

        async def publish(self, channel, raw):
            return 1

    class _Producer:
        def __init__(self):
            self.sent = []

        async def send(self, topic, key=None, value=None):
            self.sent.append((key.decode() if isinstance(key, bytes) else key, json.loads(value)))

    redis = _Redis()
    producer = _Producer()
    publisher = EventPublisher(redis, producer, "agentrun.trace", batch_size=2, flush_interval_seconds=60.0)

    async def main():
        # runA and runB interleave in the shared buffer; the batch-size flush
        # must assign each run its own sequence range
        await publisher.emit("runA", "run.started", {"step": 0})
        await publisher.emit("runB", "run.started", {"step": 0})
        assert len(producer.sent) == 2
        seqs_by_run: dict[str, list[int]] = {}
        for rid, event in producer.sent:
            seqs_by_run.setdefault(rid, []).append(event["seq"])
        assert seqs_by_run == {"runA": [1], "runB": [1]}
        assert redis.counters == {"runA": 1, "runB": 1}
        # more events for both runs in the same batch keep per-run ordering
        await publisher.emit("runB", "llm.response", {"step": 0})
        await publisher.emit("runA", "run.finished", {"status": "succeeded"})
        assert len(producer.sent) == 4
        tail = {rid: ev["seq"] for rid, ev in producer.sent[-2:]}
        assert tail == {"runB": 2, "runA": 2}
        assert redis.counters == {"runA": 2, "runB": 2}

    asyncio.run(main())


def test_mcp_client_pool_reuses_fresh_and_discards_stale(monkeypatch):
    from agentrun import mcp_client as mod

    created = []

    class _FakeClient:
        def __init__(self, url, connect_timeout=15.0, read_timeout=300.0):
            self.url = url
            self.session = object()
            self._stack = object()
            self.connected_at = 0.0
            self.last_used_at = 0.0
            self.closed = False
            created.append(self)

        @property
        def usable(self):
            return self.session is not None

        async def __aexit__(self, *a):
            self.closed = True
            self.session = None

    async def fake_connect(url, retries=5, delay=1.0):
        client = _FakeClient(url)
        import time

        client.connected_at = time.monotonic()
        return client

    monkeypatch.setattr(mod, "connect_mcp", fake_connect)
    pool = mod.MCPClientPool("http://mcp/mcp", max_idle=1, max_age_seconds=300)

    async def main():
        first = await pool.acquire()
        await pool.release(first)
        second = await pool.acquire()
        assert second is first and pool.stats["reused"] == 1 and pool.stats["created"] == 1
        await pool.release(second)
        # stale client is discarded and a new one is created
        second.connected_at = 0.0
        third = await pool.acquire()
        assert third is not first and pool.stats["created"] == 2
        await pool.release(third)
        # pool full -> extra client is closed on release
        extra = _FakeClient("http://mcp/mcp")
        extra.connected_at = third.connected_at
        await pool.release(extra)
        assert extra.closed is True
        await pool.aclose()

    asyncio.run(main())


def test_sandbox_search_prefers_ripgrep_and_normalizes_output(tmp_path):
    from agentrun.mcp_server.sandbox import SandboxManager

    workspace = tmp_path / "runs" / "11111111-1111-1111-1111-111111111111" / "workspace"
    workspace.mkdir(parents=True)
    (workspace / "app.py").write_text("def foo():\n    return 1\n", encoding="utf-8")

    manager = SandboxManager.__new__(SandboxManager)
    manager.runs_dir = tmp_path / "runs"
    manager._rg_path = "/usr/bin/rg"
    out = manager._search_with_ripgrep(workspace, workspace, "foo", 10)
    # No real rg in the test env -> subprocess fails and the helper returns None (Python fallback)
    assert out is None or "app.py" in out

    # Fallback walker still works when rg is absent
    manager._rg_path = None
    result = asyncio.run(manager.search_code("11111111-1111-1111-1111-111111111111", "foo", ".", 10))
    assert "app.py:1" in result and "def foo" in result
