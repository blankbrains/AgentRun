from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
import time
import uuid
from datetime import timedelta
from typing import Any

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from redis.asyncio import Redis
from sqlalchemy import or_, select, update

from ..benchmarks import task_meta
from ..config import Settings, get_settings
from ..tasks import TaskWorkspaceError, load_task_meta, prepare_run_workspace
from ..tool_registry import ToolRegistry
from ..db import get_sessionmaker, init_db, utcnow, wait_for_db
from ..engine.events import EventPublisher, create_kafka_producer
from ..engine.limiter import RateLimiter
from ..engine.lock import RunLock
from ..engine.loop import AgentEngine
from ..engine.replay import ReplayLLMProvider
from ..engine.tools import ReplaySnapshot, ToolProxy
from ..eval.judge import JudgeError, evaluate_run
from ..mcp_client import MCPConnectionError, MCPClient, MCPClientPool, connect_mcp
from ..memory import MemoryStore
from ..models import Run, TraceEvent, ToolSnapshot
from ..providers.base import ProviderConfigError, ProviderProfile
from ..providers.registry import ProviderRegistry
from ..runtime_config import normalize_run_config

logger = logging.getLogger(__name__)


class Worker:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.registry = ProviderRegistry(self.settings)
        self.session_factory = get_sessionmaker()
        self.redis: Redis | None = None
        self.producer: AIOKafkaProducer | None = None
        self.consumer: AIOKafkaConsumer | None = None
        self.publisher: EventPublisher | None = None
        self.limiter: RateLimiter | None = None
        self.mcp_pool = MCPClientPool(
            self.settings.mcp_server_url,
            max_idle=max(1, int(self.settings.worker_max_concurrency)),
        )
        self.worker_id = (
            os.environ.get("AGENTRUN_WORKER_ID")
            or f"worker-{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:4]}"
        )
        self.max_concurrency = max(1, int(self.settings.worker_max_concurrency))
        self._tasks: set[asyncio.Task] = set()
        self._stop = asyncio.Event()
        self._reconciler_task: asyncio.Task | None = None
        self._flush_task: asyncio.Task | None = None

    async def start(self) -> None:
        await wait_for_db()
        await init_db()
        from .. import telemetry

        telemetry.configure(
            enabled=bool(self.settings.otel_enabled),
            endpoint=self.settings.otel_endpoint,
            service_name=self.settings.otel_service_name,
        )
        self.redis = Redis.from_url(self.settings.redis_url, decode_responses=True)
        await self.redis.ping()
        self.producer = await create_kafka_producer(self.settings)
        self.publisher = EventPublisher(
            self.redis,
            self.producer,
            self.settings.kafka_trace_topic,
            redact=bool(self.settings.privacy_redact_traces),
        )
        self.limiter = RateLimiter(self.redis)
        self.consumer = AIOKafkaConsumer(
            self.settings.kafka_runs_topic,
            bootstrap_servers=self.settings.kafka_bootstrap_servers,
            group_id=self.settings.kafka_worker_group,
            enable_auto_commit=True,
            auto_offset_reset="earliest",
            max_poll_records=self.max_concurrency,
            session_timeout_ms=30000,
            heartbeat_interval_ms=10000,
        )
        await self.consumer.start()
        self._reconciler_task = asyncio.create_task(self._reconcile_loop())
        self._flush_task = asyncio.create_task(self._flush_events_loop())
        logger.info(
            "worker %s started concurrency=%s group=%s topic=%s",
            self.worker_id,
            self.max_concurrency,
            self.settings.kafka_worker_group,
            self.settings.kafka_runs_topic,
        )

    async def stop(self) -> None:
        self._stop.set()
        if self._reconciler_task:
            self._reconciler_task.cancel()
        if self._flush_task:
            self._flush_task.cancel()
        for task in list(self._tasks):
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        if self.publisher is not None:
            try:
                await self.publisher.flush()
            except Exception:  # noqa: BLE001
                pass
        if self.consumer is not None:
            try:
                await self.consumer.stop()
            except Exception:
                pass
        if self.producer is not None:
            try:
                await self.producer.stop()
            except Exception:
                pass
        if self.redis is not None:
            try:
                await self.redis.aclose()
            except Exception:
                pass
        try:
            await self.mcp_pool.aclose()
        except Exception:  # noqa: BLE001
            pass
        logger.info("worker %s stopped", self.worker_id)

    async def run_forever(self) -> None:
        await self.start()
        assert self.consumer is not None
        try:
            while not self._stop.is_set():
                self._reap_finished_tasks()
                available = self.max_concurrency - len(self._tasks)
                if available <= 0:
                    await self._wait_any_task(0.5)
                    continue
                try:
                    batches = await self.consumer.getmany(
                        timeout_ms=int(self.settings.worker_poll_timeout_ms),
                        max_records=min(available, 8),
                    )
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    logger.warning("kafka poll failed: %s", exc)
                    await asyncio.sleep(1.0)
                    continue
                for _tp, records in batches.items():
                    for record in records:
                        self._spawn_record(record.value)
        finally:
            await self.stop()

    def _spawn_record(self, raw: Any) -> None:
        payload = raw
        if isinstance(raw, (bytes, bytearray)):
            try:
                payload = json.loads(raw.decode("utf-8"))
            except Exception:
                logger.warning("invalid kafka message, routing to DLQ: %r", raw[:100])
                self._track_task(self._send_run_dlq(raw, "malformed_message"))
                return
        elif isinstance(raw, str):
            try:
                payload = json.loads(raw)
            except Exception:
                self._track_task(self._send_run_dlq(raw, "malformed_message"))
                return
        if not isinstance(payload, dict) or not payload.get("run_id"):
            logger.warning("kafka message without run_id, routing to DLQ")
            self._track_task(self._send_run_dlq(raw, "missing_run_id"))
            return
        run_id = str(payload["run_id"])
        self._track_task(self.process_run(run_id))

    def _track_task(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _send_run_dlq(self, raw: Any, reason: str) -> None:
        """Isolate poison / unprocessable run dispatches in a dedicated DLQ topic."""
        if self.producer is None:
            return
        try:
            if isinstance(raw, (bytes, bytearray)):
                value = bytes(raw)
            elif isinstance(raw, str):
                value = raw.encode("utf-8")
            else:
                value = json.dumps(raw, ensure_ascii=False, default=str).encode("utf-8")
            await self.producer.send(
                self.settings.kafka_runs_dlq_topic,
                value=value,
                headers=[("x-agentrun-dlq-reason", reason.encode("utf-8"))],
            )
            logger.warning("routed run dispatch to DLQ topic %s: %s", self.settings.kafka_runs_dlq_topic, reason)
        except Exception as exc:  # noqa: BLE001
            logger.error("failed to publish to runs DLQ: %s", exc)

    async def _wait_any_task(self, timeout: float) -> None:
        if not self._tasks:
            await asyncio.sleep(timeout)
            return
        done, _ = await asyncio.wait(self._tasks, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            if not task.cancelled():
                exc = task.exception()
                if exc:
                    logger.error("worker task error: %s", exc, exc_info=exc)

    def _reap_finished_tasks(self) -> None:
        for task in list(self._tasks):
            if task.done():
                self._tasks.discard(task)
                if not task.cancelled():
                    exc = task.exception()
                    if exc:
                        logger.error("worker task failed: %s", exc, exc_info=exc)

    # ----------------------------------------------------------- reconcile

    async def _flush_events_loop(self, interval_seconds: float = 1.0) -> None:
        """Bound the trace publish lag of buffered events.

        The publisher batches events (16 events / 0.5s) and the engine flushes
        at step boundaries. Post-run events (memory.written, judge tokens) and
        events of a run that pauses for approval can sit in the shared buffer
        until another event triggers a flush; this loop guarantees they reach
        Kafka/Redis within ~1s.
        """
        try:
            while True:
                await asyncio.sleep(interval_seconds)
                if self.publisher is not None:
                    try:
                        await self.publisher.flush()
                    except Exception:  # noqa: BLE001
                        logger.debug("periodic event flush failed", exc_info=True)
        except asyncio.CancelledError:
            return

    async def _reconcile_loop(self) -> None:
        try:
            await self.reconcile_once()
        except Exception as exc:  # noqa: BLE001
            logger.warning("initial reconcile failed: %s", exc)
        while True:
            try:
                await asyncio.sleep(30)
                await self.reconcile_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning("reconcile loop error: %s", exc)

    async def reconcile_once(self) -> int:
        """Re-dispatch stale running runs (crash recovery) and orphaned queued runs."""
        now = utcnow()
        stale_cutoff = now - timedelta(seconds=int(self.settings.worker_stale_seconds))
        queued_cutoff = now - timedelta(seconds=20)
        queued_retry_cutoff = now - timedelta(seconds=45)
        dispatched = 0
        await self._expire_waiting_approvals(now)
        self._retention_tick = getattr(self, "_retention_tick", 0) + 1
        if self._retention_tick % 20 == 1:  # ~every 10 minutes with the 30s reconcile loop
            await self._cleanup_retention()
        async with self.session_factory() as session:
            result = await session.execute(
                select(Run.id).where(
                    Run.status == "running",
                    or_(Run.heartbeat_at.is_(None), Run.heartbeat_at < stale_cutoff),
                ).limit(20)
            )
            stale_ids = [row[0] for row in result.all()]
            result = await session.execute(
                select(Run.id).where(
                    Run.status == "queued",
                    Run.created_at < queued_cutoff,
                    or_(Run.heartbeat_at.is_(None), Run.heartbeat_at < queued_retry_cutoff),
                ).limit(20)
            )
            queued_ids = [row[0] for row in result.all()]
            for run_id in stale_ids + queued_ids:
                await session.execute(
                    update(Run).where(Run.id == run_id).values(heartbeat_at=now)
                )
            await session.commit()
        for run_id in stale_ids + queued_ids:
            if await self.dispatch_run(str(run_id), kind="resume"):
                dispatched += 1
        if dispatched:
            logger.info("reconciler re-dispatched %s run(s)", dispatched)
        return dispatched

    async def _cleanup_retention(self) -> None:
        """Periodic bounded cleanup of expired runs / traces / memories."""
        try:
            from ..retention import cleanup_expired, retention_config

            cfg = retention_config(self.settings)
            if not any(cfg.values()):
                return
            deleted = await cleanup_expired(self.session_factory, **cfg)
            if any(deleted.values()):
                logger.info("retention cleanup: %s", deleted)
        except Exception as exc:  # noqa: BLE001
            logger.warning("retention cleanup failed: %s", exc)

    async def _expire_waiting_approvals(self, now: Any) -> int:
        """Auto-reject approval gates that sat unanswered past their timeout.

        Runs stuck in ``waiting_approval`` otherwise hang forever with a held
        checkpoint. When a timeout is configured (server default or per-run
        ``approval.timeout_seconds``) expired runs are cancelled with
        ``failure_reason=approval_timeout`` and an ``approval.expired`` trace
        event so the model/operator can see why.
        """
        default_timeout = int(self.settings.approval_timeout_seconds or 0)
        expired_ids: list[uuid.UUID] = []
        async with self.session_factory() as session:
            rows = (
                await session.execute(
                    select(Run).where(Run.status == "waiting_approval").limit(50)
                )
            ).scalars().all()
            for run in rows:
                cfg_timeout = int(((run.config or {}).get("approval") or {}).get("timeout_seconds") or 0)
                timeout = cfg_timeout if cfg_timeout > 0 else default_timeout
                if timeout <= 0:
                    continue
                reference = run.heartbeat_at or run.started_at or run.created_at
                if reference is None:
                    continue
                if (now - reference).total_seconds() < timeout:
                    continue
                run.status = "cancelled"
                run.cancel_requested_at = now
                run.finished_at = now
                run.heartbeat_at = now
                run.failure_reason = "approval_timeout"
                run.error = f"approval was not provided within {timeout}s; run cancelled"
                run.result = {
                    **(run.result or {}),
                    "failure_reason": "approval_timeout",
                    "passed": False,
                    "cost_usd": round(float((run.result or {}).get("cost_usd") or 0.0), 6),
                }
                expired_ids.append(run.id)
            await session.commit()
        for run_id in expired_ids:
            if self.publisher is not None:
                await self.publisher.emit(
                    str(run_id),
                    "approval.expired",
                    {
                        "reason": "approval_timeout",
                        "message": "approval was not provided before the timeout; run cancelled",
                    },
                    flush=True,
                )
                await self.publisher.emit(
                    str(run_id),
                    "run.cancelled",
                    {"status": "cancelled", "reason": "approval_timeout"},
                    flush=True,
                )
            logger.info("approval timeout expired for run %s", run_id)
        return len(expired_ids)

    async def dispatch_run(self, run_id: str, kind: str = "start") -> bool:
        if self.producer is None:
            return False
        try:
            payload = json.dumps({"run_id": run_id, "kind": kind}, ensure_ascii=False)
            await self.producer.send(
                self.settings.kafka_runs_topic, key=run_id.encode("utf-8"), value=payload.encode("utf-8")
            )
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning("failed to dispatch run %s: %s", run_id, exc)
            return False

    # ------------------------------------------------------------ run exec

    async def process_run(self, run_id: str) -> None:
        assert self.redis is not None
        try:
            run_uuid = uuid.UUID(str(run_id))
        except ValueError:
            logger.warning("invalid run id from kafka: %r", run_id)
            return
        lock = await RunLock.acquire(self.redis, str(run_uuid), self.worker_id, ttl_seconds=300)
        if lock is None:
            logger.info("run %s is already being processed by another worker; skipping duplicate", run_id)
            return
        mcp: MCPClient | None = None
        try:
            run = await self._load_runnable_run(run_id, run_uuid)
            if run is None:
                return
            meta = await self._resolve_task_meta(run_id, run)
            if meta is None:
                return
            config = normalize_run_config(run.config or {})
            try:
                self._prepare_workspace(str(run_uuid), run.task_id, meta)
            except TaskWorkspaceError as exc:
                await self._fail_early(run_id, "workspace_error", str(exc))
                return
            if (config.get("git_commit") or {}).get("enabled"):
                await self._init_git_baseline(str(run_uuid))
            provider_name = run.provider or self.registry.default_name
            try:
                profile: ProviderProfile = self.registry.get_profile(provider_name)
            except ProviderConfigError as exc:
                await self._fail_early(run_id, "provider_config", str(exc))
                return

            replay = await self._prepare_replay(run_id, run)
            if replay is None:
                return
            replay_mode, snapshots, verifications, recorded_llm = replay

            try:
                provider = self.registry.build(provider_name)
                if replay_mode == "full":
                    provider = ReplayLLMProvider(profile, recorded_llm or [])
            except ProviderConfigError as exc:
                await self._fail_early(run_id, "provider_config", str(exc))
                return

            try:
                # Reuse a warm pooled MCP session when available; the pool
                # reconnects transparently and the session is returned after
                # the run (broken / expired sessions are discarded).
                mcp = await self.mcp_pool.acquire()
            except MCPConnectionError as exc:
                await provider.aclose()
                await self._fail_early(run_id, "sandbox_error", f"cannot connect to MCP tool server: {exc}")
                return

            tool_registry = ToolRegistry(self.settings)
            external_specs = await self._discover_external_tools(run_id, tool_registry)
            proxy = ToolProxy(
                mcp,
                run_id=run_id,
                task_id=run.task_id,
                limits=config["limits"],
                snapshots=snapshots if replay_mode else None,
                replay_mode=replay_mode,
                registry=tool_registry,
                external_tools=set(external_specs),
            )
            engine = AgentEngine(
                settings=self.settings,
                session_factory=self.session_factory,
                run=run,
                profile=profile,
                provider=provider,
                config=config,
                task_meta=meta,
                events=self.publisher,
                limiter=self.limiter,
                tool_proxy=proxy,
                worker_id=self.worker_id,
                heartbeat_cb=lock.renew,
                replay_llm=replay_mode == "full",
                replay_verifications=verifications if replay_mode else None,
                external_tools=external_specs,
                provider_registry=self.registry,
            )
            try:
                await engine.execute()
            finally:
                await self._close_quietly(provider)
                await self._close_quietly(tool_registry)
            await self._post_run(run_uuid, run_id, config, meta)
        except asyncio.CancelledError:
            logger.info("run %s interrupted by worker shutdown; checkpoint allows resume", run_id)
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("worker failed handling run %s", run_id)
            await self._fail_early(run_id, "internal_error", f"{type(exc).__name__}: {exc}")
            await self._send_run_dlq({"run_id": run_id, "error": str(exc)[:500]}, "worker_exception")
        finally:
            if mcp is not None:
                await self.mcp_pool.release(mcp)
            await lock.release()

    async def _load_runnable_run(self, run_id: str, run_uuid: uuid.UUID) -> Any | None:
        """Load the run row and reject states that must not be executed."""
        async with self.session_factory() as session:
            run = (await session.execute(select(Run).where(Run.id == run_uuid))).scalar_one_or_none()
        if run is None:
            logger.warning("run %s not found; routing dispatch to DLQ", run_id)
            await self._send_run_dlq({"run_id": run_id}, "run_not_found")
            return None
        if run.status in ("succeeded", "failed", "cancelled", "waiting_approval"):
            logger.info("run %s is not runnable (%s); skipping", run_id, run.status)
            return None
        return run

    async def _resolve_task_meta(self, run_id: str, run: Any) -> dict[str, Any] | None:
        if not run.task_id:
            await self._fail_early(run_id, "invalid_task", "run has no task_id")
            return None
        meta = await load_task_meta(self.session_factory, run.task_id, self.settings)
        if meta is None:
            await self._fail_early(run_id, "invalid_task", f"task '{run.task_id}' not found")
            return None
        return meta

    async def _prepare_replay(
        self, run_id: str, run: Any
    ) -> tuple[str | None, list[ReplaySnapshot], list[dict[str, Any]], list[dict[str, Any]] | None] | None:
        """Load recorded artifacts for a replay run; None means the run was failed early."""
        if run.replay_of_run_id is None:
            return None, [], [], None
        replay_mode = run.replay_mode or "full"
        snapshots, verifications, recorded_llm = await self._load_replay_source(
            run.replay_of_run_id, require_llm=(replay_mode == "full")
        )
        if recorded_llm is None and replay_mode == "full":
            await self._fail_early(
                run_id,
                "replay_source_not_ready",
                "source run trace is not fully flushed yet; retry replay shortly",
            )
            return None
        return replay_mode, snapshots, verifications, recorded_llm

    async def _discover_external_tools(self, run_id: str, tool_registry: ToolRegistry) -> dict[str, Any]:
        try:
            discovered = await tool_registry.specs()
        except Exception as exc:  # noqa: BLE001 - external MCP outage must not fail built-ins
            logger.warning("external MCP tool discovery failed for run %s: %s", run_id, exc)
            discovered = {}
        return {name: spec for name, spec in discovered.items() if spec.server is not None}

    @staticmethod
    async def _close_quietly(resource: Any) -> None:
        try:
            if hasattr(resource, "aclose"):
                await resource.aclose()
            elif hasattr(resource, "__aexit__"):
                await resource.__aexit__(None, None, None)
        except Exception:  # noqa: BLE001 - best-effort cleanup
            pass

    async def _post_run(
        self, run_uuid: uuid.UUID, run_id: str, config: dict[str, Any], meta: dict[str, Any]
    ) -> None:
        """Post-processing after a terminal run: memory consolidation + LLM judge."""
        async with self.session_factory() as session:
            status_row = (
                await session.execute(select(Run.status).where(Run.id == run_uuid))
            ).first()
        current_status = status_row[0] if status_row else None
        if current_status in ("succeeded", "failed", "cancelled"):
            await self._maybe_write_memory(run_uuid, config, meta)
            await self._maybe_judge(run_id, config)
            if self.publisher is not None:
                try:
                    await self.publisher.flush()
                except Exception:  # noqa: BLE001
                    pass

    async def _init_git_baseline(self, run_id: str) -> None:
        """Initialize the workspace git repo at baseline so the final commit is a clean diff."""
        try:
            from ..git_ops import ensure_repo

            workspace = self.settings.data_path / "runs" / run_id / "workspace"
            info = await asyncio.to_thread(ensure_repo, workspace)
            if not info.get("ok"):
                logger.warning("git baseline init failed for run %s: %s", run_id, info.get("error"))
        except Exception as exc:  # noqa: BLE001 - git must never break a run
            logger.warning("git baseline init error for run %s: %s", run_id, exc)

    def _prepare_workspace(self, run_id: str, task_id: str, meta: dict[str, Any] | None = None) -> None:
        run_dir = self.settings.data_path / "runs" / run_id
        if meta is None:
            meta = task_meta(task_id, self.settings) or {}
        prepare_run_workspace(run_dir, task_id, meta, self.settings)

    async def _load_replay_source(self, source_run_id: Any, require_llm: bool):
        async with self.session_factory() as session:
            snap_rows = (
                await session.execute(
                    select(ToolSnapshot)
                    .where(ToolSnapshot.run_id == source_run_id)
                    .order_by(ToolSnapshot.id.asc())
                )
            ).scalars().all()
            snapshots = [
                ReplaySnapshot(
                    seq=row.seq,
                    tool_call_id=row.tool_call_id,
                    tool_name=row.tool_name,
                    arguments=row.arguments or {},
                    result=row.result or {},
                )
                for row in snap_rows
            ]
            # Replays may be requested right after the source run finishes; give the
            # trace consumer a short grace period to flush LLM/verification events.
            source_events: list[TraceEvent] = []
            deadline = time.monotonic() + 4.0
            while True:
                source_events = (
                    await session.execute(
                        select(TraceEvent)
                        .where(TraceEvent.run_id == source_run_id)
                        .order_by(TraceEvent.id.asc())
                    )
                ).scalars().all()
                has_terminal = any(
                    e.event_type in ("run.finished", "run.failed", "run.cancelled") for e in source_events
                )
                if has_terminal or time.monotonic() >= deadline:
                    break
                await asyncio.sleep(0.4)
        llm_responses = [e.payload for e in source_events if e.event_type == "llm.response"]
        verifications = [e.payload for e in source_events if e.event_type == "verification.result"]
        recorded_llm = llm_responses if llm_responses else None
        if require_llm and recorded_llm is None:
            recorded_llm = None
        return snapshots, verifications, recorded_llm

    async def _maybe_write_memory(
        self, run_id: uuid.UUID, config: dict[str, Any], meta: dict[str, Any]
    ) -> None:
        memory_cfg = config.get("memory") or {}
        if not memory_cfg.get("enabled", True) or not memory_cfg.get("write_enabled", True):
            return
        try:
            async with self.session_factory() as session:
                run = (
                    await session.execute(select(Run).where(Run.id == run_id))
                ).scalar_one_or_none()
            if run is None:
                return
            store = MemoryStore(self.session_factory, self.settings)
            memory = await store.write_from_run(
                run, meta, memory_cfg, project_id=str(getattr(run, "project_id", "") or "default")
            )
            if memory is not None and self.publisher is not None:
                await self.publisher.emit(
                    str(run_id),
                    "memory.written",
                    {
                        "memory_id": str(memory.id),
                        "scope": memory.scope,
                        "kind": memory.kind,
                        "confidence": memory.confidence,
                        "content": memory.content[:300],
                    },
                )
                logger.info("consolidated %s memory %s for run %s", memory.kind, memory.id, run_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("memory consolidation failed for run %s: %s", run_id, exc)

    async def _maybe_judge(self, run_id: str, config: dict[str, Any]) -> None:
        judge_cfg = ((config.get("evaluation") or {}).get("judge") or {})
        if not judge_cfg.get("enabled"):
            return
        try:
            await evaluate_run(
                self.session_factory,
                uuid.UUID(run_id),
                self.registry,
                provider_name=judge_cfg.get("provider") or None,
                model=judge_cfg.get("model") or None,
                events=self.publisher,
            )
        except JudgeError as exc:
            logger.warning("judge failed for run %s: %s", run_id, exc)
        except Exception as exc:  # noqa: BLE001
            logger.warning("judge error for run %s: %s", run_id, exc)

    async def _fail_early(self, run_id: str, reason: str, message: str) -> None:
        now = utcnow()
        try:
            run_uuid = uuid.UUID(str(run_id))
            async with self.session_factory() as session:
                run = (await session.execute(select(Run).where(Run.id == run_uuid))).scalar_one_or_none()
                if run is None or run.status in ("succeeded", "failed", "cancelled"):
                    return
                result = dict(run.result or {})
                result.update(
                    {
                        "failure_reason": reason,
                        "failure_detail": {"message": message},
                        "passed": False,
                        "diff": "",
                    }
                )
                duration_ms = None
                if run.started_at:
                    duration_ms = int((now - run.started_at).total_seconds() * 1000)
                await session.execute(
                    update(Run)
                    .where(Run.id == run_uuid)
                    .values(
                        status="failed",
                        failure_reason=reason,
                        error=message[:4000],
                        result=result,
                        duration_ms=duration_ms,
                        finished_at=now,
                        heartbeat_at=now,
                    )
                )
                await session.commit()
            if self.publisher is not None:
                await self.publisher.emit(
                    run_id,
                    "run.failed",
                    {
                        "status": "failed",
                        "failure_reason": reason,
                        "error": message[:1500],
                        "steps": 0,
                        "duration_ms": 0,
                    },
                    flush=True,
                )
        except Exception as exc:  # noqa: BLE001
            logger.error("failed to mark run %s failed early: %s", run_id, exc)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = get_settings()
    worker = Worker(settings)
    loop = asyncio.get_running_loop()
    for sig in ("SIGINT", "SIGTERM"):
        try:
            import signal

            loop.add_signal_handler(getattr(signal, sig), worker._stop.set)
        except (NotImplementedError, AttributeError, ValueError):
            pass
    await worker.run_forever()


if __name__ == "__main__":
    asyncio.run(main())
