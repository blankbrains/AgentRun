from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any, Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from redis.asyncio import Redis
from sqlalchemy import Float, String, case, delete, desc, func, or_, select, tuple_, update, cast
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..auth import ROLE_ADMIN, ROLE_APPROVER, ROLE_REQUESTER, has_roles, resolve_principal
from ..benchmarks import list_task_metas, seed_benchmark_tasks, task_meta, task_public
from ..config import Settings, get_settings
from ..harness import HarnessConfigError, list_harness_profiles
from ..harness.runtime import resolve_profile_binding
from ..db import dispose_engine, get_sessionmaker, init_db, utcnow, wait_for_db
from ..engine.events import EventPublisher, create_kafka_producer, event_channel
from ..engine.tools import EXPOSED_TOOL_NAMES
from ..eval.judge import JudgeError, evaluate_run
from ..eval.report import compare_summaries, experiment_report
from ..memory import MemoryStore
from ..models import (
    BenchmarkTask,
    Checkpoint,
    CustomTask,
    Experiment,
    ExperimentItem,
    Memory,
    MemoryAudit,
    ProjectQuota,
    Run,
    RunApproval,
    RunJudgement,
    TokenLedger,
    TraceEvent,
)
from ..quotas import QuotaExceeded, check_quota, resolve_limits, usage_snapshot
from ..providers.base import ProviderConfigError
from ..providers.health import probe_provider, provider_health
from ..providers.registry import ProviderRegistry
from ..runtime_config import DEFAULT_RUN_CONFIG, deep_merge, normalize_run_config
from ..tasks import (
    TaskWorkspaceError,
    custom_task_definition,
    custom_task_meta,
    custom_task_public,
    load_task_meta,
    same_custom_task_definition,
    valid_task_id,
    validate_workspace_spec,
)
from ..serializers import (
    checkpoint_summary,
    iso,
    judgement_to_dict,
    run_compact,
    run_to_dict,
    token_ledger_to_dict,
    trace_event_to_dict,
)

logger = logging.getLogger(__name__)

APP_SETTINGS = get_settings()

# Upper bound for trace events returned in one SSE snapshot / HTTP trace page.
_TRACE_SNAPSHOT_LIMIT = 2000


@asynccontextmanager
async def lifespan(app):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = APP_SETTINGS
    await wait_for_db()
    await init_db()
    from .. import telemetry

    telemetry.configure(
        enabled=bool(settings.otel_enabled),
        endpoint=settings.otel_endpoint,
        service_name=settings.otel_service_name,
    )
    session_factory = get_sessionmaker()
    await seed_benchmark_tasks(session_factory, settings)
    registry = ProviderRegistry(settings)
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    await redis.ping()
    producer = None
    for attempt in range(15):
        try:
            producer = await create_kafka_producer(settings)
            break
        except Exception as exc:  # noqa: BLE001
            logger.warning("kafka not ready in API (%s/15): %s", attempt + 1, exc)
            await asyncio.sleep(1.0)
    publisher = EventPublisher(
        redis, producer, settings.kafka_trace_topic, redact=bool(settings.privacy_redact_traces)
    )
    app.state.settings = settings
    app.state.registry = registry
    app.state.redis = redis
    app.state.producer = producer
    app.state.publisher = publisher
    app.state.session_factory = session_factory
    logger.info("AgentRun API started (providers=%s, kafka=%s)", list(registry.profiles), bool(producer))
    try:
        yield
    finally:
        try:
            await publisher.flush()
        except Exception:
            pass
        if app.state.producer is not None:
            try:
                await app.state.producer.stop()
            except Exception:
                pass
        try:
            await redis.aclose()
        except Exception:
            pass
        await dispose_engine()


app = FastAPI(title="AgentRun API", version="0.1.0", lifespan=lifespan)
_cors_origins = [o.strip() for o in APP_SETTINGS.cors_origins.split(",") if o.strip()] or ["*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --------------------------------------------------------------------------
# Request schemas


class RunCreateRequest(BaseModel):
    task_id: str | None = None
    task: dict[str, Any] | None = None
    provider: str | None = None
    model: str | None = None
    config: dict[str, Any] | None = None
    prompt: str | None = None
    project_id: str | None = None


class CustomTaskCreateRequest(BaseModel):
    id: str = Field(min_length=1, max_length=128)
    project_id: str | None = None
    title: str | None = None
    category: str = "custom"
    issue: str = Field(default="", max_length=200_000)
    test_command: str = ""
    workspace: dict[str, Any] | None = None
    config: dict[str, Any] | None = None
    created_by: str | None = None


class ReplayRequest(BaseModel):
    mode: Literal["full", "tool_snapshot"] = "full"
    provider: str | None = None
    model: str | None = None
    config: dict[str, Any] | None = None


class ResumeRequest(BaseModel):
    config: dict[str, Any] | None = None


class ExperimentCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    project_id: str | None = None
    task_ids: list[str] | None = None
    limit: int = Field(default=5, ge=0, le=100)
    provider: str | None = None
    model: str | None = None
    config: dict[str, Any] | None = None
    judge_enabled: bool | None = None


class ProjectQuotaRequest(BaseModel):
    max_concurrent_runs: int | None = Field(default=None, ge=0, le=10000)
    max_runs_per_hour: int | None = Field(default=None, ge=0, le=100000)
    monthly_cost_usd: float | None = Field(default=None, ge=0.0, le=1_000_000.0)


class JudgeRequest(BaseModel):
    provider: str | None = None
    model: str | None = None


class ApproveRequest(BaseModel):
    decision: Literal["approved", "rejected"]
    tool_call_id: str | None = None
    comment: str | None = None
    actor: str | None = None


# --------------------------------------------------------------------------
# Dependencies / helpers


async def require_auth(request: Request) -> None:
    token = request.app.state.settings.api_token
    if not token:
        return
    supplied = request.headers.get("x-api-key")
    if not supplied:
        auth = request.headers.get("authorization") or ""
        if auth.lower().startswith("bearer "):
            supplied = auth[7:].strip()
    if not supplied or not hmac.compare_digest(supplied, token):
        raise HTTPException(status_code=401, detail="invalid or missing API token")


def _project_id(explicit: str | None, request: Request | None = None) -> str:
    """Project namespace: explicit body field > X-AgentRun-Project header > default."""
    value = explicit or (request.headers.get("x-agentrun-project") if request is not None else None) or ""
    cleaned = "".join(ch for ch in str(value).strip() if ch.isalnum() or ch in "_-.")[:64]
    return cleaned or "default"


def _body_hash(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _actor(request: Request, explicit: str | None = None) -> str:
    """Best-effort operator identity for audit records (header, body, or default)."""
    value = (
        explicit
        or request.headers.get("x-agentrun-actor")
        or request.headers.get("x-forwarded-user")
        or ""
    ).strip()
    return value[:128] or "anonymous"


def _require_role(request: Request, *roles: str) -> None:
    """Enforce operator roles on a mutating endpoint.

    The role headers come from the authenticating gateway. With
    ``AGENTRUN_AUTH_REQUIRE_ROLES=false`` (default) callers without role headers
    are treated as legacy open access; with it enabled a missing or
    insufficient role returns 403.
    """
    principal = resolve_principal(request.headers)
    settings = request.app.state.settings
    required = bool(getattr(settings, "auth_require_roles", False))
    if not required and not principal.role_header_present:
        return
    if has_roles(principal, *roles, allow_anonymous=not required):
        return
    raise HTTPException(
        status_code=403,
        detail=f"role required: one of {', '.join(roles)} (caller actor={principal.actor})",
    )


public_router = APIRouter(prefix="/api/v1")
router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_auth)])


def _session_factory(request: Request) -> async_sessionmaker[AsyncSession]:
    return request.app.state.session_factory


async def _ensure_producer(request: Request):
    if request.app.state.producer is None:
        try:
            producer = await create_kafka_producer(request.app.state.settings)
            request.app.state.producer = producer
            request.app.state.publisher.producer = producer
        except Exception as exc:  # noqa: BLE001
            logger.warning("cannot create kafka producer: %s", exc)
            return None
    return request.app.state.producer


async def _dispatch_run(request: Request, run_id: Any, kind: str = "start") -> bool:
    producer = await _ensure_producer(request)
    if producer is None:
        return False
    try:
        payload = json.dumps({"run_id": str(run_id), "kind": kind}).encode("utf-8")
        await producer.send(
            request.app.state.settings.kafka_runs_topic, key=str(run_id).encode("utf-8"), value=payload
        )
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("failed to dispatch run %s: %s", run_id, exc)
        return False


async def _load_run(request: Request, run_id: uuid.UUID) -> Run:
    async with _session_factory(request)() as session:
        run = (await session.execute(select(Run).where(Run.id == run_id))).scalar_one_or_none()
    if run is None:
        raise HTTPException(status_code=404, detail="run not found")
    return run


async def _run_trace(
    session: AsyncSession,
    run_id: uuid.UUID,
    after_id: int | None = None,
    *,
    limit: int | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    stmt = select(TraceEvent).where(TraceEvent.run_id == run_id)
    if after_id is not None:
        stmt = stmt.where(TraceEvent.id > after_id)
    stmt = stmt.order_by(TraceEvent.id.asc())
    if limit is not None:
        stmt = stmt.limit(int(limit))
    events = (await session.execute(stmt)).scalars().all()
    tokens = (
        await session.execute(
            select(TokenLedger).where(TokenLedger.run_id == run_id).order_by(TokenLedger.id.asc())
        )
    ).scalars().all()
    return [trace_event_to_dict(e) for e in events], [token_ledger_to_dict(t) for t in tokens]


def _resolve_provider(
    registry: ProviderRegistry,
    provider: str | None,
    model: str | None,
    *,
    profile_defaults: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """Resolve the effective provider/model: request > profile binding > default.

    A harness profile may bind a provider/model (``provider`` / ``model``
    fields in harness.yaml) so a business scenario keeps using its tuned
    model when the request does not override it.
    """
    defaults = profile_defaults or {}
    provider_name = provider or str(defaults.get("provider") or "") or registry.default_name
    try:
        profile = registry.get_profile(provider_name)
    except ProviderConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return provider_name, (model or str(defaults.get("model") or "") or profile.model)


def _new_run(
    *,
    run_id: uuid.UUID | None = None,
    task_id: str,
    meta: dict[str, Any],
    provider: str,
    model: str,
    config: dict[str, Any],
    prompt: str | None = None,
    replay_of_run_id: uuid.UUID | None = None,
    replay_mode: str | None = None,
    created_by: str = "anonymous",
    project_id: str = "default",
) -> Run:
    task_type = str(meta.get("task_type") or "code_fix")
    if meta.get("workspace") is not None:
        task_type = "custom"
    return Run(
        id=run_id or uuid.uuid4(),
        task_id=task_id,
        task_title=meta.get("title", task_id),
        task_type=task_type,
        project_id=project_id or "default",
        provider=provider,
        model=model,
        status="queued",
        prompt=prompt,
        config=config,
        replay_of_run_id=replay_of_run_id,
        replay_mode=replay_mode,
        resume_count=0,
        created_by=created_by,
    )


# --------------------------------------------------------------------------
# Public / system endpoints


@public_router.get("/health")
async def health(request: Request) -> dict[str, Any]:
    status = {"status": "ok", "version": request.app.state.settings.version, "db": "unknown", "redis": "unknown"}
    try:
        async with request.app.state.session_factory() as session:
            await session.execute(select(1))
        status["db"] = "ok"
    except Exception as exc:  # noqa: BLE001
        status["db"] = f"error: {exc}"
        status["status"] = "degraded"
    try:
        await request.app.state.redis.ping()
        status["redis"] = "ok"
    except Exception as exc:  # noqa: BLE001
        status["redis"] = f"error: {exc}"
        status["status"] = "degraded"
    status["kafka"] = "ok" if request.app.state.producer is not None else "unavailable"
    status["mcp_tools"] = sorted(EXPOSED_TOOL_NAMES)
    return status


@public_router.get("/meta")
async def meta(request: Request) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    registry: ProviderRegistry = request.app.state.registry
    return {
        "app": settings.app_name,
        "version": settings.version,
        "default_provider": registry.default_name,
        "judge_provider": registry.judge_default_name,
        "default_run_config": DEFAULT_RUN_CONFIG,
        "tool_names": sorted(EXPOSED_TOOL_NAMES),
        "event_types": [
            "run.started",
            "context.built",
            "context.overflow_retry",
            "context.compacted",
            "llm.delta",
            "subagent.finished",
            "llm.response",
            "llm.retry",
            "tool.call",
            "tool.result",
            "checkpoint.saved",
            "verification.result",
            "circuit_breaker.tripped",
            "memory.retrieved",
            "memory.written",
            "memory.updated",
            "approval.expired",
            "plan.updated",
            "guard.tool_loop",
            "approval.requested",
            "approval.resolved",
            "harness.policy_blocked",
            "harness.plugin",
            "progress.clean_state_failed",
            "git.committed",
            "run.finished",
            "run.failed",
            "run.cancelled",
        ],
        "run_statuses": ["queued", "running", "waiting_approval", "succeeded", "failed", "cancelled"],
        "auth_require_roles": bool(getattr(settings, "auth_require_roles", False)),
        "approval_require_separate_actor": bool(
            getattr(settings, "approval_require_separate_actor", False)
        ),
    }


@public_router.get("/providers")
async def list_providers(request: Request) -> dict[str, Any]:
    registry: ProviderRegistry = request.app.state.registry
    return {
        "items": registry.list_public(),
        "default": registry.default_name,
        "judge_default": registry.judge_default_name,
    }


@public_router.get("/providers/health")
async def providers_health(request: Request, probe: bool = False) -> dict[str, Any]:
    """Provider breaker state, optionally with an active probe per provider."""
    registry: ProviderRegistry = request.app.state.registry
    items: list[dict[str, Any]] = []
    for name, profile in registry.profiles.items():
        state = provider_health.snapshot(
            name,
            cooldown_seconds=float(getattr(profile, "breaker_cooldown_seconds", 0.0) or 0.0),
            threshold=int(getattr(profile, "breaker_failures", 0) or 0),
        )
        if probe:
            state["probe"] = await probe_provider(profile)
        items.append(state)
    return {"items": items, "default": registry.default_name}


@public_router.get("/harness/profiles")
async def harness_profiles(request: Request) -> dict[str, Any]:
    """List declarative Harness profiles (business configurations) available to runs."""
    try:
        return list_harness_profiles(request.app.state.settings)
    except HarnessConfigError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@public_router.get("/stats/overview")
async def overview(request: Request, project_id: str | None = None) -> dict[str, Any]:
    effective_project = project_id or request.headers.get("x-agentrun-project")
    project_cond = Run.project_id == _project_id(effective_project) if effective_project else None
    async with request.app.state.session_factory() as session:
        total_stmt = select(func.count()).select_from(Run)
        if project_cond is not None:
            total_stmt = total_stmt.where(project_cond)
        total = (await session.execute(total_stmt)).scalar_one()
        rows_stmt = select(Run.status, func.count()).group_by(Run.status)
        if project_cond is not None:
            rows_stmt = rows_stmt.where(project_cond)
        rows = (await session.execute(rows_stmt)).all()
        by_status = {status: int(count) for status, count in rows}
        passed_stmt = select(func.count()).select_from(Run).where(Run.verification_passed.is_(True))
        if project_cond is not None:
            passed_stmt = passed_stmt.where(project_cond)
        passed = (await session.execute(passed_stmt)).scalar_one()
        terminal = ("succeeded", "failed", "cancelled")
        agg_stmt = select(
            func.coalesce(func.avg(Run.total_tokens), 0.0),
            func.coalesce(func.sum(Run.total_tokens), 0),
            func.coalesce(func.avg(Run.duration_ms), 0.0),
        ).where(Run.status.in_(terminal), Run.total_tokens > 0)
        if project_cond is not None:
            agg_stmt = agg_stmt.where(project_cond)
        agg = (await session.execute(agg_stmt)).one()
        finished = sum(by_status.get(s, 0) for s in ("succeeded", "failed"))
        return {
            "total_runs": int(total),
            "by_status": by_status,
            "running": by_status.get("running", 0),
            "queued": by_status.get("queued", 0),
            "succeeded": by_status.get("succeeded", 0),
            "failed": by_status.get("failed", 0),
            "cancelled": by_status.get("cancelled", 0),
            "passed": int(passed),
            "pass_rate": round(int(passed) / finished, 4) if finished else 0.0,
            "avg_tokens": round(float(agg[0] or 0), 1),
            "total_tokens": int(agg[1] or 0),
            "avg_duration_ms": round(float(agg[2] or 0), 1),
        }


@public_router.get("/metrics")
async def metrics(request: Request) -> Any:
    """Prometheus text-format metrics for runs, tokens and costs.

    Kept dependency-free (no prometheus_client): a handful of gauges/counters
    derived from PostgreSQL are enough for dashboards and alerting on an
    internal deployment.
    """
    async with request.app.state.session_factory() as session:
        rows = (
            await session.execute(
                select(
                    Run.status,
                    func.count(),
                    func.coalesce(func.sum(Run.total_tokens), 0),
                    func.coalesce(func.sum(func.cast(Run.result["cost_usd"].astext, Float)), 0.0),
                ).group_by(Run.status)
            )
        ).all()
        total = (await session.execute(select(func.count()).select_from(Run))).scalar_one()
        waiting = (await session.execute(select(func.count()).select_from(Run).where(Run.status == "waiting_approval"))).scalar_one()
        failure_rows = (
            await session.execute(
                select(Run.failure_reason, func.count())
                .where(Run.status == "failed", Run.failure_reason.is_not(None))
                .group_by(Run.failure_reason)
            )
        ).all()
        tool_name_expr = TraceEvent.payload["tool_name"].astext
        is_error_expr = TraceEvent.payload["is_error"].astext
        tool_rows = (
            await session.execute(
                select(
                    tool_name_expr,
                    func.count(),
                    func.sum(case((is_error_expr == "true", 1), else_=0)),
                )
                .where(TraceEvent.event_type == "tool.result")
                .group_by(tool_name_expr)
            )
        ).all()
        scores = (
            await session.execute(select(RunJudgement.score).where(RunJudgement.layer == "llm_judge"))
        ).scalars().all()
    lines: list[str] = [
        "# HELP agentrun_runs_total Total number of runs",
        "# TYPE agentrun_runs_total counter",
        f"agentrun_runs_total {int(total)}",
    ]
    for status, count, tokens, cost in rows:
        lines.append(f'agentrun_runs_by_status{{status="{status}"}} {int(count)}')
        lines.append(f'agentrun_tokens_by_status{{status="{status}"}} {int(tokens or 0)}')
        lines.append(f'agentrun_cost_usd_by_status{{status="{status}"}} {float(cost or 0.0):.6f}')
    lines.append("# HELP agentrun_waiting_approval Runs currently waiting for operator approval")
    lines.append("# TYPE agentrun_waiting_approval gauge")
    lines.append(f"agentrun_waiting_approval {int(waiting)}")
    lines.append("# HELP agentrun_runs_failed_total Runs failed grouped by failure reason")
    lines.append("# TYPE agentrun_runs_failed_total counter")
    for reason, count in failure_rows:
        label = str(reason).replace('"', "")
        lines.append(f'agentrun_runs_failed_total{{reason="{label}"}} {int(count)}')
    lines.append("# HELP agentrun_tool_results_total Tool results grouped by tool name")
    lines.append("# TYPE agentrun_tool_results_total counter")
    for tool_name, count, errors in tool_rows:
        if not tool_name:
            continue
        label = str(tool_name).replace('"', "")
        lines.append(f'agentrun_tool_results_total{{tool="{label}"}} {int(count)}')
        lines.append(f'agentrun_tool_errors_total{{tool="{label}"}} {int(errors or 0)}')
    if scores:
        avg_score = sum(float(s or 0.0) for s in scores) / len(scores)
        lines.append("# HELP agentrun_judge_score_avg Average LLM judge score across judged runs")
        lines.append("# TYPE agentrun_judge_score_avg gauge")
        lines.append(f"agentrun_judge_score_avg {avg_score:.4f}")
    body = "\n".join(lines) + "\n"
    return Response(content=body, media_type="text/plain; version=0.0.4")


# --------------------------------------------------------------------------
# Benchmark catalog


@public_router.get("/benchmarks/tasks")
async def benchmark_tasks(
    request: Request,
    category: str | None = None,
    difficulty: str | None = None,
    search: str | None = None,
) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    metas = {m["id"]: m for m in list_task_metas(settings)}
    async with request.app.state.session_factory() as session:
        stmt = select(BenchmarkTask).order_by(BenchmarkTask.id.asc())
        if category:
            stmt = stmt.where(BenchmarkTask.category == category)
        if difficulty:
            stmt = stmt.where(BenchmarkTask.difficulty == difficulty)
        if search:
            pattern = f"%{search}%"
            stmt = stmt.where(
                BenchmarkTask.title.ilike(pattern)
                | BenchmarkTask.issue.ilike(pattern)
                | BenchmarkTask.id.ilike(pattern)
            )
        rows = (await session.execute(stmt)).scalars().all()
        cat_rows = (
            await session.execute(
                select(BenchmarkTask.category, func.count()).group_by(BenchmarkTask.category)
            )
        ).all()
    items = []
    for row in rows:
        meta = metas.get(row.id, {})
        item = task_public(
            {
                "id": row.id,
                "title": row.title,
                "category": row.category,
                "difficulty": row.difficulty,
                "issue": row.issue,
                "test_command": row.test_command,
                "tags": row.tags,
                "timeout_seconds": row.timeout_seconds,
                "repo_files": row.repo_files,
                "fail_to_pass": meta.get("fail_to_pass", []),
            }
        )
        items.append(item)
    return {
        "items": items,
        "total": len(items),
        "categories": {c: int(n) for c, n in cat_rows},
    }


@public_router.get("/benchmarks/tasks/{task_id}")
async def benchmark_task_detail(request: Request, task_id: str) -> dict[str, Any]:
    meta = task_meta(task_id, request.app.state.settings)
    if meta is None:
        raise HTTPException(status_code=404, detail="benchmark task not found")
    meta = {**meta, "repo_files": sum(1 for p in (request.app.state.settings.benchmarks_path / "tasks" / task_id / "repo").rglob("*") if p.is_file())}
    return task_public(meta)


# --------------------------------------------------------------------------
# Runs


@router.post("/tasks", status_code=201)
async def create_task(request: Request, payload: CustomTaskCreateRequest) -> dict[str, Any]:
    """Register a custom task (inline workspace + issue + optional test command)."""
    _require_role(request, ROLE_REQUESTER, ROLE_APPROVER, ROLE_ADMIN)
    settings: Settings = request.app.state.settings
    task_id = payload.id.strip()
    if not valid_task_id(task_id):
        raise HTTPException(
            status_code=400,
            detail="task id must match ^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$",
        )
    if task_meta(task_id, settings) is not None:
        raise HTTPException(status_code=409, detail=f"task '{task_id}' collides with a benchmark task")
    try:
        kind = validate_workspace_spec(payload.workspace)
    except TaskWorkspaceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    workspace = dict(payload.workspace or {})
    workspace["type"] = kind
    actor = _actor(request)
    if actor == "anonymous" and payload.created_by:
        actor = str(payload.created_by).strip()[:128] or "anonymous"
    row = CustomTask(
        id=task_id,
        project_id=_project_id(payload.project_id, request),
        title=(payload.title or task_id).strip()[:255],
        category=(payload.category or "custom").strip()[:64] or "custom",
        issue=payload.issue or "",
        test_command=(payload.test_command or "").strip(),
        workspace=workspace,
        config=normalize_run_config(payload.config),
        created_by=actor,
    )
    async with _session_factory(request)() as session:
        try:
            async with session.begin():
                session.add(row)
        except IntegrityError as exc:
            raise HTTPException(status_code=409, detail=f"task '{task_id}' already exists") from exc
    return custom_task_public(custom_task_meta(row))


@public_router.get("/tasks")
async def list_tasks(request: Request, limit: int = Query(default=200, ge=1, le=500)) -> dict[str, Any]:
    async with _session_factory(request)() as session:
        rows = (
            await session.execute(
                select(CustomTask).order_by(desc(CustomTask.created_at)).limit(limit)
            )
        ).scalars().all()
    items = [custom_task_public(custom_task_meta(r)) for r in rows]
    return {"items": items, "total": len(items)}


async def _resolve_or_create_task(
    request: Request, settings: Settings, payload: RunCreateRequest
) -> tuple[str, dict[str, Any]]:
    """Resolve ``payload.task_id`` / inline ``payload.task`` to (task_id, meta)."""
    if payload.task is not None:
        return await _materialize_inline_task(request, settings, payload.task)
    if not payload.task_id:
        raise HTTPException(status_code=400, detail="task_id or inline task is required")
    meta = await load_task_meta(_session_factory(request), payload.task_id, settings)
    if meta is None:
        raise HTTPException(status_code=404, detail=f"task '{payload.task_id}' not found")
    return payload.task_id, meta


async def _materialize_inline_task(
    request: Request, settings: Settings, inline: dict[str, Any]
) -> tuple[str, dict[str, Any]]:
    """Persist an inline task definition as a custom task (idempotent by id)."""
    raw_id = str(inline.get("id") or "").strip() or f"custom-{uuid.uuid4().hex[:12]}"
    if not valid_task_id(raw_id):
        raise HTTPException(
            status_code=400,
            detail="task.id must match ^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$",
        )
    try:
        definition = custom_task_definition(raw_id, inline)
    except TaskWorkspaceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    existing = await load_task_meta(_session_factory(request), raw_id, settings)
    if existing is not None:
        if existing.get("task_type") != "custom":
            raise HTTPException(status_code=409, detail=f"task '{raw_id}' collides with a benchmark task")
        # Exact replay (same id, identical definition) stays idempotent; a
        # different definition under the same id is rejected instead of being
        # silently ignored.
        if not same_custom_task_definition(existing, definition):
            raise HTTPException(
                status_code=409,
                detail=(
                    f"custom task '{raw_id}' already exists with a different definition; "
                    "use a new task id or update it via POST /tasks"
                ),
            )
        return raw_id, existing
    row = CustomTask(
        id=raw_id,
        created_by=_actor(request),
        **definition,
    )
    async with _session_factory(request)() as session:
        try:
            async with session.begin():
                session.add(row)
        except IntegrityError:
            pass
    return raw_id, custom_task_meta(row)


async def _release_idempotency(redis: Redis, lock_key: str | None) -> None:
    """Drop the idempotency reservation and its body hash after a failed create."""
    if not lock_key:
        return
    try:
        suffix = lock_key.split("agentrun:idem:create:", 1)[-1]
        await redis.delete(lock_key, f"agentrun:idem:body:{suffix}")
    except Exception:  # noqa: BLE001
        pass


async def _reserve_idempotency(
    request: Request, redis: Redis, payload: RunCreateRequest, response: Response
) -> tuple[str | None, dict[str, Any] | None, uuid.UUID]:
    """Reserve the idempotency key.

    Returns ``(lock_key, None, run_id)`` for a fresh request (the caller must
    create the run with the returned id so later replays can find it), or
    ``(None, existing_run_dict, run_id)`` when the key replays an existing
    request. A different body under the same key is rejected with 409.
    """
    idem_key = request.headers.get("Idempotency-Key")
    run_id = uuid.uuid4()
    if not idem_key:
        return None, None, run_id
    lock_key = f"agentrun:idem:create:{idem_key}"
    body_key = f"agentrun:idem:body:{idem_key}"
    body_hash = _body_hash(
        {
            "task_id": payload.task_id,
            "task": payload.task,
            "provider": payload.provider,
            "model": payload.model,
            "config": payload.config,
            "prompt": payload.prompt,
        }
    )
    acquired = await redis.set(lock_key, str(run_id), nx=True, ex=86400)
    if acquired:
        await redis.set(body_key, body_hash, ex=86400)
        return lock_key, None, run_id
    existing_id = await redis.get(lock_key)
    existing_run = None
    if existing_id:
        try:
            existing_uuid = uuid.UUID(str(existing_id))
        except ValueError:
            existing_uuid = None
        if existing_uuid is not None:
            for _ in range(10):
                async with _session_factory(request)() as session:
                    existing_run = (
                        await session.execute(select(Run).where(Run.id == existing_uuid))
                    ).scalar_one_or_none()
                if existing_run is not None:
                    break
                await asyncio.sleep(0.1)
    if existing_run is None:
        raise HTTPException(status_code=409, detail="duplicate request is still being processed; retry")
    # Same idempotency key but a different body is a client bug, not a retry:
    # refuse instead of silently replaying the old run.
    stored_hash = await redis.get(body_key)
    if stored_hash and stored_hash != body_hash:
        raise HTTPException(
            status_code=409,
            detail="Idempotency-Key was already used with a different request body",
        )
    response.status_code = 200
    response.headers["Idempotent-Replayed"] = "true"
    return None, run_to_dict(existing_run), existing_run.id


@router.post("/runs", status_code=201)
async def create_run(
    payload: RunCreateRequest, request: Request, response: Response
) -> dict[str, Any]:
    _require_role(request, ROLE_REQUESTER, ROLE_APPROVER, ROLE_ADMIN)
    settings: Settings = request.app.state.settings
    registry: ProviderRegistry = request.app.state.registry
    redis: Redis = request.app.state.redis

    lock_key, replayed, reserved_run_id = await _reserve_idempotency(request, redis, payload, response)
    if replayed is not None:
        return replayed

    try:
        task_id, meta = await _resolve_or_create_task(request, settings, payload)
    except Exception:
        # Release the reservation so a corrected retry with the same key is
        # not stuck behind a 409 until the key expires.
        await _release_idempotency(redis, lock_key)
        raise
    base_config = meta.get("config") if isinstance(meta.get("config"), dict) else None
    requested_config = deep_merge(base_config or {}, payload.config or {})
    profile_binding = resolve_profile_binding(requested_config, settings)
    provider_name, model = _resolve_provider(
        registry, payload.provider, payload.model, profile_defaults=profile_binding
    )
    config = normalize_run_config(requested_config)
    project_id = _project_id(payload.project_id, request)

    run = _new_run(
        run_id=reserved_run_id,
        task_id=task_id,
        meta=meta,
        provider=provider_name,
        model=model,
        config=config,
        prompt=payload.prompt,
        created_by=_actor(request),
        project_id=project_id,
    )
    try:
        async with _session_factory(request)() as session:
            async with session.begin():
                try:
                    await check_quota(session, settings, project_id, pending_runs=1)
                except QuotaExceeded as exc:
                    raise HTTPException(status_code=429, detail=str(exc)) from exc
                session.add(run)
    except HTTPException:
        await _release_idempotency(redis, lock_key)
        raise
    except Exception as exc:
        await _release_idempotency(redis, lock_key)
        logger.exception("failed to create run")
        raise HTTPException(status_code=500, detail=f"failed to create run: {exc}") from exc

    dispatched = await _dispatch_run(request, run.id, kind="start")
    result = run_to_dict(run)
    result["dispatched"] = dispatched
    return result


@router.get("/runs")
async def list_runs(
    request: Request,
    status: str | None = None,
    task_id: str | None = None,
    provider: str | None = None,
    q: str | None = None,
    project_id: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    conditions = []
    if status:
        conditions.append(Run.status == status)
    if task_id:
        conditions.append(Run.task_id == task_id)
    if provider:
        conditions.append(Run.provider == provider)
    if q and q.strip():
        like = f"%{q.strip()}%"
        conditions.append(
            or_(
                Run.task_id.ilike(like),
                Run.task_title.ilike(like),
                Run.created_by.ilike(like),
                cast(Run.id, String).ilike(like),
            )
        )
    header_project = request.headers.get("x-agentrun-project")
    effective_project = project_id or header_project
    if effective_project:
        conditions.append(Run.project_id == _project_id(effective_project))
    async with _session_factory(request)() as session:
        count_stmt = select(func.count()).select_from(Run)
        stmt = select(Run).order_by(desc(Run.created_at), desc(Run.id)).limit(limit).offset(offset)
        for cond in conditions:
            count_stmt = count_stmt.where(cond)
            stmt = stmt.where(cond)
        total = (await session.execute(count_stmt)).scalar_one()
        runs = (await session.execute(stmt)).scalars().all()
    return {"items": [run_compact(r) for r in runs], "total": int(total), "limit": limit, "offset": offset}


@router.get("/runs/{run_id}")
async def get_run(request: Request, run_id: uuid.UUID) -> dict[str, Any]:
    async with _session_factory(request)() as session:
        run = (await session.execute(select(Run).where(Run.id == run_id))).scalar_one_or_none()
        if run is None:
            raise HTTPException(status_code=404, detail="run not found")
        judgements = (
            await session.execute(
                select(RunJudgement)
                .where(RunJudgement.run_id == run_id)
                .order_by(desc(RunJudgement.id))
                .limit(5)
            )
        ).scalars().all()
        data = run_to_dict(run)
        data["judgements"] = [judgement_to_dict(j) for j in judgements]
        return data


@router.get("/runs/{run_id}/trace")
async def get_run_trace(
    request: Request,
    run_id: uuid.UUID,
    after_id: int | None = None,
    limit: int = Query(default=_TRACE_SNAPSHOT_LIMIT, ge=1, le=10000),
) -> dict[str, Any]:
    async with _session_factory(request)() as session:
        run = (await session.execute(select(Run).where(Run.id == run_id))).scalar_one_or_none()
        if run is None:
            raise HTTPException(status_code=404, detail="run not found")
        events, tokens = await _run_trace(session, run_id, after_id, limit=limit)
    last_id = events[-1]["id"] if events and events[-1].get("id") is not None else None
    has_more = False
    if len(events) >= limit and last_id is not None:
        async with _session_factory(request)() as session:
            has_more = (
                await session.execute(
                    select(TraceEvent.id).where(TraceEvent.run_id == run_id, TraceEvent.id > last_id).limit(1)
                )
            ).first() is not None
    return {
        "run_id": str(run_id),
        "events": events,
        "tokens": tokens,
        "total_events": len(events),
        "last_id": last_id,
        "has_more": has_more,
    }


@router.get("/runs/{run_id}/checkpoints")
async def list_checkpoints(request: Request, run_id: uuid.UUID) -> dict[str, Any]:
    async with _session_factory(request)() as session:
        run = (await session.execute(select(Run).where(Run.id == run_id))).scalar_one_or_none()
        if run is None:
            raise HTTPException(status_code=404, detail="run not found")
        rows = (
            await session.execute(
                select(Checkpoint).where(Checkpoint.run_id == run_id).order_by(Checkpoint.step_index.asc())
            )
        ).scalars().all()
    return {"run_id": str(run_id), "items": [checkpoint_summary(c) for c in rows]}


@router.get("/runs/{run_id}/checkpoints/{step_index}")
async def get_checkpoint(request: Request, run_id: uuid.UUID, step_index: int) -> dict[str, Any]:
    async with _session_factory(request)() as session:
        cp = (
            await session.execute(
                select(Checkpoint).where(
                    Checkpoint.run_id == run_id, Checkpoint.step_index == step_index
                )
            )
        ).scalar_one_or_none()
    if cp is None:
        raise HTTPException(status_code=404, detail="checkpoint not found")
    async with _session_factory(request)() as session:
        rows = (
            await session.execute(
                select(Checkpoint)
                .where(Checkpoint.run_id == run_id, Checkpoint.step_index <= step_index)
                .order_by(desc(Checkpoint.step_index))
                .limit(200)
            )
        ).scalars().all()
    states_by_step = {int(row.step_index): (row.state or {}) for row in rows}
    from ..engine.checkpoint import decode_checkpoint

    assembled = decode_checkpoint(states_by_step, int(cp.step_index)) or (cp.state or {})
    return {
        "run_id": str(run_id),
        "step_index": cp.step_index,
        "created_at": iso(cp.created_at),
        "state": assembled,
    }


@router.post("/runs/{run_id}/cancel")
async def cancel_run(request: Request, run_id: uuid.UUID) -> dict[str, Any]:
    _require_role(request, ROLE_REQUESTER, ROLE_APPROVER, ROLE_ADMIN)
    now = utcnow()
    redis: Redis = request.app.state.redis
    settings: Settings = request.app.state.settings
    async with _session_factory(request)() as session:
        async with session.begin():
            run = (await session.execute(select(Run).where(Run.id == run_id))).scalar_one_or_none()
            if run is None:
                raise HTTPException(status_code=404, detail="run not found")
            if run.status in ("succeeded", "failed", "cancelled"):
                return run_to_dict(run)
            if run.status in ("queued", "waiting_approval"):
                run.status = "cancelled"
                run.cancel_requested_at = now
                run.finished_at = now
                run.failure_reason = "cancelled"
                run.error = "run cancelled by user before start"
                run.duration_ms = 0
                run.result = {
                    **(run.result or {}),
                    "failure_reason": "cancelled",
                    "passed": False,
                    "diff": "",
                    "cost_usd": round(float((run.result or {}).get("cost_usd") or 0.0), 6),
                }
                cancelled_now = True
            else:
                run.cancel_requested_at = now
                cancelled_now = False
    try:
        await redis.set(f"agentrun:cancel:{run_id}", "1", ex=86400)
    except Exception as exc:  # noqa: BLE001
        logger.warning("failed to set cancel flag in redis: %s", exc)
    if cancelled_now:
        await request.app.state.publisher.emit(
            str(run_id),
            "run.cancelled",
            {
                "status": "cancelled",
                "failure_reason": "cancelled",
                "reason": "cancelled before start",
                "steps": 0,
                "tokens": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                "duration_ms": 0,
            },
            flush=True,
        )
    refreshed = await _load_run(request, run_id)
    data = run_to_dict(refreshed)
    data["cancel_requested"] = True
    return data


@router.post("/runs/{run_id}/resume")
async def resume_run(
    request: Request, run_id: uuid.UUID, payload: ResumeRequest | None = None
) -> dict[str, Any]:
    _require_role(request, ROLE_REQUESTER, ROLE_APPROVER, ROLE_ADMIN)
    redis: Redis = request.app.state.redis
    async with _session_factory(request)() as session:
        async with session.begin():
            run = (await session.execute(select(Run).where(Run.id == run_id))).scalar_one_or_none()
            if run is None:
                raise HTTPException(status_code=404, detail="run not found")
            if run.status not in ("failed", "cancelled"):
                raise HTTPException(
                    status_code=409, detail=f"only failed or cancelled runs can be resumed (status={run.status})"
                )
            checkpoint_count = (
                await session.execute(
                    select(func.count()).select_from(Checkpoint).where(Checkpoint.run_id == run_id)
                )
            ).scalar_one()
            if int(checkpoint_count or 0) == 0:
                raise HTTPException(status_code=409, detail="run has no checkpoint to resume from")
            # A run cancelled/expired while waiting_approval still carries the
            # pending_approval payload in its latest checkpoint. Without a
            # decision the engine would re-enter waiting_approval forever, so
            # record an explicit rejection for every undecided gated call
            # (fail closed): the model receives approval_rejected results and
            # continues with a different approach.
            latest_cp = (
                await session.execute(
                    select(Checkpoint)
                    .where(Checkpoint.run_id == run_id)
                    .order_by(desc(Checkpoint.step_index))
                    .limit(1)
                )
            ).scalar_one_or_none()
            pending = (latest_cp.state or {}).get("pending_approval") if latest_cp is not None else None
            if isinstance(pending, dict):
                gated_ids = [str(i) for i in (pending.get("gated_ids") or [])]
                if gated_ids:
                    decided_rows = (
                        await session.execute(
                            select(RunApproval.tool_call_id).where(
                                RunApproval.run_id == run_id,
                                RunApproval.tool_call_id.in_(gated_ids),
                            )
                        )
                    ).scalars().all()
                    decided = {str(x) for x in decided_rows}
                    from ..harness.gates import ApprovalGate

                    undecided = ApprovalGate.undecided_gated_ids(pending, decided)
                    if undecided:
                        now_resume = utcnow()
                        risks = pending.get("risks") if isinstance(pending.get("risks"), dict) else {}
                        calls_by_id = {
                            str(c.get("id")): c
                            for c in (pending.get("tool_calls") or [])
                            if isinstance(c, dict)
                        }
                        principal = resolve_principal(request.headers)
                        resumer = _actor(request)
                        actor_role = ",".join(principal.effective_roles)[:32]
                        for cid in undecided:
                            call = calls_by_id.get(cid) or {}
                            session.add(
                                RunApproval(
                                    run_id=run_id,
                                    tool_call_id=cid,
                                    tool_name=str(call.get("name") or ""),
                                    decision="rejected",
                                    comment="run was cancelled before approval; resumed without approval",
                                    actor=resumer,
                                    actor_role=actor_role,
                                    risk=str(risks.get(cid) or "medium"),
                                    created_at=now_resume,
                                )
                            )
            # Resume can relax the limit that stopped the run, or accept explicit overrides.
            base_cfg = dict(run.config or {})
            if payload is not None and payload.config:
                merged_cfg = deep_merge(base_cfg, payload.config)
            else:
                merged_cfg = deep_merge(base_cfg, {})
                limits = merged_cfg.setdefault("limits", {})
                if run.current_step >= int(limits.get("max_steps", 12)):
                    limits["max_steps"] = int(run.current_step) + 6
                if run.failure_reason == "budget_exceeded":
                    limits["max_tokens_per_run"] = int(int(limits.get("max_tokens_per_run", 120000)) * 2)
                if run.failure_reason == "timeout":
                    limits["max_run_seconds"] = int(int(limits.get("max_run_seconds", 900)) * 2)
            run.config = normalize_run_config(merged_cfg)
            run.status = "queued"
            run.cancel_requested_at = None
            run.finished_at = None
            run.error = None
            run.failure_reason = None
            run.heartbeat_at = None
            run.verification_passed = None
    try:
        await redis.delete(f"agentrun:cancel:{run_id}")
    except Exception:
        pass
    dispatched = await _dispatch_run(request, run_id, kind="resume")
    refreshed = await _load_run(request, run_id)
    data = run_to_dict(refreshed)
    data["dispatched"] = dispatched
    return data


@router.post("/runs/{run_id}/replay", status_code=201)
async def replay_run(request: Request, run_id: uuid.UUID, payload: ReplayRequest) -> dict[str, Any]:
    _require_role(request, ROLE_REQUESTER, ROLE_APPROVER, ROLE_ADMIN)
    settings: Settings = request.app.state.settings
    registry: ProviderRegistry = request.app.state.registry
    async with _session_factory(request)() as session:
        source = (await session.execute(select(Run).where(Run.id == run_id))).scalar_one_or_none()
        if source is None:
            raise HTTPException(status_code=404, detail="run not found")
        if source.status not in ("succeeded", "failed", "cancelled"):
            raise HTTPException(status_code=409, detail="only finished runs can be replayed")
        terminal_event = (
            await session.execute(
                select(TraceEvent.id)
                .where(
                    TraceEvent.run_id == run_id,
                    TraceEvent.event_type.in_(("run.finished", "run.failed", "run.cancelled")),
                )
                .limit(1)
            )
        ).first()
        if terminal_event is None:
            raise HTTPException(
                status_code=409,
                detail="source run trace has not been flushed yet; retry replay in a moment",
            )
        meta = await load_task_meta(_session_factory(request), source.task_id or "", settings)
        if meta is None:
            raise HTTPException(status_code=409, detail="source task no longer exists")
        provider_name, model = _resolve_provider(
            registry, payload.provider or source.provider, payload.model or source.model
        )
        overrides = deep_merge(source.config or {}, payload.config or {})
        config = normalize_run_config(overrides)
        new_run = _new_run(
            task_id=source.task_id,
            meta=meta,
            provider=provider_name,
            model=model,
            config=config,
            prompt=source.prompt,
            replay_of_run_id=source.id,
            replay_mode=payload.mode,
            created_by=_actor(request),
            project_id=getattr(source, "project_id", None) or _project_id(None, request),
        )
        session.add(new_run)
        await session.commit()
        await session.refresh(new_run)
    dispatched = await _dispatch_run(request, new_run.id, kind="replay")
    data = run_to_dict(new_run)
    data["dispatched"] = dispatched
    return data


@router.post("/runs/{run_id}/judge")
async def judge_run(request: Request, run_id: uuid.UUID, payload: JudgeRequest) -> dict[str, Any]:
    _require_role(request, ROLE_REQUESTER, ROLE_APPROVER, ROLE_ADMIN)
    registry: ProviderRegistry = request.app.state.registry
    try:
        judgement = await evaluate_run(
            _session_factory(request),
            run_id,
            registry,
            provider_name=payload.provider,
            model=payload.model,
            events=request.app.state.publisher,
        )
    except JudgeError as exc:
        message = str(exc)
        status = 409 if ("not finished" in message or "not found" in message) else 502
        raise HTTPException(status_code=status, detail=message) from exc
    return judgement


@router.get("/runs/{run_id}/judgements")
async def list_judgements(request: Request, run_id: uuid.UUID) -> dict[str, Any]:
    async with _session_factory(request)() as session:
        rows = (
            await session.execute(
                select(RunJudgement)
                .where(RunJudgement.run_id == run_id)
                .order_by(desc(RunJudgement.id))
            )
        ).scalars().all()
    return {"items": [judgement_to_dict(r) for r in rows]}


@router.get("/runs/{run_id}/stream")
async def stream_run(request: Request, run_id: uuid.UUID):
    settings: Settings = request.app.state.settings
    redis: Redis = request.app.state.redis
    session_factory = _session_factory(request)
    channel = event_channel(str(run_id))

    async def event_stream():
        pubsub = redis.pubsub()
        await pubsub.subscribe(channel)
        try:
            async with session_factory() as session:
                run = (await session.execute(select(Run).where(Run.id == run_id))).scalar_one_or_none()
                if run is None:
                    yield "event: error\ndata: {\"detail\":\"run not found\"}\n\n"
                    yield "event: end\ndata: {}\n\n"
                    return
                # Bound the snapshot size; the HTTP trace endpoint applies the
                # same cap so an event-heavy run does not stall first paint.
                events, tokens = await _run_trace(session, run_id, limit=_TRACE_SNAPSHOT_LIMIT)
                judgments = (
                    await session.execute(
                        select(RunJudgement)
                        .where(RunJudgement.run_id == run_id)
                        .order_by(desc(RunJudgement.id))
                        .limit(5)
                    )
                ).scalars().all()
                snapshot = {
                    "run": run_to_dict(run),
                    "events": events,
                    "tokens": tokens,
                    "judgements": [judgement_to_dict(j) for j in judgments],
                }
            yield f"event: snapshot\ndata: {json.dumps(snapshot, ensure_ascii=False, default=str)}\n\n"
            if run.status in ("succeeded", "failed", "cancelled"):
                yield "event: end\ndata: {}\n\n"
                return
            last_ping = time.monotonic()
            while True:
                if await request.is_disconnected():
                    break
                message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                if message and message.get("type") == "message":
                    data = message.get("data")
                    if isinstance(data, bytes):
                        data = data.decode("utf-8", errors="replace")
                    try:
                        event = json.loads(data)
                    except Exception:
                        continue
                    if str(event.get("run_id")) != str(run_id):
                        continue
                    yield f"event: run_event\ndata: {data}\n\n"
                    if event.get("type") in ("run.finished", "run.failed", "run.cancelled"):
                        yield "event: end\ndata: {}\n\n"
                        break
                if time.monotonic() - last_ping > 15:
                    yield ": ping\n\n"
                    last_ping = time.monotonic()
        except asyncio.CancelledError:
            raise
        finally:
            try:
                await pubsub.unsubscribe(channel)
                await pubsub.aclose()
            except Exception:
                pass

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


def _memory_to_dict(row: Memory) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "project_id": getattr(row, "project_id", "default"),
        "scope": row.scope,
        "kind": row.kind,
        "content": row.content,
        "keywords": row.keywords or [],
        "confidence": row.confidence,
        "source_run_id": str(row.source_run_id) if row.source_run_id else None,
        "source_task_id": row.source_task_id,
        "active": row.active,
        "hit_count": row.hit_count,
        "last_hit_at": iso(row.last_hit_at),
        "created_at": iso(row.created_at),
        "expires_at": iso(getattr(row, "expires_at", None)),
        "updated_at": iso(getattr(row, "updated_at", None)),
    }


def _memory_audit_to_dict(row: MemoryAudit) -> dict[str, Any]:
    return {
        "id": row.id,
        "memory_id": str(row.memory_id) if row.memory_id else None,
        "project_id": row.project_id,
        "scope": row.scope,
        "action": row.action,
        "actor": row.actor,
        "detail": row.detail or {},
        "created_at": iso(row.created_at),
    }


def _approval_to_dict(row: RunApproval) -> dict[str, Any]:
    return {
        "id": row.id,
        "run_id": str(row.run_id),
        "tool_call_id": row.tool_call_id,
        "tool_name": row.tool_name,
        "decision": row.decision,
        "comment": row.comment,
        "actor": row.actor,
        "actor_role": row.actor_role,
        "risk": row.risk,
        "created_at": iso(row.created_at),
    }


@router.post("/runs/{run_id}/approve")
async def approve_run(request: Request, run_id: uuid.UUID, payload: ApproveRequest) -> dict[str, Any]:
    """Human-in-the-loop gate: approve or reject pending tool calls, then resume."""
    _require_role(request, ROLE_APPROVER, ROLE_ADMIN)
    now = utcnow()
    # Audit identity: the authenticated actor header wins; the body ``actor``
    # field is only a fallback for legacy clients (it must not let a caller
    # impersonate another approver to bypass separation of duties).
    actor = _actor(request)
    if actor == "anonymous" and payload.actor:
        actor = str(payload.actor).strip()[:128] or "anonymous"
    principal = resolve_principal(request.headers)
    actor_role = ",".join(principal.effective_roles)[:32]
    all_decided = False
    async with _session_factory(request)() as session:
        async with session.begin():
            run = (await session.execute(select(Run).where(Run.id == run_id))).scalar_one_or_none()
            if run is None:
                raise HTTPException(status_code=404, detail="run not found")
            if run.status != "waiting_approval":
                raise HTTPException(
                    status_code=409, detail=f"run is not waiting for approval (status={run.status})"
                )
            cp = (
                await session.execute(
                    select(Checkpoint)
                    .where(Checkpoint.run_id == run_id)
                    .order_by(desc(Checkpoint.step_index))
                    .limit(1)
                )
            ).scalar_one_or_none()
            pending = (cp.state or {}).get("pending_approval") if cp is not None else None
            if not isinstance(pending, dict):
                raise HTTPException(status_code=409, detail="run has no pending approval payload")
            pending_calls = pending.get("tool_calls") or []
            gated_ids = [str(i) for i in (pending.get("gated_ids") or [])]
            if payload.tool_call_id:
                target_ids = [payload.tool_call_id] if payload.tool_call_id in gated_ids else []
                if not target_ids:
                    raise HTTPException(status_code=404, detail="tool_call_id is not pending approval")
            else:
                target_ids = list(gated_ids)
            if not target_ids:
                raise HTTPException(status_code=409, detail="nothing to approve")
            name_by_id = {str(c.get("id")): str(c.get("name") or "") for c in pending_calls if isinstance(c, dict)}
            risks = pending.get("risks") if isinstance(pending.get("risks"), dict) else {}
            # Approval must come from a different operator than the requester
            # when the server enables separation of duties.
            if request.app.state.settings.approval_require_separate_actor:
                # Fail closed: an anonymous approver could otherwise bypass the
                # separation-of-duties check whenever a requester was recorded.
                if run.created_by and run.created_by != "anonymous":
                    if actor == "anonymous" or actor == run.created_by:
                        raise HTTPException(
                            status_code=403,
                            detail="approval must be performed by a different actor than the run requester",
                        )
            await session.execute(
                delete(RunApproval).where(
                    RunApproval.run_id == run_id, RunApproval.tool_call_id.in_(target_ids)
                )
            )
            for cid in target_ids:
                session.add(
                    RunApproval(
                        run_id=run_id,
                        tool_call_id=cid,
                        tool_name=name_by_id.get(cid, ""),
                        decision=payload.decision,
                        comment=payload.comment,
                        actor=actor,
                        actor_role=actor_role,
                        risk=str(risks.get(cid) or "medium"),
                        created_at=now,
                    )
                )
            # (risk is optional for older clients; defaults to medium)
            await session.flush()
            existing = (
                await session.execute(
                    select(RunApproval.tool_call_id).where(
                        RunApproval.run_id == run_id, RunApproval.tool_call_id.in_(gated_ids)
                    )
                )
            ).scalars().all()
            all_decided = set(existing) >= set(gated_ids)
            if all_decided:
                run.status = "queued"
                run.heartbeat_at = None
                run.error = None
                run.failure_reason = None
                run.finished_at = None
    if all_decided:
        await _dispatch_run(request, run_id, kind="resume")
    refreshed = await _load_run(request, run_id)
    data = run_to_dict(refreshed)
    async with _session_factory(request)() as session:
        rows = (
            await session.execute(
                select(RunApproval).where(RunApproval.run_id == run_id).order_by(RunApproval.id.asc())
            )
        ).scalars().all()
    data["approvals"] = [_approval_to_dict(r) for r in rows]
    data["dispatched"] = all_decided
    return data


@router.get("/memories")
async def list_memories(
    request: Request,
    scope: str | None = None,
    kind: str | None = None,
    project_id: str | None = None,
    include_inactive: bool = False,
    include_expired: bool = False,
    limit: int = Query(default=200, ge=1, le=500),
) -> dict[str, Any]:
    store = MemoryStore(_session_factory(request), request.app.state.settings)
    effective_project = project_id or request.headers.get("x-agentrun-project")
    rows = await store.list(
        scope=scope,
        kind=kind,
        project_id=_project_id(effective_project) if effective_project else None,
        include_inactive=include_inactive,
        include_expired=include_expired,
        limit=limit,
    )
    return {"items": [_memory_to_dict(r) for r in rows], "total": len(rows)}


@router.get("/memories/audit")
async def list_memory_audit(
    request: Request,
    memory_id: uuid.UUID | None = None,
    action: str | None = None,
    project_id: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    """Memory lifecycle audit trail (created / merged / reactivated / deactivated / expired)."""
    store = MemoryStore(_session_factory(request), request.app.state.settings)
    effective_project = project_id or request.headers.get("x-agentrun-project")
    rows = await store.list_audit(
        memory_id=memory_id,
        action=action,
        project_id=_project_id(effective_project) if effective_project else None,
        limit=limit,
    )
    return {"items": [_memory_audit_to_dict(r) for r in rows], "total": len(rows)}


@router.delete("/memories/{memory_id}")
async def deactivate_memory(request: Request, memory_id: uuid.UUID) -> dict[str, Any]:
    _require_role(request, ROLE_APPROVER, ROLE_ADMIN)
    store = MemoryStore(_session_factory(request), request.app.state.settings)
    actor = _actor(request)
    ok = await store.deactivate(memory_id, actor=actor)
    if not ok:
        raise HTTPException(status_code=404, detail="memory not found")
    logger.info("memory %s deactivated by %s", memory_id, actor)
    return {"ok": True, "id": str(memory_id), "active": False, "actor": actor}


# --------------------------------------------------------------------------
# Experiments


def _item_from_row(row: Any) -> dict[str, Any]:
    item, run, judge_score = row
    passed = bool(run.verification_passed is True)
    return {
        "task_id": item.task_id,
        "run_id": str(run.id),
        "task_title": run.task_title,
        "status": run.status,
        "passed": passed,
        "failure_reason": run.failure_reason,
        "total_tokens": run.total_tokens,
        "total_prompt_tokens": run.total_prompt_tokens,
        "total_completion_tokens": run.total_completion_tokens,
        "duration_ms": run.duration_ms,
        "current_step": run.current_step,
        "verification_passed": run.verification_passed,
        "judge_score": judge_score,
        "error": run.error,
    }


async def _experiment_items(session: AsyncSession, experiment_id: uuid.UUID) -> list[dict[str, Any]]:
    latest_judge = (
        select(RunJudgement.run_id.label("run_id"), func.max(RunJudgement.id).label("judge_id"))
        .group_by(RunJudgement.run_id)
        .subquery()
    )
    stmt = (
        select(ExperimentItem, Run, RunJudgement.score)
        .join(Run, ExperimentItem.run_id == Run.id)
        .outerjoin(latest_judge, latest_judge.c.run_id == Run.id)
        .outerjoin(RunJudgement, RunJudgement.id == latest_judge.c.judge_id)
        .where(ExperimentItem.experiment_id == experiment_id)
        .order_by(ExperimentItem.task_id.asc())
    )
    rows = (await session.execute(stmt)).all()
    return [_item_from_row(row) for row in rows]


@router.post("/experiments", status_code=201)
async def create_experiment(request: Request, payload: ExperimentCreateRequest) -> dict[str, Any]:
    _require_role(request, ROLE_REQUESTER, ROLE_APPROVER, ROLE_ADMIN)
    settings: Settings = request.app.state.settings
    registry: ProviderRegistry = request.app.state.registry
    provider_name, model = _resolve_provider(registry, payload.provider, payload.model)
    if payload.task_ids is not None:
        # An explicit list (including an empty one) is honored as given: an
        # empty list must not silently fall back to running every task.
        if not payload.task_ids:
            raise HTTPException(status_code=400, detail="task_ids must not be empty")
        task_ids: list[str] = []
        for tid in payload.task_ids:
            if tid not in task_ids:
                task_ids.append(tid)
    else:
        task_ids = [m["id"] for m in list_task_metas(settings)]
        if payload.limit > 0:
            task_ids = task_ids[: payload.limit]
    metas: dict[str, dict[str, Any]] = {}
    for tid in task_ids:
        meta = await load_task_meta(_session_factory(request), tid, settings)
        if meta is None:
            raise HTTPException(status_code=404, detail=f"task '{tid}' not found")
        metas[tid] = meta
    if not metas:
        raise HTTPException(status_code=400, detail="no benchmark tasks selected")

    base_override = dict(payload.config or {})
    if payload.judge_enabled is not None:
        evaluation = dict(base_override.get("evaluation") or {})
        judge = dict(evaluation.get("judge") or {})
        judge["enabled"] = bool(payload.judge_enabled)
        evaluation["judge"] = judge
        base_override["evaluation"] = evaluation
    experiment_config = normalize_run_config(base_override)
    project_id = _project_id(payload.project_id, request)

    now = utcnow()
    async with _session_factory(request)() as session:
        async with session.begin():
            try:
                await check_quota(session, settings, project_id, pending_runs=len(metas))
            except QuotaExceeded as exc:
                raise HTTPException(status_code=429, detail=str(exc)) from exc
            experiment = Experiment(
                project_id=project_id,
                name=payload.name.strip(),
                description=payload.description,
                provider=provider_name,
                model=model,
                config=experiment_config,
                created_at=now,
            )
            session.add(experiment)
            await session.flush()
            run_ids: list[uuid.UUID] = []
            for tid, meta in metas.items():
                run = _new_run(
                    task_id=tid,
                    meta=meta,
                    provider=provider_name,
                    model=model,
                    config=normalize_run_config(base_override),
                    created_by=_actor(request),
                    project_id=project_id,
                )
                session.add(run)
                await session.flush()
                session.add(ExperimentItem(experiment_id=experiment.id, task_id=tid, run_id=run.id))
                run_ids.append(run.id)
    for rid in run_ids:
        await _dispatch_run(request, rid, kind="start")
    async with _session_factory(request)() as session:
        items = await _experiment_items(session, experiment.id)
        exp = (await session.execute(select(Experiment).where(Experiment.id == experiment.id))).scalar_one()
    report = experiment_report(exp, items)
    report["dispatched"] = len(run_ids)
    return report


@router.get("/experiments")
async def list_experiments(request: Request, project_id: str | None = None) -> dict[str, Any]:
    effective_project = project_id or request.headers.get("x-agentrun-project")
    stmt = select(Experiment)
    if effective_project:
        stmt = stmt.where(Experiment.project_id == _project_id(effective_project))
    stmt = stmt.order_by(desc(Experiment.created_at)).limit(100)
    async with _session_factory(request)() as session:
        exps = (await session.execute(stmt)).scalars().all()
        items_out = []
        for exp in exps:
            items = await _experiment_items(session, exp.id)
            report = experiment_report(exp, items)
            report.pop("items", None)
            items_out.append(report)
    return {"items": items_out, "total": len(items_out)}


@router.get("/experiments/compare")
async def compare_experiments(request: Request, a: uuid.UUID, b: uuid.UUID) -> dict[str, Any]:
    async with _session_factory(request)() as session:
        exp_a = (await session.execute(select(Experiment).where(Experiment.id == a))).scalar_one_or_none()
        exp_b = (await session.execute(select(Experiment).where(Experiment.id == b))).scalar_one_or_none()
        if exp_a is None or exp_b is None:
            raise HTTPException(status_code=404, detail="experiment not found")
        items_a = await _experiment_items(session, a)
        items_b = await _experiment_items(session, b)
    report_a = experiment_report(exp_a, items_a)
    report_b = experiment_report(exp_b, items_b)
    map_a = {i["task_id"]: i for i in items_a}
    map_b = {i["task_id"]: i for i in items_b}
    merged = []
    for task_id in sorted(set(map_a) | set(map_b)):
        ia = map_a.get(task_id)
        ib = map_b.get(task_id)
        merged.append(
            {
                "task_id": task_id,
                "task_title": (ia or ib or {}).get("task_title"),
                "a": ia,
                "b": ib,
            }
        )
    return {
        "a": report_a,
        "b": report_b,
        "delta": compare_summaries(report_a["summary"], report_b["summary"]),
        "items": merged,
    }


@router.get("/experiments/{experiment_id}")
async def get_experiment(request: Request, experiment_id: uuid.UUID) -> dict[str, Any]:
    async with _session_factory(request)() as session:
        exp = (
            await session.execute(select(Experiment).where(Experiment.id == experiment_id))
        ).scalar_one_or_none()
        if exp is None:
            raise HTTPException(status_code=404, detail="experiment not found")
        items = await _experiment_items(session, exp.id)
    return experiment_report(exp, items)


# --------------------------------------------------------------------------
# Approvals inbox + project quotas


@router.get("/approvals/pending")
async def list_pending_approvals(
    request: Request, project_id: str | None = None, limit: int = Query(default=100, ge=1, le=500)
) -> dict[str, Any]:
    """Cross-run inbox of runs currently waiting for an operator decision.

    The run detail page shows the approval banner for one run; this endpoint
    backs the global approval center so an approver can triage every paused
    run without opening each one.
    """
    effective_project = project_id or request.headers.get("x-agentrun-project")
    stmt = select(Run).where(Run.status == "waiting_approval")
    if effective_project:
        stmt = stmt.where(Run.project_id == _project_id(effective_project))
    stmt = stmt.order_by(desc(Run.created_at)).limit(limit)
    items: list[dict[str, Any]] = []
    async with _session_factory(request)() as session:
        runs = (await session.execute(stmt)).scalars().all()
        for run in runs:
            cp = (
                await session.execute(
                    select(Checkpoint)
                    .where(Checkpoint.run_id == run.id)
                    .order_by(desc(Checkpoint.step_index))
                    .limit(1)
                )
            ).scalar_one_or_none()
            pending = (cp.state or {}).get("pending_approval") if cp is not None else None
            pending = pending if isinstance(pending, dict) else {}
            gated_ids = [str(i) for i in (pending.get("gated_ids") or [])]
            calls_by_id = {
                str(c.get("id")): c
                for c in (pending.get("tool_calls") or [])
                if isinstance(c, dict)
            }
            risks = pending.get("risks") if isinstance(pending.get("risks"), dict) else {}
            previews = pending.get("previews") if isinstance(pending.get("previews"), dict) else {}
            gated: list[dict[str, Any]] = []
            for cid in gated_ids:
                call = calls_by_id.get(cid) or {}
                gated.append(
                    {
                        "id": cid,
                        "name": call.get("name") or "",
                        "arguments": call.get("arguments") or {},
                        "risk": str(risks.get(cid) or "medium"),
                        "preview": str(previews.get(cid) or ""),
                    }
                )
            decided_rows = (
                await session.execute(
                    select(RunApproval.tool_call_id).where(RunApproval.run_id == run.id)
                )
            ).scalars().all()
            decided = set(str(x) for x in decided_rows)
            waiting_since = (pending.get("created_at") if pending else None) or iso(run.heartbeat_at)
            items.append(
                {
                    "run_id": str(run.id),
                    "task_id": run.task_id,
                    "task_title": run.task_title,
                    "project_id": getattr(run, "project_id", "default"),
                    "created_by": getattr(run, "created_by", "anonymous"),
                    "harness_profile": ((run.config or {}).get("harness") or {}).get("profile") or "",
                    "step": pending.get("step") if pending else run.current_step,
                    "waiting_since": waiting_since,
                    "gated_tool_calls": gated,
                    "decided_ids": sorted(decided & set(gated_ids)),
                    "fully_decided": bool(gated_ids) and set(gated_ids) <= decided,
                }
            )
    return {"items": items, "total": len(items)}


@router.get("/projects/{project_id}/quota")
async def get_project_quota(request: Request, project_id: str) -> dict[str, Any]:
    """Effective quota (override row or server defaults) + current usage."""
    pid = _project_id(project_id)
    settings: Settings = request.app.state.settings
    async with _session_factory(request)() as session:
        limits = await resolve_limits(session, settings, pid)
        usage = await usage_snapshot(session, pid)
        row = (
            await session.execute(select(ProjectQuota).where(ProjectQuota.project_id == pid))
        ).scalar_one_or_none()
    return {
        "project_id": pid,
        "limits": limits.to_dict(),
        "usage": usage,
        "override": (
            {
                "max_concurrent_runs": row.max_concurrent_runs,
                "max_runs_per_hour": row.max_runs_per_hour,
                "monthly_cost_usd": row.monthly_cost_usd,
                "updated_by": row.updated_by,
                "updated_at": iso(row.updated_at),
            }
            if row is not None
            else None
        ),
    }


@router.put("/projects/{project_id}/quota")
async def set_project_quota(
    request: Request, project_id: str, payload: ProjectQuotaRequest
) -> dict[str, Any]:
    """Create/replace a per-project quota override (admin only)."""
    _require_role(request, ROLE_ADMIN)
    pid = _project_id(project_id)
    settings: Settings = request.app.state.settings
    actor = _actor(request)
    async with _session_factory(request)() as session:
        async with session.begin():
            row = (
                await session.execute(select(ProjectQuota).where(ProjectQuota.project_id == pid))
            ).scalar_one_or_none()
            if row is None:
                row = ProjectQuota(project_id=pid)
                session.add(row)
            row.max_concurrent_runs = payload.max_concurrent_runs
            row.max_runs_per_hour = payload.max_runs_per_hour
            row.monthly_cost_usd = payload.monthly_cost_usd
            row.updated_by = actor
            row.updated_at = utcnow()
        limits = await resolve_limits(session, settings, pid)
        usage = await usage_snapshot(session, pid)
    return {"project_id": pid, "limits": limits.to_dict(), "usage": usage, "updated_by": actor}


app.include_router(public_router)
app.include_router(router)
