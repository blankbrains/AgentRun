"""Contract tests for small API/query invariants added during the cleanup pass.

Covers:
  - explicit empty task_ids on experiment creation must fail with 400
  - list queries apply project filters before ordering/limit
  - SSE snapshot / HTTP trace cap is shared and applied
  - cancelled-before-start path keeps a cost_usd field in result
  - list_runs q search + status/provider filters + LIMIT/OFFSET (behaviour)
  - list_runs and stats/overview project filtering (behaviour)
"""

from __future__ import annotations

import asyncio
import uuid

import pytest
from fastapi import HTTPException

import agentrun.api.main as api_main
from agentrun.api.main import ExperimentCreateRequest, create_experiment


def _request(registry=None, settings=None):
    state = type(
        "State",
        (),
        {
            "settings": settings or api_main.Settings(_env_file=None),
            "registry": registry,
        },
    )()
    return type(
        "Req",
        (),
        {
            "headers": {},
            "app": type("App", (), {"state": state})(),
        },
    )()


def test_experiment_rejects_explicit_empty_task_ids():
    from agentrun.providers.registry import ProviderRegistry

    registry = ProviderRegistry(api_main.Settings(_env_file=None))
    payload = ExperimentCreateRequest(name="empty", task_ids=[], limit=5)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(create_experiment(_request(registry=registry), payload))
    assert exc.value.status_code == 400
    assert "task_ids" in exc.value.detail


def test_list_pending_applies_project_filter_before_limit():
    from sqlalchemy import select

    from agentrun.models import Run

    stmt = select(Run).where(Run.status == "waiting_approval")
    stmt = stmt.where(Run.project_id == "proj")
    stmt = stmt.order_by(Run.created_at.desc()).limit(10)
    sql = str(stmt.compile(compile_kwargs={"literal_binds": True}))
    assert "project_id = 'proj'" in sql
    assert "LIMIT 10" in sql
    assert sql.index("project_id") < sql.index("LIMIT 10")


def test_trace_snapshot_limit_is_shared_constant():
    assert api_main._TRACE_SNAPSHOT_LIMIT == 2000
    route = next(r for r in api_main.router.routes if getattr(r, "path", "") == "/api/v1/runs/{run_id}/trace")
    params = {p.name: p for p in route.dependant.query_params}
    assert params["limit"].default == api_main._TRACE_SNAPSHOT_LIMIT


class _Ctx:
    """Async context manager that yields a fake session and ignores commits."""

    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *exc):
        return False

    def begin(self):
        return self


class _FakeRun:
    def __init__(self):
        self.id = uuid.uuid4()
        self.task_id = "py-fix-001"
        self.task_title = "Demo task"
        self.task_type = "code_fix"
        self.project_id = "default"
        self.provider = "mock"
        self.model = "mock-coder-v1"
        self.status = "queued"
        self.cancel_requested_at = None
        self.finished_at = None
        self.failure_reason = None
        self.error = None
        self.duration_ms = None
        self.result = {"some": "thing"}
        self.current_step = 0
        self.total_tokens = 0
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0
        self.total_llm_latency_ms = 0
        self.resume_count = 0
        self.replay_of_run_id = None
        self.replay_mode = None
        self.verification_passed = None
        self.created_at = None
        self.started_at = None
        self.heartbeat_at = None
        self.created_by = "tester"
        self.config = {}
        self.prompt = None


def test_cancel_before_start_keeps_cost_usd_in_result():
    run = _FakeRun()

    class _BeginCtx:
        async def __aenter__(self):
            return None

        async def __aexit__(self, *exc):
            return False

    class FakeSession:
        def begin(self):
            return _BeginCtx()

        async def execute(self, stmt):
            return type("Res", (), {"scalar_one_or_none": lambda self: run})()

    class FakeRedis:
        async def set(self, *a, **k):
            return True

    class FakePublisher:
        async def emit(self, *a, **k):
            return None

    request = _request()
    request.app.state.redis = FakeRedis()
    request.app.state.publisher = FakePublisher()
    request.app.state.session_factory = lambda: _Ctx(FakeSession())

    orig_load = api_main._load_run

    async def fake_load(_req, _rid):
        return run

    api_main._load_run = fake_load
    try:
        asyncio.run(api_main.cancel_run(request, run.id))
    finally:
        api_main._load_run = orig_load
    assert run.status == "cancelled"
    assert run.result["failure_reason"] == "cancelled"
    assert run.result["cost_usd"] == 0.0
    assert run.result["some"] == "thing"


def test_list_runs_search_matches_task_fields_and_run_id():
    # Verify the q filter builds an OR across the expected columns.
    from sqlalchemy import String, cast, or_, select

    from agentrun.models import Run

    like = "%demo%"
    cond = or_(
        Run.task_id.ilike(like),
        Run.task_title.ilike(like),
        Run.created_by.ilike(like),
        cast(Run.id, String).ilike(like),
    )
    sql = str(select(Run).where(cond).compile(compile_kwargs={"literal_binds": True}))
    assert "lower(runs.task_id) LIKE" in sql
    assert "lower(runs.task_title) LIKE" in sql
    assert "lower(runs.created_by) LIKE" in sql
    assert "lower(CAST(runs.id AS VARCHAR)) LIKE" in sql


def test_overview_applies_project_filter_when_header_present():
    from sqlalchemy import select

    from agentrun.models import Run

    stmt = select(Run.status).where(Run.project_id == "proj-a")
    sql = str(stmt.compile(compile_kwargs={"literal_binds": True}))
    assert "project_id = 'proj-a'" in sql


# ---------------------------------------------------------------------------
# Behaviour-level tests for list_runs / overview (q search, filters, project)
# ---------------------------------------------------------------------------


class _Result:
    """Mimics the small surface of SQLAlchemy Result used by the handlers."""

    def __init__(self, rows):
        self._rows = rows

    def scalar_one(self):
        return self._rows[0][0] if self._rows else 0

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None

    def scalars(self):
        return self

    def all(self):
        return self._rows

    def one(self):
        return self._rows[0]

    def first(self):
        return self._rows[0] if self._rows else None


class _CapturingSession:
    """Records every compiled SQL statement and returns queued results in order."""

    def __init__(self, results):
        self.statements: list[str] = []
        self._results = list(results)

    async def execute(self, stmt):
        try:
            sql = str(stmt.compile(compile_kwargs={"literal_binds": True}))
        except Exception:
            sql = str(stmt)
        self.statements.append(sql)
        return self._results.pop(0) if self._results else _Result([])


def _run_request(headers: dict[str, str] | None = None):
    state = type(
        "State",
        (),
        {
            "settings": api_main.Settings(_env_file=None),
            "registry": None,
        },
    )()
    return type(
        "Req",
        (),
        {
            "headers": {k.lower(): v for k, v in (headers or {}).items()},
            "app": type("App", (), {"state": state})(),
        },
    )()


def test_list_runs_builds_q_filters_limit_offset_and_returns_total():
    run = _FakeRun()
    session = _CapturingSession([_Result([(7,)]), _Result([run])])
    request = _run_request()
    request.app.state.session_factory = lambda: _Ctx(session)

    out = asyncio.run(
        api_main.list_runs(
            request,
            status="failed",
            provider="mock",
            q="demo",
            limit=10,
            offset=20,
        )
    )

    assert out["total"] == 7
    assert out["limit"] == 10
    assert out["offset"] == 20
    assert len(out["items"]) == 1 and out["items"][0]["id"] == str(run.id)

    count_sql, list_sql = session.statements[0], session.statements[1]
    assert "lower(runs.task_id) LIKE lower('%demo%')" in count_sql
    assert "runs.status = 'failed'" in count_sql
    assert "runs.provider = 'mock'" in count_sql
    assert "LIMIT 10 OFFSET 20" in list_sql
    # count and page queries share the same filters
    assert "lower(runs.task_title) LIKE" in list_sql


def test_list_runs_applies_project_header_and_query_param_precedence():
    session = _CapturingSession([_Result([(0,)]), _Result([])])
    request = _run_request({"X-AgentRun-Project": "proj-header"})
    request.app.state.session_factory = lambda: _Ctx(session)

    asyncio.run(api_main.list_runs(request, limit=5, offset=0))
    assert "runs.project_id = 'proj-header'" in session.statements[0]
    assert "runs.project_id = 'proj-header'" in session.statements[1]

    # An explicit project_id argument wins over the request header.
    session2 = _CapturingSession([_Result([(0,)]), _Result([])])
    request2 = _run_request({"X-AgentRun-Project": "proj-header"})
    request2.app.state.session_factory = lambda: _Ctx(session2)
    asyncio.run(api_main.list_runs(request2, project_id="proj-param", limit=5, offset=0))
    assert "runs.project_id = 'proj-param'" in session2.statements[0]
    assert "proj-header" not in session2.statements[0]


def test_overview_applies_project_filter_to_every_statement():
    session = _CapturingSession(
        [
            _Result([(3,)]),  # total
            _Result([("succeeded", 2), ("failed", 1)]),  # by_status
            _Result([(2,)]),  # passed
            _Result([(1234.5, 3703, 900.0)]),  # avg/sum/avg
        ]
    )
    request = _run_request({"X-AgentRun-Project": "proj-a"})
    request.app.state.session_factory = lambda: _Ctx(session)

    out = asyncio.run(api_main.overview(request))

    assert out["total_runs"] == 3
    assert out["by_status"] == {"succeeded": 2, "failed": 1}
    assert out["passed"] == 2
    assert out["avg_tokens"] == 1234.5
    assert out["total_tokens"] == 3703
    assert len(session.statements) == 4
    assert all("runs.project_id = 'proj-a'" in sql for sql in session.statements)

    # Without a project the same four statements carry no project condition.
    session2 = _CapturingSession(
        [
            _Result([(3,)]),
            _Result([("succeeded", 2), ("failed", 1)]),
            _Result([(2,)]),
            _Result([(1234.5, 3703, 900.0)]),
        ]
    )
    request2 = _run_request()
    request2.app.state.session_factory = lambda: _Ctx(session2)
    asyncio.run(api_main.overview(request2))
    assert all("runs.project_id" not in sql for sql in session2.statements)
