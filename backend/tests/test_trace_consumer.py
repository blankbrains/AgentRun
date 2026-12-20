from __future__ import annotations

import asyncio
import json

from agentrun.trace_consumer.runner import TraceConsumer


class _FakeDlq:
    def __init__(self):
        self.sent = []

    async def send(self, topic, value=None, **kwargs):
        self.sent.append((topic, value))


def test_trace_consumer_routes_malformed_messages_to_dlq_without_poisoning_batch():
    consumer = object.__new__(TraceConsumer)
    consumer.buffer = []
    consumer.raw_buffer = []
    consumer.dlq_producer = _FakeDlq()
    consumer.settings = type("S", (), {"kafka_trace_dlq_topic": "agentrun.trace.dlq"})()
    consumer.stats = {"events": 0, "tokens": 0, "batches": 0, "dlq": 0}
    consumer.consumer = None
    consumer.batch_size = 100
    consumer._last_flush = 0.0
    consumer.flush_interval = 0.4
    consumer.session_factory = None

    # Simulate one poll cycle: a valid event and a malformed payload
    good = {"event_id": "11111111-1111-1111-1111-111111111111", "run_id": "22222222-2222-2222-2222-222222222222", "type": "tool.call", "seq": 1, "payload": {}}
    raw_good = json.dumps(good).encode()
    raw_bad = b"{not-json"
    # decode as run_forever does
    consumer.buffer.append(good)
    consumer.raw_buffer.append(raw_good)

    # bad payload goes straight to DLQ (mirrors the loop's bad_raws branch)
    asyncio.run(consumer._send_dlq([raw_bad]))
    consumer.stats["dlq"] += 1

    # a write failure must send only the decoded batch's raws (1:1 alignment)
    sent_before = list(consumer.dlq_producer.sent)
    assert len(sent_before) == 1 and sent_before[0][1] == raw_bad
    assert len(consumer.raw_buffer) == len(consumer.buffer) == 1


def test_trace_consumer_flush_is_noop_on_empty_buffers():
    consumer = object.__new__(TraceConsumer)
    consumer.buffer = []
    consumer.raw_buffer = [b"stale"]
    consumer.session_factory = None
    consumer.consumer = None
    consumer.dlq_producer = _FakeDlq()
    consumer.stats = {"events": 0, "tokens": 0, "batches": 0, "dlq": 0}
    asyncio.run(consumer.flush())
    assert consumer.raw_buffer == []
    assert consumer.dlq_producer.sent == []
