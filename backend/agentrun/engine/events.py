from __future__ import annotations

import json
import logging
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

    def __init__(self, redis_client, producer: AIOKafkaProducer | None, trace_topic: str, *, redact: bool = True):
        self.redis = redis_client
        self.producer = producer
        self.trace_topic = trace_topic
        self.redact = redact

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

    async def emit(
        self,
        run_id: str,
        event_type: str,
        payload: dict[str, Any] | None = None,
        *,
        publish_redis: bool = True,
        publish_trace: bool = True,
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
            event["seq"] = await self._next_seq(rid)
        raw = json.dumps(event, ensure_ascii=False, default=str)
        if publish_redis:
            try:
                await self.redis.publish(event_channel(rid), raw)
            except Exception as exc:
                logger.warning("failed to publish SSE event for run %s: %s", rid, exc)
        if publish_trace and self.producer is not None:
            try:
                await self.producer.send(self.trace_topic, key=rid.encode("utf-8"), value=raw.encode("utf-8"))
            except Exception as exc:
                logger.warning("failed to publish trace event for run %s: %s", rid, exc)
        return event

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
