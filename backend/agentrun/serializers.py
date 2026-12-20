from __future__ import annotations

from datetime import datetime
from typing import Any


def iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.isoformat()


def run_to_dict(run: Any, *, include_config: bool = True) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": str(run.id),
        "task_id": run.task_id,
        "task_title": run.task_title,
        "task_type": run.task_type,
        "project_id": run.project_id,
        "provider": run.provider,
        "model": run.model,
        "status": run.status,
        "current_step": run.current_step,
        "failure_reason": run.failure_reason,
        "error": run.error,
        "total_prompt_tokens": run.total_prompt_tokens,
        "total_completion_tokens": run.total_completion_tokens,
        "total_tokens": run.total_tokens,
        "total_llm_latency_ms": run.total_llm_latency_ms,
        "duration_ms": run.duration_ms,
        "verification_passed": run.verification_passed,
        "resume_count": run.resume_count,
        "replay_of_run_id": str(run.replay_of_run_id) if run.replay_of_run_id else None,
        "replay_mode": run.replay_mode,
        "cancel_requested_at": iso(run.cancel_requested_at),
        "created_at": iso(run.created_at),
        "started_at": iso(run.started_at),
        "finished_at": iso(run.finished_at),
        "heartbeat_at": iso(run.heartbeat_at),
        "result": run.result,
        "prompt": run.prompt,
        "created_by": run.created_by,
    }
    if include_config:
        data["config"] = run.config
    return data


def run_compact(run: Any) -> dict[str, Any]:
    return {
        "id": str(run.id),
        "task_id": run.task_id,
        "task_title": run.task_title,
        "project_id": run.project_id,
        "provider": run.provider,
        "model": run.model,
        "status": run.status,
        "current_step": run.current_step,
        "failure_reason": run.failure_reason,
        "total_tokens": run.total_tokens,
        "total_prompt_tokens": run.total_prompt_tokens,
        "total_completion_tokens": run.total_completion_tokens,
        "duration_ms": run.duration_ms,
        "verification_passed": run.verification_passed,
        "created_at": iso(run.created_at),
        "started_at": iso(run.started_at),
        "finished_at": iso(run.finished_at),
        "replay_of_run_id": str(run.replay_of_run_id) if run.replay_of_run_id else None,
        "replay_mode": run.replay_mode,
        "resume_count": run.resume_count,
        "created_by": run.created_by,
    }


def trace_event_to_dict(event: Any) -> dict[str, Any]:
    return {
        "id": event.id,
        "event_id": str(event.event_id),
        "run_id": str(event.run_id),
        "seq": event.seq,
        "type": event.event_type,
        "payload": event.payload,
        "ts": iso(event.created_at),
    }


def token_ledger_to_dict(row: Any) -> dict[str, Any]:
    return {
        "id": row.id,
        "run_id": str(row.run_id),
        "step": row.step_index,
        "provider": row.provider,
        "model": row.model,
        "prompt_tokens": row.prompt_tokens,
        "completion_tokens": row.completion_tokens,
        "total_tokens": row.total_tokens,
        "latency_ms": row.latency_ms,
        "created_at": iso(row.created_at),
    }


def judgement_to_dict(row: Any) -> dict[str, Any]:
    return {
        "id": row.id,
        "run_id": str(row.run_id),
        "layer": row.layer,
        "judge_provider": row.judge_provider,
        "judge_model": row.judge_model,
        "score": row.score,
        "dimensions": row.dimensions,
        "comment": row.comment,
        "raw": row.raw,
        "created_at": iso(row.created_at),
    }


def checkpoint_summary(row: Any) -> dict[str, Any]:
    from .engine.checkpoint import message_count

    state = row.state or {}
    tokens = state.get("tokens") if isinstance(state.get("tokens"), dict) else {}
    return {
        "id": row.id,
        "step_index": row.step_index,
        "created_at": iso(row.created_at),
        "messages": message_count(state),
        "incremental": "messages" not in state and isinstance(state.get("_messages_ref"), dict),
        "total_tokens": state.get("total_tokens", tokens.get("total_tokens", 0)),
        "modified_files": state.get("modified_files", []),
        "last_verification_passed": (state.get("last_verification") or {}).get("passed")
        if isinstance(state.get("last_verification"), dict)
        else None,
    }
