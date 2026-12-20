from __future__ import annotations

import re
from typing import Any

from ..serializers import run_to_dict, trace_event_to_dict  # noqa: F401  (used by callers)


def build_experiment_summary(exp: Any, items: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(items)
    completed_statuses = {"succeeded", "failed", "cancelled"}
    completed = [i for i in items if i["status"] in completed_statuses]
    finished = [i for i in items if i["status"] in ("succeeded", "failed", "cancelled")]
    passed = [i for i in items if i.get("passed") is True]
    tokens = [i["total_tokens"] for i in finished if i.get("total_tokens") is not None]
    durations = [i["duration_ms"] for i in finished if i.get("duration_ms") is not None]
    failure_breakdown: dict[str, int] = {}
    for item in items:
        if item["status"] in completed_statuses and not item.get("passed"):
            reason = item.get("failure_reason") or "unknown"
            failure_breakdown[reason] = failure_breakdown.get(reason, 0) + 1
    judges = [i["judge_score"] for i in items if i.get("judge_score") is not None]
    return {
        "total": total,
        "completed": len(completed),
        "passed": len(passed),
        "pass_rate": round(len(passed) / total, 4) if total else 0.0,
        "pass_rate_completed": round(len(passed) / len(completed), 4) if completed else 0.0,
        "avg_tokens": round(sum(tokens) / len(tokens), 1) if tokens else 0.0,
        "total_tokens": int(sum(tokens)) if tokens else 0,
        "avg_duration_ms": round(sum(durations) / len(durations), 1) if durations else 0.0,
        "avg_judge_score": round(sum(judges) / len(judges), 2) if judges else None,
        "judged": len(judges),
        "failure_breakdown": failure_breakdown,
        "status": "completed" if total and len(completed) == total else ("running" if total else "empty"),
        "progress": round(len(completed) / total, 4) if total else 0.0,
    }


def compare_summaries(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    def delta(x: float | None, y: float | None) -> float | None:
        if x is None or y is None:
            return None
        return round(y - x, 4)

    a_tokens = a.get("avg_tokens") or 0
    b_tokens = b.get("avg_tokens") or 0
    token_pct = round((b_tokens - a_tokens) / a_tokens * 100, 2) if a_tokens else None
    return {
        "pass_rate_delta": delta(a.get("pass_rate"), b.get("pass_rate")),
        "pass_rate_completed_delta": delta(a.get("pass_rate_completed"), b.get("pass_rate_completed")),
        "avg_tokens_delta": round(b_tokens - a_tokens, 1),
        "avg_tokens_delta_pct": token_pct,
        "avg_duration_ms_delta": round(
            (b.get("avg_duration_ms") or 0) - (a.get("avg_duration_ms") or 0), 1
        ),
        "avg_judge_score_delta": delta(a.get("avg_judge_score"), b.get("avg_judge_score")),
    }


def experiment_report(exp: Any, items: list[dict[str, Any]]) -> dict[str, Any]:
    summary = build_experiment_summary(exp, items)
    return {
        "id": str(exp.id),
        "project_id": getattr(exp, "project_id", "default"),
        "name": exp.name,
        "description": exp.description,
        "provider": exp.provider,
        "model": exp.model,
        "config": exp.config,
        "created_at": exp.created_at.isoformat() if exp.created_at else None,
        "summary": summary,
        "items": sorted(items, key=lambda x: x["task_id"]),
        "failure_breakdown": summary["failure_breakdown"],
    }


_SAFE_KEY = re.compile(r"^[a-zA-Z0-9_./:-]+$")
