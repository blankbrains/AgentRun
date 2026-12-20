from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from sqlalchemy.dialects.postgresql import insert as pg_insert

from ..config import Settings, get_settings
from ..db import get_sessionmaker
from ..engine.events import create_kafka_producer
from ..models import TokenLedger, TraceEvent

logger = logging.getLogger(__name__)


def _parse_uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None


def _parse_ts(value: Any) -> datetime:
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
    return datetime.now(timezone.utc)


class TraceConsumer:
    """Independent Kafka consumer group that batch-writes traces and token ledgers.

    The agent worker only appends events to Kafka; it never waits for
    PostgreSQL trace writes, so observability cannot block the main loop.
    """

    def __init__(self, settings: Settings | None = None, *, batch_size: int = 100, flush_interval: float = 0.4):
        self.settings = settings or get_settings()
        self.batch_size = batch_size
        self.flush_interval = flush_interval
        self.session_factory = get_sessionmaker()
        self.consumer: AIOKafkaConsumer | None = None
        self.dlq_producer: AIOKafkaProducer | None = None
        self.buffer: list[dict[str, Any]] = []
        # One raw payload per decoded event in ``buffer`` (same order) so a
        # failed batch can be replayed verbatim to the DLQ.
        self.raw_buffer: list[bytes] = []
        self._last_flush = 0.0
        self._stop = False
        self.stats = {"events": 0, "tokens": 0, "batches": 0, "dlq": 0}

    async def start(self) -> None:
        self.consumer = AIOKafkaConsumer(
            self.settings.kafka_trace_topic,
            bootstrap_servers=self.settings.kafka_bootstrap_servers,
            group_id=self.settings.kafka_trace_group,
            enable_auto_commit=False,
            auto_offset_reset="earliest",
            max_poll_records=200,
        )
        await self.consumer.start()
        self.dlq_producer = await create_kafka_producer(self.settings)
        logger.info(
            "trace consumer started group=%s topic=%s",
            self.settings.kafka_trace_group,
            self.settings.kafka_trace_topic,
        )

    async def stop(self) -> None:
        self._stop = True
        try:
            await self.flush()
        except Exception as exc:  # noqa: BLE001
            logger.warning("final trace flush failed: %s", exc)
        if self.consumer is not None:
            try:
                await self.consumer.stop()
            except Exception:
                pass
        if self.dlq_producer is not None:
            try:
                await self.dlq_producer.stop()
            except Exception:
                pass

    async def run_forever(self) -> None:
        await self.start()
        assert self.consumer is not None
        try:
            while not self._stop:
                batches = await self.consumer.getmany(timeout_ms=400, max_records=200)
                got = 0
                bad_raws: list[bytes] = []
                for _tp, records in batches.items():
                    for record in records:
                        got += 1
                        raw = record.value
                        if isinstance(raw, bytes):
                            try:
                                event = json.loads(raw.decode("utf-8"))
                            except Exception:
                                logger.warning("malformed trace message routed to DLQ")
                                bad_raws.append(raw)
                                continue
                        else:
                            event = raw
                            raw = json.dumps(event, default=str).encode("utf-8")
                        if isinstance(event, dict):
                            self.buffer.append(event)
                            self.raw_buffer.append(raw)
                if bad_raws:
                    # Undecodable payloads can never be written to PostgreSQL:
                    # isolate them in the DLQ immediately (raw_buffer stays
                    # aligned 1:1 with buffer for the failure path).
                    await self._send_dlq(bad_raws)
                    self.stats["dlq"] += len(bad_raws)
                now = asyncio.get_running_loop().time()
                if self.buffer and (len(self.buffer) >= self.batch_size or now - self._last_flush >= self.flush_interval):
                    await self.flush()
                    self._last_flush = now
                elif got == 0 and self.buffer:
                    await self.flush()
                    self._last_flush = now
        except asyncio.CancelledError:
            raise

    async def flush(self) -> None:
        if not self.buffer:
            self.raw_buffer = []
            return
        events = self.buffer
        raws = self.raw_buffer
        self.buffer = []
        self.raw_buffer = []
        trace_rows: list[dict[str, Any]] = []
        token_rows: list[dict[str, Any]] = []
        for event in events:
            event_id = _parse_uuid(event.get("event_id")) or uuid.uuid4()
            run_id = _parse_uuid(event.get("run_id"))
            if run_id is None:
                continue
            etype = str(event.get("type") or "unknown")
            payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
            created_at = _parse_ts(event.get("ts"))
            try:
                seq = int(event.get("seq") or 0)
            except (TypeError, ValueError):
                seq = 0
            if etype == "token.usage":
                token_rows.append(
                    {
                        "event_id": event_id,
                        "run_id": run_id,
                        "step_index": int(payload.get("step") or 0),
                        "provider": str(payload.get("provider") or ""),
                        "model": str(payload.get("model") or ""),
                        "prompt_tokens": int(payload.get("prompt_tokens") or 0),
                        "completion_tokens": int(payload.get("completion_tokens") or 0),
                        "total_tokens": int(payload.get("total_tokens") or 0),
                        "latency_ms": int(payload.get("latency_ms") or 0),
                        "created_at": created_at,
                    }
                )
            else:
                trace_rows.append(
                    {
                        "event_id": event_id,
                        "run_id": run_id,
                        "seq": seq,
                        "event_type": etype,
                        "payload": payload,
                        "created_at": created_at,
                    }
                )
        try:
            async with self.session_factory() as session:
                async with session.begin():
                    if trace_rows:
                        stmt = pg_insert(TraceEvent).values(trace_rows)
                        stmt = stmt.on_conflict_do_nothing(index_elements=["event_id"])
                        await session.execute(stmt)
                    if token_rows:
                        stmt = pg_insert(TokenLedger).values(token_rows)
                        stmt = stmt.on_conflict_do_nothing(index_elements=["event_id"])
                        await session.execute(stmt)
            if self.consumer is not None:
                await self.consumer.commit()
            self.stats["events"] += len(trace_rows)
            self.stats["tokens"] += len(token_rows)
            self.stats["batches"] += 1
        except Exception as exc:  # noqa: BLE001
            logger.error("trace batch write failed (%s events), sending batch to DLQ: %s", len(events), exc)
            await self._send_dlq(raws or [json.dumps(e, default=str).encode("utf-8") for e in events])
            self.stats["dlq"] += len(events)
            try:
                if self.consumer is not None:
                    await self.consumer.commit()
            except Exception:
                pass

    async def _send_dlq(self, raws: list[bytes]) -> None:
        if self.dlq_producer is None:
            return
        for raw in raws:
            try:
                await self.dlq_producer.send(self.settings.kafka_trace_dlq_topic, value=raw)
            except Exception as exc:  # noqa: BLE001
                logger.warning("failed to send trace event to DLQ: %s", exc)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    from ..db import init_db, wait_for_db

    settings = get_settings()
    await wait_for_db()
    await init_db()
    consumer = TraceConsumer(settings)
    loop = asyncio.get_running_loop()
    for sig in ("SIGINT", "SIGTERM"):
        try:
            import signal

            loop.add_signal_handler(getattr(signal, sig), lambda: setattr(consumer, "_stop", True))
        except (NotImplementedError, AttributeError, ValueError):
            pass
    try:
        await consumer.run_forever()
    finally:
        await consumer.stop()


if __name__ == "__main__":
    asyncio.run(main())
