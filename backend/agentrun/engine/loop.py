from __future__ import annotations

import asyncio
import copy
import json
import logging
import random
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from sqlalchemy import desc, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..config import Settings
from ..context.manager import ContextManager, estimate_tools_tokens
from ..models import Checkpoint, Run, RunApproval, ToolSnapshot
from ..harness import HarnessRuntime, resolve_harness
from ..harness.gates import (
    ApprovalGate,
    VerificationGate,
    build_memory_block,
)
from ..harness.memory_tool import MemoryTool, memory_root_for
from ..harness.skills import SkillLibrary
from ..harness.subagent import SPAWN_AGENT_TOOL_NAME, SubAgentRunner, spawn_result_json
from ..harness.policies import ToolPolicyDecision
from ..harness.risk import redact_secrets
from ..prompts import (
    build_user_prompt,
    load_project_instructions,
    tools_for_provider,
)
from ..memory import MemoryStore, memory_scope
from ..providers.base import (
    ChatRequest,
    ChatResponse,
    ContextOverflowError,
    ProviderConfigError,
    ProviderError,
    ProviderProfile,
    ToolCall,
)
from ..providers.errors import (
    AuthError,
    InvalidRequestError,
    NetworkError,
    RateLimitError,
    RateLimitExceeded,
    ProviderTimeoutError,
    ServerError,
)
from ..git_ops import commit_changes
from ..progress import clean_state_check, progress_block_for_prompt
from .. import telemetry
from ..workspace_diff import compute_workspace_diff, compute_changed_files
from .checkpoint import decode_checkpoint, encode_checkpoint
from .errors import CircuitBreaker, RunCancelled, RunFailure
from .events import EventPublisher
from .limiter import RateLimiter
from .state import RunState
from .tools import (
    MEMORY_TOOL_NAME,
    PLAN_TOOL_NAME,
    SKILL_TOOL_NAME,
    ToolExecutionResult,
    ToolProxy,
    ToolValidationError,
)

logger = logging.getLogger(__name__)

HeartbeatCallback = Callable[[], Awaitable[None]]

# llm.delta coalescing bounds: flush when buffered chars or elapsed time hit these.
_DELTA_FLUSH_CHARS = 400
_DELTA_FLUSH_SECONDS = 0.25

# Events that must be flushed to the trace pipeline immediately.
_IMMEDIATE_EVENTS = frozenset(
    {
        "run.started",
        "run.finished",
        "run.failed",
        "run.cancelled",
        "approval.requested",
        "approval.resolved",
        "approval.expired",
        "verification.result",
    }
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _truncate(text: str | None, limit: int) -> str:
    text = text or ""
    if len(text) <= limit:
        return text
    return text[: limit - 200] + f"\n...[truncated {len(text) - limit + 200} chars]...\n" + text[-200:]


class AgentEngine:
    """Core resumable agent loop with checkpointing, budget control and verification."""

    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: async_sessionmaker[AsyncSession],
        run: Run,
        profile: ProviderProfile,
        provider: Any,
        config: dict[str, Any],
        task_meta: dict[str, Any],
        events: EventPublisher,
        limiter: RateLimiter,
        tool_proxy: ToolProxy,
        worker_id: str,
        heartbeat_cb: HeartbeatCallback | None = None,
        replay_llm: bool = False,
        replay_verifications: list[dict[str, Any]] | None = None,
        external_tools: dict[str, Any] | None = None,
        provider_registry: Any | None = None,
    ):
        self.settings = settings
        self.session_factory = session_factory
        self.run = run
        self.run_id = run.id
        self.provider = provider
        self.profile = profile
        self.config = config
        self.task_meta = task_meta or {}
        self.events = events
        self.redis = events.redis
        self.limiter = limiter
        self.tool_proxy = tool_proxy
        self.worker_id = worker_id
        self.heartbeat_cb = heartbeat_cb
        self.replay_llm = replay_llm
        self.replay_mode = run.replay_mode if run.replay_of_run_id else None
        self.replay_verifications = list(replay_verifications or [])
        self._verification_cursor = 0
        # External MCP tools discovered by the worker (name -> ToolSpec). They
        # are exposed to the model only when the active profile references them.
        self.external_tools: dict[str, Any] = dict(external_tools or {})
        self.provider_registry = provider_registry

        # Harness layer: profile resolution (config/harness.yaml) + plugins.
        # The engine only orchestrates; governance policies live in agentrun.harness.
        self.harness: HarnessRuntime = resolve_harness(
            config,
            settings,
            emit_event=self._emit,
            external_tools=set(self.external_tools),
        )
        self.config = self.harness.config
        config = self.config

        self.limits = config["limits"]
        self.ver = config["verification"]
        self.ctx = config["context"]
        self.optimized = self.ctx.get("strategy", "optimized") == "optimized"
        self.context_manager = ContextManager(config, profile=profile)
        self.context_budget = self.context_manager.effective_budget()
        self.planning_enabled = self.harness.planning_enabled
        self.memory_cfg = self.harness.memory_cfg
        self.memory_tool_enabled = bool(self.memory_cfg.get("enabled", True)) and bool(
            self.memory_cfg.get("tool", True)
        )
        self.project_id = str(getattr(run, "project_id", "") or "default")
        self.memory_scope = memory_scope(
            self.task_meta, str(self.memory_cfg.get("scope_mode", "category")), self.project_id
        )
        self.memory_tool: MemoryTool | None = (
            MemoryTool(memory_root_for(settings.data_path, self.memory_scope), self.memory_scope)
            if self.memory_tool_enabled
            else None
        )
        # Repository conventions (AGENTS.md / CLAUDE.md / .agentrun/rules) are
        # loaded from the prepared workspace and appended once to the system prompt.
        workspace = settings.data_path / "runs" / str(self.run_id) / "workspace"
        self.workspace = workspace
        self.git_cfg = config.get("git_commit") or {}
        self.progress_cfg = config.get("progress") or {}
        self.project_instructions = load_project_instructions(workspace)
        self.system_prompt = self.harness.system_prompt
        if self.project_instructions:
            self.system_prompt = self.system_prompt.rstrip() + "\n\n" + self.project_instructions
        if self.progress_cfg.get("enabled", True):
            block = progress_block_for_prompt(workspace)
            if block:
                self.system_prompt = self.system_prompt.rstrip() + "\n\n" + block
        external_definitions = [
            spec.openai_definition()
            for name, spec in self.external_tools.items()
            if name in self.harness.external_tool_names
        ]
        self.subagent_enabled = self.harness.subagent_enabled
        # Progressive-disclosure skills: index only in the prompt, full body
        # loaded through the `skill` tool when the model asks for it.
        self.skill_library: SkillLibrary | None = (
            SkillLibrary(workspace) if self.harness.skills_enabled else None
        )
        if self.skill_library is not None and self.skill_library:
            index = self.skill_library.prompt_index()
            if index:
                self.system_prompt = self.system_prompt.rstrip() + "\n\n" + index
        self.skill_tool_enabled = bool(self.skill_library and self.skill_library)
        self.tools = tools_for_provider(
            profile,
            include_plan=self.planning_enabled,
            include_memory=self.memory_tool_enabled,
            include_subagent=self.subagent_enabled,
            include_skill=self.skill_tool_enabled,
            allowed_tools=self.harness.allowed_tools,
            external_definitions=external_definitions,
        )
        self.tools_tokens = estimate_tools_tokens(self.tools)
        self.tools_cfg = self.harness.tools_cfg
        self.approval_cfg = self.harness.approval_cfg
        self.memory_store = MemoryStore(session_factory, settings)
        self.memory_block: str = ""
        self.progress_block: str = ""
        self.test_command = str(
            self.ver.get("test_command")
            or self.task_meta.get("test_command")
            or ""
        ).strip()
        # Governance gates (approval / verification / memory shaping) live in
        # agentrun.harness.gates; the loop only orchestrates them.
        self.approval_gate = ApprovalGate(self.harness.approval, self.harness.permissions)
        self.verification_gate = VerificationGate(
            self.test_command,
            max_output_chars=int(self.limits.get("max_output_chars", 20000)),
        )
        self.provider_name = run.provider
        self.model = getattr(provider, "model_override", None) or run.model or profile.model
        self.price_input_per_m = float(getattr(profile, "price_input_per_m", 0.0) or 0.0)
        self.price_output_per_m = float(getattr(profile, "price_output_per_m", 0.0) or 0.0)
        self.breaker = CircuitBreaker(int(self.limits.get("circuit_breaker_failures", 5)))
        self.started_at_dt: datetime = _utcnow()
        # Streaming delta coalescing (see _on_llm_delta)
        self._delta_buffer: dict[str, list[str]] = {}
        self._delta_chars: int = 0
        self._delta_flushed_at: float = time.monotonic()
        # Incremental checkpoint bookkeeping (see engine/checkpoint.py)
        self._cp_prev_step: int | None = None
        self._cp_prev_messages: list[dict[str, Any]] | None = None
        self.state: RunState = RunState()
        # Model-assisted compaction state (see _maybe_model_compact).
        self.compaction_model_enabled = bool(self.ctx.get("enable_model_compaction", False))
        self._model_compact_done = False
        self._last_compaction_applied = False

    # ---------------------------------------------------------------- helpers

    async def _emit(self, event_type: str, payload: dict[str, Any], **kwargs: Any) -> None:
        # Terminal / gate events must reach the trace immediately (replay and
        # approval depend on them); everything else is batched by the publisher.
        if event_type in _IMMEDIATE_EVENTS:
            kwargs.setdefault("flush", True)
        await self.events.emit(str(self.run_id), event_type, payload, **kwargs)

    async def _flush_events(self) -> None:
        flush = getattr(self.events, "flush", None)
        if flush is not None:
            await flush()

    async def _publish_hook(self, event: str, payload: dict[str, Any]) -> None:
        """Fire a harness lifecycle hook; handler failures are isolated."""
        try:
            result = await self.harness.hooks.publish(event, payload)
            if result.errors:
                logger.debug("harness hooks for %s had errors: %s", event, result.errors)
        except Exception:  # noqa: BLE001 - hooks must never break a run
            logger.debug("harness hook publish failed for %s", event, exc_info=True)

    async def _is_cancelled(self) -> bool:
        try:
            value = await self.redis.get(f"agentrun:cancel:{self.run_id}")
            if value:
                return True
        except Exception:
            logger.debug("redis cancel check failed", exc_info=True)
        async with self.session_factory() as session:
            result = await session.execute(select(Run.cancel_requested_at).where(Run.id == self.run_id))
            row = result.first()
        return bool(row and row[0] is not None)

    async def _check_cancel(self) -> None:
        if await self._is_cancelled():
            raise RunCancelled()

    async def _heartbeat(self) -> None:
        now = _utcnow()
        async with self.session_factory() as session:
            async with session.begin():
                await session.execute(
                    update(Run).where(Run.id == self.run_id).values(heartbeat_at=now, current_step=self.state.step_index)
                )
        if self.heartbeat_cb is not None:
            try:
                await self.heartbeat_cb()
            except Exception:
                logger.debug("heartbeat callback failed", exc_info=True)

    async def _heartbeat_loop(self, interval_seconds: float = 20.0) -> None:
        """Refresh heartbeat / lease while a long step (LLM or tool) is in flight.

        Without this, a long retry sequence (timeouts + backoff) can exceed the
        worker stale threshold and let another worker consider the run dead and
        re-dispatch it. Cancelled when the step finishes.
        """
        try:
            while True:
                await asyncio.sleep(interval_seconds)
                try:
                    await self._heartbeat()
                except Exception:
                    logger.debug("background heartbeat failed for run %s", self.run_id, exc_info=True)
        except asyncio.CancelledError:
            return

    def _elapsed_ms(self) -> int:
        return max(0, int((_utcnow() - self.started_at_dt).total_seconds() * 1000))

    def _tokens_dict(self) -> dict[str, int]:
        return {
            "prompt_tokens": self.state.prompt_tokens,
            "completion_tokens": self.state.completion_tokens,
            "total_tokens": self.state.total_tokens,
        }

    # ----------------------------------------------------------- persistence

    async def _load_or_init_state(self) -> tuple[RunState, bool]:
        async with self.session_factory() as session:
            rows = (
                await session.execute(
                    select(Checkpoint)
                    .where(Checkpoint.run_id == self.run_id)
                    .order_by(desc(Checkpoint.step_index))
                    .limit(200)
                )
            ).scalars().all()
        cp = rows[0] if rows else None
        if cp is not None:
            states_by_step = {int(row.step_index): (row.state or {}) for row in rows}
            assembled = decode_checkpoint(states_by_step, int(cp.step_index))
            state = RunState.from_dict(assembled if assembled is not None else (cp.state or {}))
            if state.started_at:
                try:
                    self.started_at_dt = datetime.fromisoformat(state.started_at)
                except Exception:
                    self.started_at_dt = _utcnow()
            else:
                state.started_at = self.started_at_dt.isoformat()
            return state, True

        now = _utcnow()
        self.started_at_dt = now
        state = RunState(step_index=0, started_at=now.isoformat())
        prompt = self.run.prompt or build_user_prompt(str(self.task_meta.get("issue") or ""))
        state.messages = [
            Message_system(self.system_prompt),
            Message_user(prompt),
        ]
        return state, False

    async def _save_checkpoint(self, state: RunState, *, emit_event: bool = True) -> None:
        now = _utcnow()
        full_state = state.to_dict()
        message_dicts = list(full_state.get("messages") or [])
        checkpoint_state = encode_checkpoint(
            full_state,
            prev_step=self._cp_prev_step,
            prev_messages=self._cp_prev_messages,
            message_dicts=message_dicts,
        )[0]
        async with self.session_factory() as session:
            async with session.begin():
                stmt = pg_insert(Checkpoint).values(
                    run_id=self.run_id,
                    step_index=state.step_index,
                    state=checkpoint_state,
                    created_at=now,
                )
                stmt = stmt.on_conflict_do_update(
                    index_elements=["run_id", "step_index"],
                    set_={"state": stmt.excluded.state, "created_at": now},
                )
                await session.execute(stmt)
                await session.execute(
                    update(Run)
                    .where(Run.id == self.run_id)
                    .values(
                        current_step=state.step_index,
                        total_prompt_tokens=state.prompt_tokens,
                        total_completion_tokens=state.completion_tokens,
                        total_tokens=state.total_tokens,
                        total_llm_latency_ms=state.total_llm_latency_ms,
                        heartbeat_at=now,
                    )
                )
        self._cp_prev_step = state.step_index
        self._cp_prev_messages = message_dicts
        if emit_event:
            await self._emit(
                "checkpoint.saved",
                {
                    "step": state.step_index,
                    "messages": len(state.messages),
                    "tokens": self._tokens_dict(),
                    "modified_files": state.modified_files,
                },
            )

    async def _finalize_git(self, state: RunState, final_answer: str) -> dict[str, Any]:
        """Optionally commit workspace changes and return git metadata for the result."""
        info: dict[str, Any] = {}
        if not self.git_cfg.get("enabled", False):
            return info
        if not self.workspace.is_dir():
            return {"ok": False, "error": "workspace missing"}
        try:
            changes = await asyncio.to_thread(
                compute_changed_files, self.settings, str(self.run_id), self.run.task_id
            )
            prefix = str(self.git_cfg.get("message") or "").strip()
            summary = " ".join((final_answer or "").split())[:80] or f"run {self.run_id}"
            message = f"{prefix} {summary}".strip() if prefix else f"agentrun: {summary}"
            committed = await asyncio.to_thread(commit_changes, self.workspace, message)
            info = {
                "ok": bool(committed.get("ok")),
                "committed": bool(committed.get("committed")),
                "commit": committed.get("head") or "",
                "message": committed.get("message") or message,
                "changed_files": [c["path"] for c in changes],
                "error": committed.get("error"),
            }
            await self._emit("git.committed", {"step": state.step_index, **info})
        except Exception as exc:  # noqa: BLE001 - git must never break a run
            logger.warning("git commit failed for run %s: %s", self.run_id, exc)
            info = {"ok": False, "error": str(exc)[:300]}
        return info

    async def _progress_clean_state(self, state: RunState) -> dict[str, Any]:
        """Run the clean-state gate when the long-horizon progress switch is on."""
        if not self.progress_cfg.get("clean_state_check", False):
            return {"ok": True, "reason": "disabled", "progress": {}}
        return await asyncio.to_thread(clean_state_check, self.workspace)

    async def _finalize_success(
        self, state: RunState, final_answer: str, verification: dict[str, Any] | None
    ) -> None:
        now = _utcnow()
        duration_ms = self._elapsed_ms()
        passed: bool | None = None
        if verification is not None:
            passed = bool(verification.get("passed"))
        diff = await asyncio.to_thread(
            compute_workspace_diff, self.settings, str(self.run_id), self.run.task_id
        )
        git_info = await self._finalize_git(state, final_answer)
        result = {
            "final_answer": final_answer,
            "verification": verification,
            "modified_files": state.modified_files,
            "file_changes": state.file_changes,
            "steps": state.step_index,
            "tokens": self._tokens_dict(),
            "cost_usd": round(state.cost_usd, 6),
            "duration_ms": duration_ms,
            "passed": passed if passed is not None else True,
            "diff": diff,
            "plan": state.plan,
            "harness_profile": self.harness.name,
            "git": git_info,
        }
        async with self.session_factory() as session:
            async with session.begin():
                await session.execute(
                    update(Run)
                    .where(Run.id == self.run_id)
                    .values(
                        status="succeeded",
                        result=result,
                        error=None,
                        failure_reason=None,
                        current_step=state.step_index,
                        total_prompt_tokens=state.prompt_tokens,
                        total_completion_tokens=state.completion_tokens,
                        total_tokens=state.total_tokens,
                        total_llm_latency_ms=state.total_llm_latency_ms,
                        duration_ms=duration_ms,
                        verification_passed=passed,
                        finished_at=now,
                        heartbeat_at=now,
                    )
                )
        await self._emit(
            "run.finished",
            {
                "status": "succeeded",
                "passed": passed,
                "steps": state.step_index,
                "tokens": self._tokens_dict(),
                "duration_ms": duration_ms,
                "final_answer": _truncate(final_answer, 4000),
                "verification": _summarize_verification(verification),
                "harness_profile": self.harness.name,
            },
        )
        await self._publish_hook(
            "run.finish",
            {
                "status": "succeeded",
                "passed": passed,
                "steps": state.step_index,
                "tokens": self._tokens_dict(),
                "duration_ms": duration_ms,
                "profile": self.harness.name,
            },
        )

    async def _finalize_failure(self, state: RunState, reason: str, message: str, detail: dict[str, Any] | None = None) -> None:
        now = _utcnow()
        duration_ms = self._elapsed_ms()
        last_ver = state.last_verification or {}
        passed = last_ver.get("passed") if last_ver else None
        diff = await asyncio.to_thread(
            compute_workspace_diff, self.settings, str(self.run_id), self.run.task_id
        )
        result = {
            "failure_reason": reason,
            "failure_detail": detail or {},
            "last_verification": last_ver,
            "modified_files": state.modified_files,
            "file_changes": state.file_changes,
            "steps": state.step_index,
            "tokens": self._tokens_dict(),
            "cost_usd": round(state.cost_usd, 6),
            "duration_ms": duration_ms,
            "passed": False,
            "diff": diff,
            "plan": state.plan,
            "harness_profile": self.harness.name,
        }
        async with self.session_factory() as session:
            async with session.begin():
                await session.execute(
                    update(Run)
                    .where(Run.id == self.run_id)
                    .values(
                        status="failed",
                        result=result,
                        error=message[:4000],
                        failure_reason=reason,
                        current_step=state.step_index,
                        total_prompt_tokens=state.prompt_tokens,
                        total_completion_tokens=state.completion_tokens,
                        total_tokens=state.total_tokens,
                        total_llm_latency_ms=state.total_llm_latency_ms,
                        duration_ms=duration_ms,
                        verification_passed=passed,
                        finished_at=now,
                        heartbeat_at=now,
                    )
                )
        await self._emit(
            "run.failed",
            {
                "status": "failed",
                "failure_reason": reason,
                "error": _truncate(message, 1500),
                "steps": state.step_index,
                "tokens": self._tokens_dict(),
                "duration_ms": duration_ms,
                "last_verification": _summarize_verification(last_ver),
                "harness_profile": self.harness.name,
            },
        )
        await self._publish_hook(
            "run.finish",
            {
                "status": "failed",
                "failure_reason": reason,
                "steps": state.step_index,
                "tokens": self._tokens_dict(),
                "duration_ms": duration_ms,
                "profile": self.harness.name,
            },
        )

    async def _finalize_cancelled(self, state: RunState) -> None:
        now = _utcnow()
        duration_ms = self._elapsed_ms()
        result = {
            "failure_reason": "cancelled",
            "last_verification": state.last_verification,
            "modified_files": state.modified_files,
            "steps": state.step_index,
            "tokens": self._tokens_dict(),
            "cost_usd": round(state.cost_usd, 6),
            "duration_ms": duration_ms,
            "passed": False,
            "plan": state.plan,
            "harness_profile": self.harness.name,
        }
        async with self.session_factory() as session:
            async with session.begin():
                await session.execute(
                    update(Run)
                    .where(Run.id == self.run_id)
                    .values(
                        status="cancelled",
                        result=result,
                        error="run cancelled by user",
                        failure_reason="cancelled",
                        current_step=state.step_index,
                        total_prompt_tokens=state.prompt_tokens,
                        total_completion_tokens=state.completion_tokens,
                        total_tokens=state.total_tokens,
                        duration_ms=duration_ms,
                        finished_at=now,
                        heartbeat_at=now,
                    )
                )
        await self._emit(
            "run.cancelled",
            {
                "status": "cancelled",
                "failure_reason": "cancelled",
                "steps": state.step_index,
                "tokens": self._tokens_dict(),
                "duration_ms": duration_ms,
                "harness_profile": self.harness.name,
            },
        )
        await self._publish_hook(
            "run.finish",
            {
                "status": "cancelled",
                "failure_reason": "cancelled",
                "steps": state.step_index,
                "tokens": self._tokens_dict(),
                "duration_ms": duration_ms,
                "profile": self.harness.name,
            },
        )

    # ------------------------------------------------------------- main loop

    async def execute(self) -> None:
        run_span = telemetry.start_span(
            "agentrun.run",
            attributes={
                "agentrun.run_id": str(self.run_id),
                "agentrun.task_id": self.run.task_id or "",
                "agentrun.profile": self.harness.name,
                "agentrun.provider": self.provider_name,
                "agentrun.model": self.model,
            },
        )
        try:
            await self._execute_inner(run_span)
        finally:
            telemetry.end_span(
                run_span,
                attributes={
                    "agentrun.status": self.state.last_error or "done",
                    "agentrun.steps": self.state.step_index,
                    "agentrun.total_tokens": self.state.total_tokens,
                    "agentrun.cost_usd": round(self.state.cost_usd, 6),
                },
            )

    async def _execute_inner(self, run_span: Any = None) -> None:
        try:
            state, existed = await self._load_or_init_state()
            self.state = state
            now = _utcnow()
            async with self.session_factory() as session:
                async with session.begin():
                    await session.execute(
                        update(Run)
                        .where(Run.id == self.run_id)
                        .values(
                            status="running",
                            started_at=Run.started_at if self.run.started_at else now,
                            heartbeat_at=now,
                            resume_count=(self.run.resume_count + 1) if existed else self.run.resume_count,
                            error=None,
                            failure_reason=None,
                            finished_at=None,
                        )
                    )
            await self._emit(
                "run.started",
                {
                    "resumed": existed,
                    "step": state.step_index,
                    "provider": self.provider_name,
                    "model": self.model,
                    "replay_mode": self.replay_mode,
                    "harness_profile": self.harness.name,
                },
            )
            await self._publish_hook(
                "run.start",
                {
                    "run_id": str(self.run_id),
                    "step": state.step_index,
                    "resumed": existed,
                    "profile": self.harness.name,
                    "provider": self.provider_name,
                    "model": self.model,
                },
            )
            if not existed:
                await self._save_checkpoint(state)

            if self.memory_cfg.get("enabled", True):
                await self._load_memory_context()

            if state.pending_approval:
                resumed_ok = await self._resume_pending_approval(state)
                if not resumed_ok:
                    return

            while True:
                await self._check_cancel()
                await self._heartbeat()
                self._enforce_limits(state)
                heartbeat_task = asyncio.create_task(self._heartbeat_loop())
                try:
                    await self._run_step(state)
                finally:
                    heartbeat_task.cancel()
                    try:
                        await heartbeat_task
                    except asyncio.CancelledError:
                        pass
                    await self._flush_events()
                    await self._publish_hook(
                        "step.end",
                        {
                            "step": state.step_index,
                            "tokens": self._tokens_dict(),
                            "profile": self.harness.name,
                        },
                    )

        except RunCancelled:
            await self._finalize_cancelled(self.state)
        except RunFailure as failure:
            if failure.reason == "step_limit" and self.state.last_verification and not self.state.last_verification.get("passed"):
                failure = RunFailure("test_failed", failure.message, detail=failure.detail)
            await self._finalize_failure(self.state, failure.reason, failure.message, failure.detail)
        except _WaitApproval:
            return
        except _RunSucceeded:
            return
        except asyncio.CancelledError:
            logger.info("engine cancelled for run %s (worker shutdown)", self.run_id)
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("unexpected engine error for run %s", self.run_id)
            await self._finalize_failure(self.state, "internal_error", f"{type(exc).__name__}: {exc}")
        finally:
            try:
                await self._flush_events()
            except Exception:  # noqa: BLE001
                logger.debug("event flush failed for run %s", self.run_id, exc_info=True)
            try:
                await asyncio.shield(self.tool_proxy.cleanup())
            except Exception:
                logger.debug("cleanup failed for run %s", self.run_id, exc_info=True)
            try:
                self.harness.plugin_context.dispose()
            except Exception:  # pragma: no cover - defensive
                logger.debug("plugin dispose failed for run %s", self.run_id, exc_info=True)

    async def _load_memory_context(self) -> None:
        """Assemble the memory block (long-term recall + /memories index)."""
        retrieval = await self.memory_store.retrieve(
            self.task_meta, self.memory_cfg, project_id=self.project_id
        )
        if retrieval.items:
            await self._emit("memory.retrieved", retrieval.to_trace())
        index = self.memory_tool.directory_index() if self.memory_tool is not None else ""
        self.memory_block, trace = build_memory_block(
            retrieval.block, index, scope=self.memory_scope
        )
        if self.progress_cfg.get("enabled", True):
            self.progress_block = progress_block_for_prompt(self.workspace)
        if trace is not None:
            await self._emit("memory.retrieved", trace)

    def _enforce_limits(self, state: RunState, *, in_step: bool = False) -> None:
        # Mid-step checks only cover resource budgets: the step counter has not
        # been advanced yet for the round currently running.
        if not in_step:
            max_steps = int(self.limits.get("max_steps", 12))
            if state.step_index >= max_steps:
                raise RunFailure("step_limit", f"step limit reached ({max_steps} steps)")
        max_seconds = int(self.limits.get("max_run_seconds", 900))
        if self._elapsed_ms() / 1000.0 > max_seconds:
            raise RunFailure("timeout", f"run exceeded max duration of {max_seconds}s")
        max_tokens = int(self.limits.get("max_tokens_per_run", 120000))
        if state.total_tokens >= max_tokens:
            raise RunFailure("budget_exceeded", f"token budget exceeded ({state.total_tokens} >= {max_tokens})")
        max_cost = float(self.limits.get("max_cost_usd", 0.0) or 0.0)
        if max_cost > 0 and state.cost_usd >= max_cost:
            raise RunFailure(
                "budget_exceeded",
                f"cost budget exceeded (${state.cost_usd:.4f} >= ${max_cost:.4f})",
            )

    async def _maybe_model_compact(self, state: RunState, *, force: bool = False) -> None:
        """Summarize older rounds with the model when context is under pressure.

        Replaces the canonical history with a model summary + the recent
        rounds kept verbatim. Falls back silently to deterministic compaction
        on any failure (one bounded extra LLM call).
        """
        from ..context.compactor import model_compact

        if self._model_compact_done and not force:
            return
        if len(state.messages) < 6:
            return
        self._last_compaction_applied = False

        async def _call(request: ChatRequest) -> ChatResponse:
            return await self.provider.chat(request)

        budget = int(self.context_manager.ctx.get("summary_token_budget", 600))
        try:
            result = await model_compact(
                state.messages,
                keep_recent_rounds=int(self.context_manager.ctx.get("keep_recent_rounds", 3)),
                summary_token_budget=budget,
                call_llm=_call,
            )
        except Exception as exc:  # noqa: BLE001 - never fail the run on compaction
            logger.warning("model compaction failed for run %s: %s", self.run_id, exc)
            return
        if not result:
            return
        state.messages = result["messages"]
        self._model_compact_done = True
        self._last_compaction_applied = True
        await self._emit(
            "context.compacted",
            {
                "step": state.step_index,
                "source": "model",
                "dropped_rounds": result["dropped_rounds"],
                "summary_tokens": result["summary_tokens"],
                "summary_preview": _truncate(result["summary"], 600),
            },
        )
        logger.info(
            "model compaction for run %s: dropped %s rounds, summary %s tokens",
            self.run_id,
            result["dropped_rounds"],
            result["summary_tokens"],
        )

    async def _run_step(self, state: RunState) -> None:
        """One agent round: build context -> call model -> act on the reply.

        The three phases live in ``_call_model`` / ``_account_llm_response`` /
        ``_handle_tool_calls`` / ``_handle_final_answer`` so this orchestration
        method stays readable.
        """
        step = state.step_index
        response, latency_ms, handle = await self._call_model(state, step)
        await self._flush_llm_deltas()
        await self._account_llm_response(state, step, response, latency_ms, handle)
        state.messages.append(Message_from_response(response))

        if response.tool_calls:
            await self._handle_tool_calls(state, step, response)
            return
        await self._handle_final_answer(state, step, response)

    async def _call_model(self, state: RunState, step: int) -> tuple[ChatResponse, int, Any]:
        """Build the budgeted prompt (retrying once on overflow) and call the LLM."""
        force = False
        overflow_retried = False
        built = None
        response: ChatResponse | None = None
        latency_ms = 0
        handle = None

        while True:
            self._reset_llm_deltas()
            built = self.context_manager.build(
                state.messages,
                state.runtime_state(),
                extra_tokens=self.tools_tokens,
                budget_tokens=self.context_budget,
                force=force,
                memory_block=self.memory_block,
                        progress_block=self.progress_block,
            )
            # Optional model-assisted compaction (Anthropic compaction pattern):
            # only when the deterministic pipeline still overflowed / compacted
            # heavily and the model path is enabled for this run.
            if (
                self.optimized
                and not self.replay_llm
                and self.compaction_model_enabled
                and (built.stats.compacted or built.stats.overflow_after or force)
            ):
                await self._maybe_model_compact(state, force=force)
                if self._last_compaction_applied:
                    built = self.context_manager.build(
                        state.messages,
                        state.runtime_state(),
                        extra_tokens=self.tools_tokens,
                        budget_tokens=self.context_budget,
                        force=force,
                        memory_block=self.memory_block,
                        progress_block=self.progress_block,
                    )
            await self._emit("context.built", {"step": step, "stats": built.stats.to_dict()})
            await self._publish_hook("context.built", {"step": step, "stats": built.stats.to_dict()})
            est_output = min(
                int(self.limits.get("max_output_tokens", 2048)),
                int(self.profile.max_output_tokens or 2048),
            )
            estimate = built.stats.after_tokens + est_output
            if not self.replay_llm:
                try:
                    handle = await self.limiter.acquire(
                        provider=self.provider_name,
                        model=self.model,
                        estimated_tokens=estimate,
                        rpm=int(self.profile.rate_limit.rpm),
                        tpm=int(self.profile.rate_limit.tpm),
                        window_seconds=int(self.profile.rate_limit.window_seconds),
                        max_wait_seconds=float(self.limits.get("rate_limit_max_wait_seconds", 30)),
                    )
                except RateLimitExceeded as exc:
                    raise RunFailure("rate_limited", str(exc)) from exc
            try:
                response, latency_ms = await self._call_llm_with_retries(built.messages, state, step)
                break
            except ContextOverflowError as exc:
                if handle is not None:
                    await self.limiter.adjust(handle, 0)
                    handle = None
                if self.optimized and not overflow_retried and not self.replay_llm:
                    overflow_retried = True
                    force = True
                    await self._emit(
                        "context.overflow_retry",
                        {"step": step, "error": _truncate(str(exc), 500), "action": "forced deep compaction retry"},
                    )
                    continue
                raise RunFailure("context_overflow", f"context window exceeded: {exc}") from exc

        assert response is not None and built is not None
        return response, latency_ms, handle

    async def _account_llm_response(
        self, state: RunState, step: int, response: ChatResponse, latency_ms: int, handle: Any
    ) -> None:
        """Update token/cost accounting and emit the llm.response telemetry."""
        usage = response.usage
        await self.limiter.adjust(handle, usage.total_tokens)

        state.prompt_tokens += usage.prompt_tokens
        state.completion_tokens += usage.completion_tokens
        state.total_tokens += usage.total_tokens
        state.llm_calls += 1
        state.total_llm_latency_ms += latency_ms
        call_provider = self.provider_name
        price_in = self.price_input_per_m
        price_out = self.price_output_per_m
        # A fallback provider chain may answer from another profile: attribute
        # usage and cost to the provider that actually served the response.
        chain_name = getattr(self.provider, "last_provider_name", None)
        if chain_name and chain_name != self.provider_name and self.provider_registry is not None:
            call_provider = chain_name
            try:
                fb_profile = self.provider_registry.get_profile(chain_name)
                price_in = float(getattr(fb_profile, "price_input_per_m", 0.0) or 0.0)
                price_out = float(getattr(fb_profile, "price_output_per_m", 0.0) or 0.0)
            except Exception:  # noqa: BLE001
                pass
        call_cost = (
            usage.prompt_tokens / 1_000_000.0 * price_in
            + usage.completion_tokens / 1_000_000.0 * price_out
        )
        state.cost_usd += call_cost
        # In-step budget check: a single large response can blow past the
        # run budget between step boundaries; fail immediately instead of
        # letting the next step start with an already-exhausted budget.
        self._enforce_limits(state, in_step=True)

        model_used = response.model or self.model
        await self._emit(
            "llm.response",
            {
                "step": step,
                "provider": call_provider,
                "model": model_used,
                "content": _truncate(response.content, 4000),
                "reasoning_content": _truncate(response.reasoning_content, 1200) if response.reasoning_content else None,
                "tool_calls": [
                    {"id": tc.id, "name": tc.name, "arguments": tc.arguments, "parse_error": tc.parse_error}
                    for tc in response.tool_calls
                ],
                "finish_reason": response.finish_reason,
                "usage": usage.to_dict(),
                "cost_usd": round(call_cost, 6),
                "latency_ms": latency_ms,
            },
        )
        await self.events.record_token_usage(
            str(self.run_id),
            step=step,
            provider=call_provider,
            model=model_used,
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
            total_tokens=usage.total_tokens,
            latency_ms=latency_ms,
        )
        await self._publish_hook(
            "llm.response",
            {
                "step": step,
                "model": model_used,
                "tool_calls": len(response.tool_calls),
                "usage": usage.to_dict(),
                "latency_ms": latency_ms,
                "profile": self.harness.name,
            },
        )

    async def _handle_tool_calls(self, state: RunState, step: int, response: ChatResponse) -> None:
        """Gate tool calls through human approval when required, else execute them."""
        gated = [call for call in response.tool_calls if self._requires_approval(call)]
        if gated and not self.replay_mode:
            await self._pause_for_approval(state, step, response.tool_calls, gated)
        await self._execute_tool_calls(state, response.tool_calls)
        state.step_index += 1
        await self._save_checkpoint(state)

    async def _pause_for_approval(
        self, state: RunState, step: int, tool_calls: list[ToolCall], gated: list[ToolCall]
    ) -> None:
        state.pending_approval = self.approval_gate.build_pending(
            step, tool_calls, gated, _utcnow().isoformat()
        )
        await self._save_checkpoint(state)
        await self._mark_waiting_approval(state)
        await self._emit("approval.requested", self.approval_gate.requested_trace(step, gated))
        await self._publish_hook("approval.required", self.approval_gate.required_hook(step, gated, self.harness.name))
        raise _WaitApproval()

    async def _handle_final_answer(self, state: RunState, step: int, response: ChatResponse) -> None:
        """Run the stop_check gate, then the verification gate, then settle the run."""
        if not self.replay_llm and self.harness.hooks.has_listeners("stop_check"):
            stop = await self.harness.hooks.publish(
                "stop_check",
                {
                    "step": step,
                    "final_answer": response.content or "",
                    "plan": copy.deepcopy(state.plan),
                    "plan_unfinished": any(
                        isinstance(item, dict) and item.get("status") != "done"
                        for item in (state.plan or [])
                    ),
                    "modified_files": list(state.modified_files),
                    "last_verification": _summarize_verification(state.last_verification),
                    "profile": self.harness.name,
                },
            )
            if stop.blocked:
                await self._emit(
                    "harness.policy_blocked",
                    {
                        "step": step,
                        "tool_name": "final_answer",
                        "reason": stop.message or "stop vetoed by harness hook",
                        "error_type": stop.error_type or "hook_denied",
                        "source": "hook:stop_check",
                        "profile": self.harness.name,
                    },
                )
                state.messages.append(
                    Message_user(
                        "[Harness stop hook] Your final answer was rejected: "
                        + (stop.message or "the task is not complete yet")
                        + "\nContinue working with the tools, then reply again when truly done."
                    )
                )
                state.step_index += 1
                await self._save_checkpoint(state)
                return

        # Long-horizon clean-state gate: progress blockers keep the model working.
        if not self.replay_llm and self.progress_cfg.get("clean_state_check", False):
            clean = await self._progress_clean_state(state)
            if not clean.get("ok", True):
                await self._emit("progress.clean_state_failed", {"step": step, **clean})
                state.messages.append(
                    Message_user(
                        "[Harness clean-state check] The run cannot finish yet: "
                        + str(clean.get("reason") or "progress is not clean")
                        + "\nResolve the blocker or update AGENTRUN_PROGRESS.md, then reply again."
                    )
                )
                state.step_index += 1
                await self._save_checkpoint(state)
                return

        # Final answer candidate -> automated verification gate.
        verification = await self._verify(state)
        if verification is None or verification.get("passed"):
            state.step_index += 1
            await self._save_checkpoint(state)
            await self._finalize_success(state, response.content or "", verification)
            raise _RunSucceeded()
        # Verification failed: feed failure evidence back into the loop.
        outcome = self.verification_gate.build(
            verification or {}, attempt=state.verification_failures, replayed=bool((verification or {}).get("replayed", False))
        )
        state.messages.append(Message_user(self.verification_gate.feedback(outcome, state.verification_failures)))
        state.step_index += 1
        await self._save_checkpoint(state)

    async def _on_llm_delta(self, kind: str, text: str) -> None:
        """Buffer a streamed model delta and flush it in bounded batches.

        Providers may emit one delta per token; forwarding each one would mean
        thousands of Redis publishes / Kafka sends per step. Deltas are merged
        per kind and flushed when the buffer grows past ``_DELTA_FLUSH_CHARS`` or
        the flush interval elapsed (a final flush happens when the stream ends).
        ``llm.delta`` is SSE-only: it is never written to the trace table.
        """
        if not text:
            return
        bucket = self._delta_buffer.setdefault(kind, [])
        bucket.append(text)
        self._delta_chars += len(text)
        now = time.monotonic()
        if self._delta_chars >= _DELTA_FLUSH_CHARS or (now - self._delta_flushed_at) >= _DELTA_FLUSH_SECONDS:
            await self._flush_llm_deltas()

    def _reset_llm_deltas(self) -> None:
        """Drop buffered deltas (start of a new model call, or after a failure)."""
        self._delta_buffer = {}
        self._delta_chars = 0
        self._delta_flushed_at = time.monotonic()

    async def _flush_llm_deltas(self) -> None:
        """Emit one llm.delta per buffered kind (no-op when nothing is pending)."""
        if not self._delta_buffer:
            return
        step = self.state.step_index
        buffered = self._delta_buffer
        self._delta_buffer = {}
        self._delta_chars = 0
        self._delta_flushed_at = time.monotonic()
        for kind, parts in buffered.items():
            text = "".join(parts)
            if not text:
                continue
            # Streaming deltas carry raw model output straight to SSE clients;
            # mask credentials here so partial/merged chunks cannot leak them.
            text = redact_secrets(text)
            await self._emit(
                "llm.delta",
                {"step": step, "kind": kind, "text": text[:4000]},
                publish_trace=False,
            )

    async def _call_llm_with_retries(
        self, prompt_messages: list[Any], state: RunState, step: int
    ) -> tuple[ChatResponse, int]:
        max_retries = int(self.limits.get("llm_max_retries", 2))
        base = float(self.limits.get("llm_backoff_base_seconds", 1.0))
        cap = float(self.limits.get("llm_backoff_max_seconds", 20.0))
        attempt = 0
        last_error: Exception | None = None
        metadata = {
            "step_index": step,
            "task_id": self.run.task_id,
            # Benchmark tasks carry a scripted mock plan; custom tasks / tests
            # may supply one via run config (same test affordance as
            # mock_step_delay_seconds).
            "mock_plan": self.task_meta.get("mock_plan") or self.config.get("mock_plan") or [],
            "enforce_context_window": True,
            "mock_step_delay_seconds": float(self.config.get("mock_step_delay_seconds", 0.0) or 0.0),
        }
        stream_enabled = bool(self.limits.get("llm_stream", True)) and not self.replay_llm
        raw_tool_choice = self.limits.get("tool_choice", "auto")
        if isinstance(raw_tool_choice, str) and raw_tool_choice not in ("auto", "required", "none"):
            # A bare tool name means "call this tool": map to the structured form.
            tool_choice: Any = {"name": raw_tool_choice} if raw_tool_choice else "auto"
        else:
            tool_choice = raw_tool_choice
        request = ChatRequest(
            messages=prompt_messages,
            tools=self.tools,
            model=self.model,
            temperature=None,
            max_tokens=int(self.limits.get("max_output_tokens", 2048)),
            metadata=metadata,
            stream=stream_enabled,
            on_delta=self._on_llm_delta if stream_enabled else None,
            tool_choice=tool_choice,
            reasoning_effort=str(self.limits.get("reasoning_effort", "") or "") or None,
        )
        await self._publish_hook(
            "llm.request",
            {
                "step": step,
                "provider": self.provider_name,
                "model": self.model,
                "message_count": len(prompt_messages),
                "tool_count": len(self.tools),
                "profile": self.harness.name,
            },
        )
        while True:
            try:
                started = time.perf_counter()
                llm_span = telemetry.start_span(
                    "agentrun.llm.call",
                    attributes={
                        "agentrun.run_id": str(self.run_id),
                        "agentrun.step": step,
                        "llm.provider": self.provider_name,
                        "llm.model": self.model,
                        "llm.message_count": len(prompt_messages),
                        "llm.tool_count": len(self.tools),
                    },
                )
                try:
                    response = await self.provider.chat(request)
                except BaseException as exc:
                    telemetry.end_span(llm_span, error=exc)
                    raise
                latency_ms = int((time.perf_counter() - started) * 1000)
                telemetry.end_span(
                    llm_span,
                    attributes={
                        "llm.latency_ms": latency_ms,
                        "llm.total_tokens": response.usage.total_tokens,
                        "llm.tool_calls": len(response.tool_calls),
                    },
                )
                return response, latency_ms
            except ContextOverflowError:
                raise
            except (RateLimitError, ProviderTimeoutError, NetworkError, ServerError) as exc:
                attempt += 1
                last_error = exc
                if attempt > max_retries:
                    break
                delay = 0.0
                retry_after = getattr(exc, "retry_after", None)
                if retry_after is not None:
                    delay = min(cap, max(0.0, float(retry_after)))
                else:
                    delay = min(cap, base * (2 ** (attempt - 1))) + random.uniform(0, 0.15)
                await self._emit(
                    "llm.retry",
                    {
                        "step": step,
                        "attempt": attempt,
                        "max_retries": max_retries,
                        "error_type": getattr(exc, "code", "provider_error"),
                        "message": _truncate(getattr(exc, "message", str(exc)), 300),
                        "delay_ms": int(delay * 1000),
                    },
                )
                await asyncio.sleep(delay)
            except ProviderConfigError as exc:
                raise RunFailure("provider_config", str(exc)) from exc
            except AuthError as exc:
                raise RunFailure("auth_error", str(exc)) from exc
            except InvalidRequestError as exc:
                raise RunFailure("invalid_request", str(exc)) from exc
            except ProviderError as exc:
                raise RunFailure(
                    "llm_error", f"provider error ({getattr(exc, 'code', 'provider_error')}): {exc}"
                ) from exc
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                raise RunFailure("llm_error", f"unexpected provider failure: {type(exc).__name__}: {exc}") from exc

        raise RunFailure(
            "llm_error",
            f"LLM call failed after {attempt} attempt(s): {getattr(last_error, 'message', str(last_error))}",
        )

    # ------------------------------------------------------- harness governance

    def _requires_approval(self, call: ToolCall) -> bool:
        replay = bool(self.replay_mode) or bool(self.replay_llm)
        return self.approval_gate.requires_approval(call, replay=replay)

    def _signature(self, call: ToolCall) -> str:
        return self.harness.loop_guard.signature(call)

    def _check_tool_loop(self, state: RunState, call: ToolCall) -> tuple[bool, str, str, int]:
        check = self.harness.loop_guard.check(state, call)
        return check.blocked, check.signature, check.preview, check.repeats

    def _can_parallel(self, call: ToolCall) -> bool:
        if self._requires_approval(call):
            return False
        return self.harness.parallelism.can_parallel(call, replay_mode=bool(self.replay_mode))

    def _evaluate_tool_policies(self, state: RunState, call: ToolCall) -> ToolPolicyDecision | None:
        """Run the harness policy chain (permissions -> whitelist -> plugins)."""
        return self.harness.evaluate_tool_policies(call, state)

    async def _record_policy_block(
        self, state: RunState, call: ToolCall, decision: ToolPolicyDecision
    ) -> None:
        error_content = json.dumps(
            {
                "ok": False,
                "error": decision.reason or "blocked by harness policy",
                "error_type": decision.error_type or "policy_blocked",
            },
            ensure_ascii=False,
        )
        await self._emit(
            "tool.call",
            {
                "step": state.step_index,
                "tool_call_id": call.id,
                "tool_name": call.name,
                "arguments": call.arguments,
                "replayed": False,
            },
        )
        await self._emit(
            "harness.policy_blocked",
            {
                "step": state.step_index,
                "tool_call_id": call.id,
                "tool_name": call.name,
                "reason": decision.reason,
                "error_type": decision.error_type,
                "profile": self.harness.name,
            },
        )
        state.messages.append(Message_tool(call.id, call.name, error_content))
        await self._emit(
            "tool.result",
            {
                "step": state.step_index,
                "tool_call_id": call.id,
                "tool_name": call.name,
                "content": error_content,
                "is_error": True,
                "infra_error": False,
                "duration_ms": 0,
                "replayed": False,
                "blocked_by_policy": True,
            },
        )

    async def _invoke_tool(
        self, state: RunState, call: ToolCall, *, approved: bool = False
    ) -> ToolExecutionResult:
        payload = {
            "step": state.step_index,
            "tool_call_id": call.id,
            "tool_name": call.name,
            "arguments": call.arguments,
            "profile": self.harness.name,
        }
        await self._publish_hook("tool.before", payload)

        # Decision hook PreToolUse equivalent: plugins may deny or rewrite the
        # call. Errors/timeouts inside handlers are isolated by HookBus.
        pre = await self.harness.hooks.publish(
            "tool.pre", {**payload, "arguments": call.arguments}
        )
        if pre.blocked:
            await self._emit(
                "harness.policy_blocked",
                {
                    "step": state.step_index,
                    "tool_call_id": call.id,
                    "tool_name": call.name,
                    "reason": pre.message,
                    "error_type": pre.error_type or "hook_denied",
                    "source": "hook:tool.pre",
                    "profile": self.harness.name,
                },
            )
            return ToolExecutionResult(
                content=json.dumps(
                    {
                        "ok": False,
                        "error": pre.message or "blocked by harness hook",
                        "error_type": pre.error_type or "hook_denied",
                    },
                    ensure_ascii=False,
                ),
                is_error=True,
                duration_ms=0,
                meta={"blocked_by_hook": True},
            )
        if pre.updated and isinstance(pre.updated.get("arguments"), dict):
            call.arguments = dict(pre.updated["arguments"])
            await self._emit(
                "harness.plugin",
                {
                    "step": state.step_index,
                    "plugin": "hook:tool.pre",
                    "event": "tool.pre",
                    "tool_name": call.name,
                    "action": "rewrote_arguments",
                },
            )

        tool_span = telemetry.start_span(
            "agentrun.tool.call",
            attributes={
                "agentrun.run_id": str(self.run_id),
                "agentrun.step": state.step_index,
                "tool.name": call.name,
                "tool.approved": bool(approved),
            },
        )
        try:
            result = await self.tool_proxy.execute(
                call.name, call.arguments, state.step_index, approved=approved
            )
        except BaseException as exc:
            telemetry.end_span(tool_span, error=exc)
            raise
        telemetry.end_span(
            tool_span,
            attributes={
                "tool.duration_ms": result.duration_ms,
                "tool.is_error": result.is_error,
                "tool.infra_error": result.infra_error,
            },
        )

        # Decision hook PostToolUse equivalent: plugins may rewrite the result
        # content or attach feedback the model will see.
        post = await self.harness.hooks.publish(
            "tool.post",
            {
                **payload,
                "arguments": call.arguments,
                "content": result.content,
                "is_error": result.is_error,
            },
        )
        if post.updated and isinstance(post.updated.get("content"), str):
            result = ToolExecutionResult(
                content=post.updated["content"],
                is_error=bool(post.updated.get("is_error", result.is_error)),
                infra_error=result.infra_error,
                duration_ms=result.duration_ms,
                replayed=result.replayed,
                meta=result.meta,
            )
            await self._emit(
                "harness.plugin",
                {
                    "step": state.step_index,
                    "plugin": "hook:tool.post",
                    "event": "tool.post",
                    "tool_name": call.name,
                    "action": "rewrote_result",
                },
            )
        elif post.message and not result.is_error:
            result = ToolExecutionResult(
                content=result.content + "\n\n[hook feedback] " + post.message,
                is_error=result.is_error,
                infra_error=result.infra_error,
                duration_ms=result.duration_ms,
                replayed=result.replayed,
                meta=result.meta,
            )
        return result

    async def _mark_waiting_approval(self, state: RunState) -> None:
        now = _utcnow()
        async with self.session_factory() as session:
            async with session.begin():
                await session.execute(
                    update(Run)
                    .where(Run.id == self.run_id)
                    .values(
                        status="waiting_approval",
                        heartbeat_at=now,
                        current_step=state.step_index,
                        total_prompt_tokens=state.prompt_tokens,
                        total_completion_tokens=state.completion_tokens,
                        total_tokens=state.total_tokens,
                        total_llm_latency_ms=state.total_llm_latency_ms,
                    )
                )

    async def _resume_pending_approval(self, state: RunState) -> bool:
        pending = state.pending_approval or {}
        calls = [ToolCall.from_dict(item) for item in (pending.get("tool_calls") or [])]
        gated_ids = [str(i) for i in (pending.get("gated_ids") or [])]
        if not calls:
            state.pending_approval = None
            return True
        async with self.session_factory() as session:
            rows = (
                await session.execute(
                    select(RunApproval).where(
                        RunApproval.run_id == self.run_id,
                        RunApproval.tool_call_id.in_(gated_ids) if gated_ids else False,
                    )
                )
            ).scalars().all()
        decisions, complete = self.approval_gate.decisions_from_rows(rows, gated_ids)
        if not complete:
            await self._emit(
                "approval.requested",
                {
                    "step": pending.get("step", state.step_index),
                    "tool_calls": [c.to_dict() for c in calls],
                    "message": "Waiting for operator approval",
                },
            )
            await self._mark_waiting_approval(state)
            return False
        resolved = [
            {
                "tool_call_id": cid,
                "tool_name": next((c.name for c in calls if c.id == cid), ""),
                "decision": decisions[cid]["decision"],
                "comment": decisions[cid]["comment"],
            }
            for cid in gated_ids
        ]
        await self._emit(
            "approval.resolved",
            {"step": pending.get("step", state.step_index), "decisions": resolved},
        )
        state.pending_approval = None
        await self._execute_tool_calls(state, calls, approval_decisions=decisions, skip_gate=True)
        state.step_index += 1
        await self._save_checkpoint(state)
        return True

    def _rejected_result(self, call: ToolCall, comment: str = "") -> ToolExecutionResult:
        return self.approval_gate.rejected_result(call, comment)

    async def _record_tool_execution(self, state: RunState, call: ToolCall, result: ToolExecutionResult) -> None:
        await self._emit(
            "tool.call",
            {
                "step": state.step_index,
                "tool_call_id": call.id,
                "tool_name": call.name,
                "arguments": call.arguments,
                "replayed": bool(self.replay_mode),
            },
        )
        await self._persist_snapshot(state, call, result)
        await self._emit(
            "tool.result",
            {
                "step": state.step_index,
                "tool_call_id": call.id,
                "tool_name": call.name,
                "content": _truncate(result.content, 5000),
                "is_error": result.is_error,
                "infra_error": result.infra_error,
                "duration_ms": result.duration_ms,
                "replayed": result.replayed,
            },
        )
        await self._publish_hook(
            "tool.after",
            {
                "step": state.step_index,
                "tool_call_id": call.id,
                "tool_name": call.name,
                "is_error": result.is_error,
                "duration_ms": result.duration_ms,
                "profile": self.harness.name,
            },
        )
        state.messages.append(Message_tool(call.id, call.name, result.content))

        if call.name != PLAN_TOOL_NAME:
            sig = self._signature(call)
            preview = json.dumps(call.arguments or {}, ensure_ascii=False)[:160]
            state.record_tool_call(sig, call.name, preview)

        args = call.arguments if isinstance(call.arguments, dict) else {}
        if call.name == "edit_file" and not result.is_error:
            state.record_file_change(
                str(args.get("path", "")),
                str(args.get("mode", "replace")),
                "edit applied successfully",
            )
        elif call.name == "run_command":
            exit_code = None
            try:
                parsed = json.loads(result.content)
                if isinstance(parsed, dict):
                    exit_code = parsed.get("exit_code")
            except Exception:
                pass
            state.record_command(str(args.get("command", "")), exit_code, "command executed")

        if result.infra_error:
            if self.breaker.record_failure():
                await self._emit(
                    "circuit_breaker.tripped",
                    {
                        "step": state.step_index,
                        "consecutive_failures": self.breaker.consecutive_failures,
                        "threshold": self.breaker.failure_threshold,
                        "last_error": _truncate(result.content, 400),
                    },
                )
                raise RunFailure(
                    "circuit_breaker",
                    f"tool circuit breaker opened after {self.breaker.consecutive_failures} consecutive infrastructure failures",
                )
        else:
            self.breaker.record_success()

    async def _execute_tool_calls(
        self,
        state: RunState,
        tool_calls: list[ToolCall],
        *,
        approval_decisions: dict[str, dict[str, str]] | None = None,
        skip_gate: bool = False,
    ) -> None:
        decisions = approval_decisions or {}
        i = 0
        total = len(tool_calls)
        while i < total:
            await self._check_cancel()
            call = tool_calls[i]

            if call.name == PLAN_TOOL_NAME and self.planning_enabled:
                outcome = self.harness.plan_tool.execute(state, call)
                if outcome.updated and outcome.event_payload:
                    await self._emit("plan.updated", outcome.event_payload)
                    await self._publish_hook("plan.updated", outcome.event_payload)
                await self._record_tool_execution(state, call, outcome.result)
                i += 1
                continue

            if call.name == MEMORY_TOOL_NAME and self.memory_tool is not None:
                args = call.arguments if isinstance(call.arguments, dict) else {}
                changed = False
                if self.replay_mode and str(args.get("command") or "") != "view":
                    result = ToolExecutionResult(
                        content=json.dumps({"ok": True, "message": "memory write skipped in replay"}),
                        duration_ms=0,
                    )
                else:
                    outcome = self.memory_tool.execute(call)
                    result = outcome.result
                    changed = outcome.changed
                await self._record_tool_execution(state, call, result)
                if changed:
                    await self._emit(
                        "memory.written",
                        {
                            "step": state.step_index,
                            "source": "memory_tool",
                            "scope": self.memory_scope,
                            "command": str(args.get("command") or ""),
                            "path": str(args.get("path") or ""),
                        },
                    )
                    await self._publish_hook(
                        "memory.updated",
                        {"step": state.step_index, "scope": self.memory_scope, "path": str(args.get("path") or "")},
                    )
                i += 1
                continue

            if call.name == SKILL_TOOL_NAME and self.skill_library is not None:
                if self.replay_mode:
                    result = ToolExecutionResult(
                        content=json.dumps({"ok": True, "message": "skill load skipped in replay"}),
                        duration_ms=0,
                    )
                else:
                    result = self.skill_library.execute(call)
                await self._record_tool_execution(state, call, result)
                i += 1
                continue

            if call.name == SPAWN_AGENT_TOOL_NAME and self.subagent_enabled:
                result = await self._run_subagent(state, call)
                await self._record_tool_execution(state, call, result)
                i += 1
                continue

            decision = self._evaluate_tool_policies(state, call)
            if decision is not None:
                await self._record_policy_block(state, call, decision)
                i += 1
                continue

            if not skip_gate and not self.replay_mode and self._requires_approval(call):
                raise RunFailure("approval_gate_error", f"tool '{call.name}' requires approval but was not gated")

            decision_info = decisions.get(call.id)
            if decision_info and decision_info.get("decision") == "rejected":
                result = self._rejected_result(call, str(decision_info.get("comment") or ""))
                await self._record_tool_execution(state, call, result)
                i += 1
                continue

            blocked, _sig, _preview, repeats = self._check_tool_loop(state, call)
            if blocked:
                state.loop_blocks += 1
                await self._emit(
                    "guard.tool_loop",
                    {
                        "step": state.step_index,
                        "tool_call_id": call.id,
                        "tool_name": call.name,
                        "arguments": call.arguments,
                        "repeat_count": repeats,
                        "loop_blocks": state.loop_blocks,
                        "blocked": True,
                    },
                )
                if state.loop_blocks >= self.harness.max_loop_blocks:
                    raise RunFailure(
                        "tool_loop",
                        f"repeated identical tool call '{call.name}' blocked {state.loop_blocks} times by loop guard",
                    )
                error_content = json.dumps(
                    {
                        "ok": False,
                        "error": (
                            f"loop guard: identical {call.name} call already repeated {repeats} times; "
                            "change your approach or arguments instead of retrying the same call"
                        ),
                        "error_type": "tool_loop",
                    },
                    ensure_ascii=False,
                )
                state.messages.append(Message_tool(call.id, call.name, error_content))
                await self._emit(
                    "tool.result",
                    {
                        "step": state.step_index,
                        "tool_call_id": call.id,
                        "tool_name": call.name,
                        "content": error_content,
                        "is_error": True,
                        "infra_error": False,
                        "duration_ms": 0,
                        "replayed": False,
                        "blocked_by_guard": True,
                    },
                )
                i += 1
                continue

            if self._can_parallel(call):
                batch: list[ToolCall] = [call]
                j = i + 1
                while j < total:
                    nxt = tool_calls[j]
                    if not self._can_parallel(nxt):
                        break
                    nxt_blocked, _, _, _ = self._check_tool_loop(state, nxt)
                    if nxt_blocked:
                        break
                    batch.append(nxt)
                    j += 1
                if len(batch) > 1:
                    results = await asyncio.gather(*(self._invoke_tool(state, c) for c in batch))
                else:
                    results = [await self._invoke_tool(state, call)]
                for c, res in zip(batch, results):
                    await self._record_tool_execution(state, c, res)
                i = j
                continue

            approved = bool(
                decision_info
                and decision_info.get("decision") == "approved"
                and self._requires_approval(call)
            )
            result = await self._invoke_tool(state, call, approved=approved)
            await self._record_tool_execution(state, call, result)
            i += 1

    async def _run_subagent(self, state: RunState, call: ToolCall) -> ToolExecutionResult:
        """Execute a spawn_agent call in an isolated child context."""
        started = time.perf_counter()
        if call.parse_error:
            return ToolExecutionResult(
                content=json.dumps({"ok": False, "error": call.parse_error, "error_type": "validation_error"}, ensure_ascii=False),
                is_error=True,
                duration_ms=0,
            )
        args = call.arguments if isinstance(call.arguments, dict) else {}
        task = str(args.get("task") or "").strip()
        if not task:
            return ToolExecutionResult(
                content=json.dumps({"ok": False, "error": "'task' is required", "error_type": "validation_error"}, ensure_ascii=False),
                is_error=True,
                duration_ms=0,
            )
        cfg = self.harness.subagent_cfg
        max_steps = int(args.get("max_steps") or cfg.get("max_steps", 4) or 4)
        read_only = [t for t in self.harness.allowed_tools if t in {"search_code", "read_file"}]
        if not read_only:
            read_only = ["search_code", "read_file"]

        def _account(response: ChatResponse) -> None:
            usage = response.usage
            prompt_tokens = int(usage.prompt_tokens or 0)
            completion_tokens = int(usage.completion_tokens or 0)
            state.prompt_tokens += prompt_tokens
            state.completion_tokens += completion_tokens
            state.total_tokens += int(usage.total_tokens or 0)
            state.llm_calls += 1
            # Sub-agent calls consume the same run budget: attribute cost with
            # the same per-million pricing so max_cost_usd covers delegation.
            state.cost_usd += (
                prompt_tokens / 1_000_000.0 * self.price_input_per_m
                + completion_tokens / 1_000_000.0 * self.price_output_per_m
            )

        runner = SubAgentRunner(
            provider=self.provider,
            model=self.model,
            tool_proxy=self.tool_proxy,
            read_only_tools=read_only,
            max_steps=max_steps,
            max_output_tokens=int(self.limits.get("max_output_tokens", 2048)),
            parent_step=state.step_index,
            on_usage=_account,
        )
        result = await runner.run(task, str(args.get("context") or ""), step_index=state.step_index)
        # Child calls can push the run past its token/cost budget between steps.
        self._enforce_limits(state, in_step=True)
        await self._emit(
            "subagent.finished",
            {
                "step": state.step_index,
                "tool_call_id": call.id,
                "task": task[:300],
                "steps": result.steps,
                "tokens": result.tokens,
                "ok": result.error is None,
                "summary_preview": (result.summary or "")[:400],
            },
        )
        return ToolExecutionResult(
            content=spawn_result_json(result),
            is_error=result.error is not None,
            duration_ms=int((time.perf_counter() - started) * 1000),
            meta={"subagent": True, "steps": result.steps},
        )

    async def _persist_snapshot(self, state: RunState, call: ToolCall, result: ToolExecutionResult) -> None:
        state.tool_snapshots_written += 1
        seq = state.tool_snapshots_written
        now = _utcnow()
        async with self.session_factory() as session:
            async with session.begin():
                await session.execute(
                    insert(ToolSnapshot).values(
                        run_id=self.run_id,
                        seq=seq,
                        step_index=state.step_index,
                        tool_call_id=call.id,
                        tool_name=call.name,
                        arguments=call.arguments if isinstance(call.arguments, dict) else {},
                        result={"content": result.content, "is_error": result.is_error},
                        duration_ms=result.duration_ms,
                        created_at=now,
                    )
                )

    async def _verify(self, state: RunState) -> dict[str, Any] | None:
        """Run hidden tests in a fresh sandbox; feedback is shaped by VerificationGate."""
        if not self.harness.verification_enabled or not self.test_command:
            return None
        await self._check_cancel()
        timeout = int(self.ver.get("timeout_seconds", 120))
        recorded = None
        if self.replay_mode and self._verification_cursor < len(self.replay_verifications):
            recorded = self.replay_verifications[self._verification_cursor]
            self._verification_cursor += 1
        attempt = state.verification_failures + 1
        try:
            data = await self.tool_proxy.verify(
                self.test_command, timeout, state.step_index, recorded=recorded
            )
        except ToolValidationError as exc:
            raise RunFailure("sandbox_error", f"verification infrastructure error: {exc}") from exc

        outcome = self.verification_gate.build(
            data, attempt=attempt, replayed=bool(data.get("replayed", False))
        )
        verification = outcome.verification
        state.last_verification = {**verification, "output": _truncate(verification["output"], 4000)}
        if not outcome.passed:
            state.verification_failures += 1
        if outcome.tampered:
            # Protected harness files were modified by the agent; they are
            # restored from baseline before tests run, and this is recorded so
            # the settlement can point out attempted reward hacking.
            await self._emit(
                "harness.policy_blocked",
                self.verification_gate.tampered_trace(state.step_index, outcome.tampered, self.harness.name),
            )
        await self._emit("verification.result", self.verification_gate.result_trace(outcome, state.step_index))
        await self._publish_hook(
            "verification.finished",
            self.verification_gate.finished_hook(outcome, state.step_index, self.harness.name),
        )
        return verification


class _WaitApproval(Exception):
    """Internal control-flow signal: run paused waiting for operator approval."""


class _RunSucceeded(Exception):
    """Internal control-flow signal used to exit the loop after finalization."""

    def __init__(self) -> None:
        super().__init__("run succeeded")
        self.reason = "succeeded"
        self.message = "run succeeded"
        self.detail = {}


# --------------------------------------------------------------------------
# Small constructors importing Message lazily to keep import list tidy.


def Message_system(content: str) -> Any:
    from ..providers.base import Message

    return Message(role="system", content=content)


def Message_user(content: str) -> Any:
    from ..providers.base import Message

    return Message(role="user", content=content)


def Message_tool(tool_call_id: str, name: str, content: str) -> Any:
    from ..providers.base import Message

    return Message(role="tool", tool_call_id=tool_call_id, name=name, content=content)


def Message_from_response(response: ChatResponse) -> Any:
    from ..providers.base import Message

    return Message(
        role="assistant",
        content=response.content or "",
        tool_calls=list(response.tool_calls),
        reasoning_content=response.reasoning_content,
    )


def _summarize_verification(verification: dict[str, Any] | None) -> dict[str, Any] | None:
    if not verification:
        return None
    return {
        "command": verification.get("command"),
        "passed": verification.get("passed"),
        "exit_code": verification.get("exit_code"),
        "attempt": verification.get("attempt"),
        "duration_ms": verification.get("duration_ms"),
        "output": _truncate(str(verification.get("output") or ""), 2000),
        "tampered_protected": list(verification.get("tampered_protected") or []),
    }
