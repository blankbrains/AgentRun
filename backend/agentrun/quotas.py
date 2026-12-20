"""Project-level quotas: concurrency, hourly run rate and monthly cost.

An internal platform usually serves several business teams; a runaway team
must not exhaust the worker pool or the LLM budget. Quotas are evaluated when
runs or experiments are created (before enqueueing), using the same project
namespace as runs / tasks / memories (``project_id``).

Limits come from a per-project ``project_quotas`` row when present, otherwise
from the server defaults in ``Settings``. A value of 0 (or None) disables that
particular check.

The checks are intentionally best-effort under concurrency (no distributed
lock): the goal is fair-share protection, not an exact billing ledger.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Float, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import Settings
from .models import ProjectQuota, Run

ACTIVE_STATUSES = ("queued", "running", "waiting_approval")


class QuotaExceeded(Exception):
    """Raised when a project would exceed one of its configured quotas."""

    def __init__(self, project_id: str, dimension: str, limit: Any, current: Any, message: str = ""):
        self.project_id = project_id
        self.dimension = dimension
        self.limit = limit
        self.current = current
        detail = message or f"project '{project_id}' exceeded {dimension} quota ({current} >= {limit})"
        super().__init__(detail)


@dataclass
class ProjectQuotaLimits:
    project_id: str
    max_concurrent_runs: int = 0
    max_runs_per_hour: int = 0
    monthly_cost_usd: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "max_concurrent_runs": self.max_concurrent_runs,
            "max_runs_per_hour": self.max_runs_per_hour,
            "monthly_cost_usd": self.monthly_cost_usd,
        }


async def resolve_limits(
    session: AsyncSession, settings: Settings, project_id: str
) -> ProjectQuotaLimits:
    """Effective quota for a project: override row > server defaults."""
    limits = ProjectQuotaLimits(
        project_id=project_id,
        max_concurrent_runs=max(0, int(getattr(settings, "project_max_concurrent_runs", 0) or 0)),
        max_runs_per_hour=max(0, int(getattr(settings, "project_max_runs_per_hour", 0) or 0)),
        monthly_cost_usd=max(0.0, float(getattr(settings, "project_monthly_cost_usd", 0.0) or 0.0)),
    )
    row = (
        await session.execute(select(ProjectQuota).where(ProjectQuota.project_id == project_id))
    ).scalar_one_or_none()
    if row is not None:
        if row.max_concurrent_runs is not None:
            limits.max_concurrent_runs = max(0, int(row.max_concurrent_runs))
        if row.max_runs_per_hour is not None:
            limits.max_runs_per_hour = max(0, int(row.max_runs_per_hour))
        if row.monthly_cost_usd is not None:
            limits.monthly_cost_usd = max(0.0, float(row.monthly_cost_usd))
    return limits


async def usage_snapshot(
    session: AsyncSession, project_id: str, now: datetime | None = None
) -> dict[str, Any]:
    """Current consumption for a project: active runs, last-hour runs, month cost."""
    now = now or datetime.now(timezone.utc)
    hour_ago = now - timedelta(hours=1)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    active = (
        await session.execute(
            select(func.count())
            .select_from(Run)
            .where(Run.project_id == project_id, Run.status.in_(ACTIVE_STATUSES))
        )
    ).scalar_one()
    last_hour = (
        await session.execute(
            select(func.count())
            .select_from(Run)
            .where(Run.project_id == project_id, Run.created_at >= hour_ago)
        )
    ).scalar_one()
    month_cost = (
        await session.execute(
            select(func.coalesce(func.sum(func.cast(Run.result["cost_usd"].astext, Float)), 0.0)).where(
                Run.project_id == project_id,
                Run.created_at >= month_start,
            )
        )
    ).scalar_one()
    return {
        "active_runs": int(active or 0),
        "runs_last_hour": int(last_hour or 0),
        "month_cost_usd": round(float(month_cost or 0.0), 6),
    }


def evaluate_quota(
    limits: ProjectQuotaLimits,
    usage: dict[str, Any],
    pending_runs: int = 1,
) -> None:
    """Pure quota decision: raise ``QuotaExceeded`` when a limit would be crossed."""
    project_id = limits.project_id
    if limits.max_concurrent_runs > 0:
        projected = int(usage.get("active_runs", 0)) + pending_runs
        if projected > limits.max_concurrent_runs:
            raise QuotaExceeded(
                project_id,
                "max_concurrent_runs",
                limits.max_concurrent_runs,
                projected,
                f"project '{project_id}' concurrent run quota exceeded "
                f"(active={usage.get('active_runs', 0)}, adding={pending_runs}, "
                f"limit={limits.max_concurrent_runs})",
            )
    if limits.max_runs_per_hour > 0:
        projected = int(usage.get("runs_last_hour", 0)) + pending_runs
        if projected > limits.max_runs_per_hour:
            raise QuotaExceeded(
                project_id,
                "max_runs_per_hour",
                limits.max_runs_per_hour,
                projected,
                f"project '{project_id}' hourly run quota exceeded "
                f"(last_hour={usage.get('runs_last_hour', 0)}, adding={pending_runs}, "
                f"limit={limits.max_runs_per_hour})",
            )
    month_cost = float(usage.get("month_cost_usd", 0.0) or 0.0)
    if limits.monthly_cost_usd > 0 and month_cost >= limits.monthly_cost_usd:
        raise QuotaExceeded(
            project_id,
            "monthly_cost_usd",
            limits.monthly_cost_usd,
            month_cost,
            f"project '{project_id}' monthly cost quota exceeded "
            f"(${month_cost:.4f} >= ${limits.monthly_cost_usd:.4f})",
        )


async def check_quota(
    session: AsyncSession,
    settings: Settings,
    project_id: str,
    *,
    pending_runs: int = 1,
    now: datetime | None = None,
) -> ProjectQuotaLimits:
    """Raise ``QuotaExceeded`` if adding ``pending_runs`` would break a quota.

    ``pending_runs`` lets an experiment pre-check the whole batch (each item
    becomes a run) instead of only its first item.
    """
    limits = await resolve_limits(session, settings, project_id)
    usage = await usage_snapshot(session, project_id, now)
    evaluate_quota(limits, usage, pending_runs=pending_runs)
    return limits
