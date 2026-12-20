from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any

from aiokafka import AIOKafkaProducer

from ..config import Settings

logger = logging.getLogger(__name__)


def event_channel(run_id: str) -> str:
    return f"agentrun:events:{run_id}"


def utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def create_kafka_producer(settings: Settings) -> AIOKafkaProducer:
    producer = AIOKafkaProducer(
        bootstrap_servers=settings.kafka_bootstrap_servers,
        acks="all",
        linger_ms=5,
        request_timeout_ms=15000,
    )
    await producer.start()
    return producer


class EventPublisher:
    """Publishes run events to Redis Pub/Sub (SSE) and Kafka (trace pipeline).

    Trace events never block on PostgreSQL: they are appended to a Kafka topic
    and persisted in batches by an independent consumer group.
    """

    def __init__(
        self,
        redis_client,
        producer: AIOKafkaProducer | None,
        trace_topic: str,
        *,
        redact: bool = True,
        batch_size: int = 16,
        flush_interval_seconds: float = 0.5,
    ):
        self.redis = redis_client
        self.producer = producer
        self.trace_topic = trace_topic
        self.redact = redact
        # Trace events are buffered and flushed in batches: one Redis INCRBY
        # for the whole batch instead of one per event, pipelined SSE
        # publishes and parallel Kafka sends. Flush is forced at step
        # boundaries / terminal events, so durability lag stays bounded.
        self.batch_size = max(1, int(batch_size))
        self.flush_interval_seconds = max(0.0, float(flush_interval_seconds))
        self._pending: list[dict[str, Any]] = []
        self._pending_redis: list[tuple[str, str]] = []
        self._last_flush = time.monotonic()

    async def _next_seq(self, run_id: str) -> int:
        try:
            key = f"agentrun:run:{run_id}:seq"
            value = await self.redis.incr(key)
            if value == 1:
                await self.redis.expire(key, 7 * 24 * 3600)
            return int(value)
        except Exception:
            logger.debug("failed to allocate trace seq from redis", exc_info=True)
            return 0

    async def _next_seq_range(self, run_id: str, count: int) -> list[int]:
        """Allocate ``count`` consecutive sequence numbers with one INCRBY."""
        if count <= 0:
            return []
        try:
            key = f"agentrun:run:{run_id}:seq"
            value = int(await self.redis.incrby(key, count))
            if value == count:
                await self.redis.expire(key, 7 * 24 * 3600)
            start = value - count + 1
            return list(range(start, value + 1))
        except Exception:
            logger.debug("failed to allocate trace seq range from redis", exc_info=True)
            return [await self._next_seq(run_id) for _ in range(count)]

    async def emit(
        self,
        run_id: str,
        event_type: str,
        payload: dict[str, Any] | None = None,
        *,
        publish_redis: bool = True,
        publish_trace: bool = True,
        flush: bool = False,
    ) -> dict[str, Any]:
        rid = str(run_id)
        data = payload or {}
        if self.redact:
            try:
                from ..harness.risk import redact_payload

                data = redact_payload(data)
            except Exception:  # noqa: BLE001 - redaction must never break tracing
                logger.debug("trace payload redaction failed", exc_info=True)
        event = {
            "event_id": str(uuid.uuid4()),
            "run_id": rid,
            "seq": 0,
            "type": event_type,
            "ts": utc_iso(),
            "payload": data,
        }
        if publish_trace:
            # Trace events are buffered; seq is assigned in order at flush.
            self._pending.append(event)
            if publish_redis:
                self._pending_redis.append((rid, event))
        elif publish_redis:
            raw = json.dumps(event, ensure_ascii=False, default=str)
            try:
                await self.redis.publish(event_channel(rid), raw)
            except Exception as exc:
                logger.warning("failed to publish SSE event for run %s: %s", rid, exc)
            return event
        if flush:
            await self.flush()
            return event
        await self._maybe_flush()
        return event

    async def _maybe_flush(self) -> None:
        if not self._pending and not self._pending_redis:
            return
        elapsed = time.monotonic() - self._last_flush
        if len(self._pending) >= self.batch_size or (
            self._pending_redis and elapsed >= self.flush_interval_seconds
        ):
            await self.flush()

    async def flush(self) -> None:
        """Send all buffered trace events (seq batch + parallel Kafka/Redis).

        One publisher instance is shared by every run handled by the process,
        so a flush triggered by run B can also contain buffered events of run
        A. Sequence numbers are allocated per run id (one INCRBY per run, in
        event order) so no run ever gets another run's counter range.
        """
        pending, pending_redis = self._pending, self._pending_redis
        self._pending, self._pending_redis = [], []
        self._last_flush = time.monotonic()
        if not pending and not pending_redis:
            return
        try:
            if pending:
                by_run: dict[str, list[dict[str, Any]]] = {}
                for event in pending:
                    by_run.setdefault(str(event["run_id"]), []).append(event)
                for rid, events in by_run.items():
                    seqs = await self._next_seq_range(rid, len(events))
                    for event, seq in zip(events, seqs):
                        event["seq"] = seq
            redis_jobs = []
            for rid, event in pending_redis:
                raw = json.dumps(event, ensure_ascii=False, default=str)
                redis_jobs.append(self.redis.publish(event_channel(rid), raw))
            if redis_jobs:
                results = await asyncio.gather(*redis_jobs, return_exceptions=True)
                for result in results:
                    if isinstance(result, Exception):
                        logger.warning("failed to publish SSE event: %s", result)
            if self.producer is not None and pending:
                sends = []
                for event in pending:
                    rid = str(event["run_id"])
                    raw = json.dumps(event, ensure_ascii=False, default=str)
                    sends.append(
                        self.producer.send(self.trace_topic, key=rid.encode("utf-8"), value=raw.encode("utf-8"))
                    )
                results = await asyncio.gather(*sends, return_exceptions=True)
                for result in results:
                    if isinstance(result, Exception):
                        logger.warning("failed to publish trace event: %s", result)
        except Exception as exc:  # noqa: BLE001 - tracing must never break a run
            logger.warning("event flush failed: %s", exc)
            # Put back unsent trace events (bounded) so the next flush retries.
            if pending and not self._pending:
                self._pending = pending[-self.batch_size * 4 :]

    async def record_token_usage(
        self,
        run_id: str,
        *,
        step: int,
        provider: str,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        total_tokens: int,
        latency_ms: int,
    ) -> None:
        await self.emit(
            run_id,
            "token.usage",
            {
                "step": step,
                "provider": provider,
                "model": model,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total_tokens,
                "latency_ms": latency_ms,
            },
            publish_redis=False,
            publish_trace=True,
        )
