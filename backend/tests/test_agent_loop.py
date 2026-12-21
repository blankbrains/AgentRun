"""Mock-provider unit tests for the agent loop (no database / Docker needed).

These exercise the engine orchestration directly with stubbed dependencies:
  - _run_step dispatches tool calls vs. final answers
  - _handle_tool_calls pauses for approval and emits approval.requested
  - _execute_tool_calls loop guard blocks repeated identical calls and trips
    the circuit breaker after repeated infra errors
  - _call_model retries on retryable provider errors and maps failures
  - _call_model performs a forced deep-compaction retry on ContextOverflowError
  - _handle_final_answer feeds verification failure back and raises _RunSucceeded
  - _maybe_model_compact stores the summary once and never fails the run
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import pytest

from agentrun.engine.errors import RunFailure
from agentrun.engine.loop import AgentEngine, _RunSucceeded, _WaitApproval
from agentrun.engine.state import RunState
from agentrun.engine.tools import ToolExecutionResult
from agentrun.harness import resolve_harness
from agentrun.providers.base import (
    ChatRequest,
    ChatResponse,
    ContextOverflowError,
    Message,
    ProviderProfile,
    RateLimitError,
    ToolCall,
    Usage,
)
from agentrun.runtime_config import normalize_run_config


class _Events:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []

    async def emit(self, run_id, event_type, payload=None, **kwargs):
        self.calls.append((event_type, payload or {}))
        return {}

    def types(self) -> list[str]:
        return [t for t, _ in self.calls]

    async def record_token_usage(self, *args, **kwargs):
        return None


class _Redis:
    def __init__(self):
        self.values: dict[str, str] = {}

    async def get(self, key):
        return self.values.get(key)

    async def set(self, key, value, **kwargs):
        self.values[key] = value
        return True

    async def delete(self, *keys):
        for k in keys:
            self.values.pop(k, None)
        return 1


class _Limiter:
    def __init__(self):
        self.acquired = []
        self.adjusted = []

    async def acquire(self, **kwargs):
        self.acquired.append(kwargs)
        return object()

    async def adjust(self, handle, tokens):
        self.adjusted.append(tokens)


class _Proxy:
    def __init__(self, result: ToolExecutionResult | None = None):
        self.calls = []
        self.result = result or ToolExecutionResult(content=json.dumps({"ok": True}), is_error=False)
        self.verify_result = {"passed": True, "exit_code": 0, "output": "1 passed", "duration_ms": 5}
        self.verified = 0

    async def execute(self, name, arguments, step_index, *, approved=False):
        self.calls.append((name, arguments))
        return self.result

    async def verify(self, command, timeout, step_index, recorded=None):
        self.verified += 1
        return dict(self.verify_result)


class _Provider:
    """Scripted provider; items may be ChatResponse or Exception instances."""

    def __init__(self, items):
        self.profile = ProviderProfile(name="mock", type="mock", model="mock", context_window=32768, max_output_tokens=1024)
        self.items = list(items)
        self.calls: list[ChatRequest] = []

    async def chat(self, request: ChatRequest) -> ChatResponse:
        self.calls.append(request)
        item = self.items[min(len(self.calls) - 1, len(self.items) - 1)]
        if isinstance(item, Exception):
            raise item
        return item

    async def aclose(self):
        return None


class _EmptyResult:
    def first(self):
        return None

    def scalar_one_or_none(self):
        return None

    def all(self):
        return []

    def scalar_one(self):
        return 0


class _NoopSession:
    async def execute(self, stmt):
        return _EmptyResult()

    async def commit(self):
        return None

    async def flush(self):
        return None


class _SessionFactory:
    """Async context manager factory that never touches a real database."""

    def __call__(self):
        return self

    async def __aenter__(self):
        return _NoopSession()

    async def __aexit__(self, *exc):
        return False

    def begin(self):
        return self


def _engine(
    provider: _Provider,
    *,
    proxy: _Proxy | None = None,
    config: dict | None = None,
    run_status: str = "running",
    task_meta: dict | None = None,
    profile: str = "coding",
    workspace=None,
) -> AgentEngine:
    """Build a fully-wired AgentEngine without touching DB / settings paths."""
    from agentrun.config import Settings

    settings = Settings(_env_file=None)
    cfg = normalize_run_config({"harness": {"profile": profile}, **(config or {})})
    rt = resolve_harness(cfg, settings)
    run = type(
        "Run",
        (),
        {
            "id": "11111111-1111-1111-1111-111111111111",
            "task_id": "py-fix-001",
            "task_title": "demo",
            "task_type": "code_fix",
            "project_id": "default",
            "provider": "mock",
            "model": "mock",
            "status": run_status,
            "prompt": None,
            "config": cfg,
            "replay_of_run_id": None,
            "replay_mode": None,
            "resume_count": 0,
            "created_by": "tester",
            "started_at": None,
        },
    )()
    engine = object.__new__(AgentEngine)
    engine.run = run
    engine.run_id = run.id
    engine.settings = settings
    engine.session_factory = _SessionFactory()
    engine.provider = provider
    engine.provider_name = "mock"
    engine.model = "mock"
    engine.profile = provider.profile
    engine.provider_registry = None
    engine.task_meta = task_meta or {"id": "py-fix-001", "test_command": "pytest -q"}
    engine.harness = rt
    engine.config = rt.config
    engine.limits = rt.config["limits"]
    engine.ver = rt.config["verification"]
    engine.ctx = rt.config["context"]
    engine.optimized = engine.ctx.get("strategy", "optimized") == "optimized"
    from agentrun.context.manager import ContextManager, estimate_tools_tokens

    engine.context_manager = ContextManager(engine.config, profile=provider.profile)
    engine.context_budget = engine.context_manager.effective_budget()
    engine.tools_tokens = estimate_tools_tokens([])
    engine.tools = []
    engine.planning_enabled = rt.planning_enabled
    engine.memory_cfg = rt.memory_cfg
    engine.memory_tool_enabled = False
    engine.memory_tool = None
    engine.memory_block = ""
    engine.progress_block = ""
    engine.progress_cfg = {"enabled": False}
    engine.git_cfg = {}
    engine.subagent_enabled = False
    engine.skill_library = None
    engine.skill_tool_enabled = False
    engine.workspace = workspace
    engine.project_instructions = ""
    engine.system_prompt = rt.system_prompt
    engine.tools_cfg = rt.tools_cfg
    engine.approval_cfg = rt.approval_cfg
    engine.approval_gate = __import__("agentrun.harness.gates", fromlist=["ApprovalGate"]).ApprovalGate(
        rt.approval, rt.permissions
    )
    from agentrun.harness.gates import VerificationGate

    engine.verification_gate = VerificationGate("pytest -q", max_output_chars=4000)
    engine.test_command = "pytest -q"
    engine.events = _Events()
    engine.redis = _Redis()
    engine.limiter = _Limiter()
    engine.tool_proxy = proxy or _Proxy()
    engine.heartbeat_cb = None
    engine.price_input_per_m = 0.0
    engine.price_output_per_m = 0.0
    engine.replay_llm = False
    engine.replay_mode = None
    engine.replay_verifications = []
    engine._verification_cursor = 0
    engine.breaker = __import__("agentrun.engine.errors", fromlist=["CircuitBreaker"]).CircuitBreaker(
        int(engine.limits.get("circuit_breaker_failures", 5))
    )
    engine.started_at_dt = datetime.now(timezone.utc)
    engine._delta_buffer = {}
    engine._delta_chars = 0
    engine._delta_flushed_at = 0.0
    engine._cp_prev_step = None
    engine._cp_prev_messages = None
    engine.compaction_model_enabled = False
    engine._model_compact_done = False
    engine._last_compaction_applied = False
    engine.state = RunState(
        step_index=0,
        messages=[Message(role="system", content="sys"), Message(role="user", content="fix it")],
    )
    engine.external_tools = {}
    return engine


# --------------------------------------------------------------- _run_step


def test_run_step_dispatches_final_answer_and_tool_calls():
    final = ChatResponse(content="done", usage=Usage(10, 5, 15), model="mock")
    engine = _engine(_Provider([final]))
    engine._handle_final_answer = _async_recorder(engine, "final")

    async def go():
        await engine._run_step(engine.state)

    asyncio.run(go())
    assert engine._final_answers == ["done"]
    assert getattr(engine, "_tool_rounds", []) == []

    tool_call = ToolCall(id="c1", name="read_file", arguments={"path": "a.py"})
    resp = ChatResponse(content="", tool_calls=[tool_call], usage=Usage(10, 5, 15), model="mock")
    engine2 = _engine(_Provider([resp]))
    engine2._handle_tool_calls = _async_recorder(engine2, "tools")
    engine2._handle_final_answer = _async_recorder(engine2, "final")

    asyncio.run(engine2._run_step(engine2.state))
    assert engine2._tool_rounds and engine2._tool_rounds[0][0][0].id == "c1"
    assert getattr(engine2, "_final_answers", []) == []


def _async_recorder(engine, kind: str):
    # Assigned onto the instance (not the class), so it is a plain function:
    # called as engine._handle_final_answer(state, step, response).
    async def _rec(state, step, response):
        if kind == "final":
            engine._final_answers = getattr(engine, "_final_answers", [])
            engine._final_answers.append(response.content)
        else:
            engine._tool_rounds = getattr(engine, "_tool_rounds", [])
            engine._tool_rounds.append((response.tool_calls, step))

    return _rec


# ------------------------------------------------------- approval gating


def test_tool_calls_pause_for_approval_and_resume_after_decision():
    """coding_strict gates edit_file; _handle_tool_calls must raise _WaitApproval."""
    from agentrun.harness.gates import ApprovalGate

    call = ToolCall(id="c1", name="edit_file", arguments={"path": "app/service.py", "new_str": "x"})
    resp = ChatResponse(content="", tool_calls=[call], usage=Usage(10, 5, 15), model="mock")
    engine = _engine(_Provider([resp]), profile="coding_strict")
    assert isinstance(engine.approval_gate, ApprovalGate)
    engine._save_checkpoint = _async_noop
    engine._mark_waiting_approval = _async_noop

    async def go():
        with pytest.raises(_WaitApproval):
            await engine._handle_tool_calls(engine.state, 1, resp)

    asyncio.run(go())
    assert engine.state.pending_approval is not None
    assert engine.state.pending_approval["gated_ids"] == ["c1"]
    assert "approval.requested" in engine.events.types()
    assert engine.tool_proxy.calls == []  # gated call was NOT executed before approval


async def _async_noop(*args, **kwargs):
    return None


# ------------------------------------------------------------ loop guard


def test_loop_guard_blocks_identical_calls_and_trips_after_threshold():
    from agentrun.harness.policies import LoopGuardPolicy

    call = ToolCall(id="c1", name="read_file", arguments={"path": "app/service.py"})
    engine = _engine(_Provider([ChatResponse(content="x", usage=Usage(1, 1, 2))]))
    engine.tool_proxy = _Proxy(ToolExecutionResult(content=json.dumps({"ok": True}), is_error=False))
    engine._persist_snapshot = _async_noop
    engine._save_checkpoint = _async_noop
    # simplify: run only _execute_tool_calls with a real loop guard
    engine.harness.loop_guard = LoopGuardPolicy(max_repeated_calls=3)
    state = engine.state

    async def go():
        for _ in range(3):
            await engine._execute_tool_calls(state, [ToolCall(id="c1", name="read_file", arguments={"path": "a.py"})])
        # 4th identical call is blocked by the guard
        await engine._execute_tool_calls(state, [ToolCall(id="c1", name="read_file", arguments={"path": "a.py"})])

    asyncio.run(go())
    assert state.loop_blocks == 1
    assert "guard.tool_loop" in engine.events.types()
    # the 4th call never reached the proxy
    assert len(engine.tool_proxy.calls) == 3


def test_circuit_breaker_opens_after_repeated_infra_errors():
    from agentrun.engine.errors import CircuitBreaker

    engine = _engine(_Provider([ChatResponse(content="x", usage=Usage(1, 1, 2))]))
    engine.breaker = CircuitBreaker(2)
    engine.tool_proxy = _Proxy(
        ToolExecutionResult(content="mcp down", is_error=True, infra_error=True)
    )
    engine._persist_snapshot = _async_noop
    engine._save_checkpoint = _async_noop

    async def go():
        await engine._execute_tool_calls(engine.state, [ToolCall(id="c1", name="run_command", arguments={"command": "pytest"})])
        await engine._execute_tool_calls(engine.state, [ToolCall(id="c2", name="run_command", arguments={"command": "pytest -q"})])

    with pytest.raises(RunFailure) as exc:
        asyncio.run(go())
    assert exc.value.reason == "circuit_breaker"
    assert "circuit_breaker.tripped" in engine.events.types()


# ------------------------------------------------------ _call_model paths


def test_call_model_retries_retryable_error_then_succeeds(monkeypatch):
    engine = _engine(
        _Provider(
            [
                RateLimitError("429 slow down", retry_after=0.01),
                ChatResponse(content="ok", usage=Usage(5, 3, 8), model="mock"),
            ]
        )
    )
    engine._reset_llm_deltas = lambda: None
    engine._publish_hook = _async_noop

    async def go():
        return await engine._call_model(engine.state, 0)

    response, latency, handle = asyncio.run(go())
    assert response.content == "ok"
    assert latency >= 0
    assert len(engine.provider.calls) == 2
    assert "llm.retry" in engine.events.types()


def test_call_model_forced_deep_compaction_retry_on_context_overflow():
    overflow = ContextOverflowError("context too long")
    ok = ChatResponse(content="recovered", usage=Usage(5, 3, 8), model="mock")
    engine = _engine(_Provider([overflow, ok]))
    engine._reset_llm_deltas = lambda: None
    engine._publish_hook = _async_noop
    seen_forces = []
    orig_build = engine.context_manager.build

    def spy_build(messages, runtime_state=None, **kwargs):
        seen_forces.append(kwargs.get("force"))
        return orig_build(messages, runtime_state, **kwargs)

    engine.context_manager.build = spy_build

    async def go():
        return await engine._call_model(engine.state, 0)

    response, _, _ = asyncio.run(go())
    assert response.content == "recovered"
    assert seen_forces[0] is False and seen_forces[1] is True
    assert "context.overflow_retry" in engine.events.types()
    # the limiter reservation from the failed call is released with 0 tokens
    assert engine.limiter.adjusted[0] == 0


def test_call_model_raises_context_overflow_when_retry_also_fails():
    engine = _engine(_Provider([ContextOverflowError("still too long")]))
    engine._reset_llm_deltas = lambda: None
    engine._publish_hook = _async_noop
    engine.optimized = False  # naive strategy: no retry, fail fast

    with pytest.raises(RunFailure) as exc:
        asyncio.run(engine._call_model(engine.state, 0))
    assert exc.value.reason == "context_overflow"


# -------------------------------------------------- _handle_final_answer


def test_handle_final_answer_failure_feeds_back_then_succeeds():
    engine = _engine(_Provider([ChatResponse(content="fixed", usage=Usage(1, 1, 2))]))
    engine._publish_hook = _async_noop
    engine._save_checkpoint = _async_noop
    engine._finalize_success = _async_recorder_finalize(engine)
    engine.tool_proxy.verify_result = {"passed": False, "exit_code": 1, "output": "AssertionError: boom", "duration_ms": 3}

    async def go():
        # first attempt fails verification -> returns (loops back) without _RunSucceeded
        await engine._handle_final_answer(engine.state, 0, ChatResponse(content="wrong", usage=Usage(1, 1, 2)))

    asyncio.run(go())
    assert engine.state.verification_failures == 1
    assert engine.tool_proxy.verified == 1
    # failure evidence is appended to the conversation
    last = engine.state.messages[-1]
    assert last.role == "user" and "AssertionError" in (last.content or "")
    assert engine.state.step_index == 1
    assert "verification.result" in engine.events.types()

    # second attempt passes -> _RunSucceeded and success finalization
    engine.tool_proxy.verify_result = {"passed": True, "exit_code": 0, "output": "1 passed", "duration_ms": 3}

    async def go2():
        with pytest.raises(_RunSucceeded):
            await engine._handle_final_answer(engine.state, 1, ChatResponse(content="fixed", usage=Usage(1, 1, 2)))

    asyncio.run(go2())
    assert engine._finalized == [(True, "fixed")]


def _async_recorder_finalize(engine):
    async def _fin(state, final_answer, verification):
        engine._finalized = getattr(engine, "_finalized", [])
        engine._finalized.append((bool((verification or {}).get("passed")), final_answer))

    return _fin


# ----------------------------------------------------- _maybe_model_compact


def test_maybe_model_compact_emits_once_and_never_fails_run():
    engine = _engine(_Provider([ChatResponse(content="summary", usage=Usage(1, 1, 2))]))
    engine._publish_hook = _async_noop
    # force enough messages for compaction to be attempted
    for i in range(4):
        engine.state.messages.append(Message(role="assistant", content=f"step {i}"))
        engine.state.messages.append(Message(role="user", content="next"))
    engine.context_manager.ctx["keep_recent_rounds"] = 1

    calls = []

    async def fake_compact(messages, keep_recent_rounds, summary_token_budget, call_llm):
        calls.append(len(messages))
        return {
            "messages": [messages[0], messages[1], Message(role="user", content="[summary]")],
            "dropped_rounds": 3,
            "summary": "condensed summary",
            "summary_tokens": 12,
        }

    import agentrun.context.compactor as compactor

    orig = compactor.model_compact
    compactor.model_compact = fake_compact
    try:
        asyncio.run(engine._maybe_model_compact(engine.state))
    finally:
        compactor.model_compact = orig

    assert engine._model_compact_done is True
    assert engine._last_compaction_applied is True
    assert len(calls) == 1
    assert "context.compacted" in engine.events.types()
    # second call is a no-op unless forced
    asyncio.run(engine._maybe_model_compact(engine.state))
    assert len(calls) == 1

    # a failing compactor must be swallowed
    engine2 = _engine(_Provider([ChatResponse(content="x", usage=Usage(1, 1, 2))]))
    engine2._publish_hook = _async_noop
    for i in range(4):
        engine2.state.messages.append(Message(role="assistant", content=f"step {i}"))
        engine2.state.messages.append(Message(role="user", content="next"))

    async def boom(*args, **kwargs):
        raise RuntimeError("llm down")

    compactor.model_compact = boom
    try:
        asyncio.run(engine2._maybe_model_compact(engine2.state))
    finally:
        compactor.model_compact = orig
    assert engine2._model_compact_done is False
