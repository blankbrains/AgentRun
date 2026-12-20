"""Data retention: bounded cleanup of old runs / traces / checkpoints / memories.

Without retention the trace_events / token_ledger / checkpoints / tool_snapshots
tables grow without bound. ``cleanup_expired`` deletes runs older than the
configured window (cascading to their children) and deactivates stale memory
entries. It is invoked by the worker reconciler periodically; each batch is
bounded so it never holds long locks.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .db import utcnow
from .models import Memory, Run, TraceEvent

logger = logging.getLogger(__name__)


async def cleanup_expired(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    trace_days: int = 30,
    run_days: int = 90,
    memory_days: int = 0,
    batch_size: int = 500,
) -> dict[str, int]:
    """Delete expired rows; returns counts per table. 0 days disables that rule."""
    now = utcnow()
    deleted = {"runs": 0, "trace_events": 0, "memories": 0, "memories_expired": 0}
    if run_days > 0:
        cutoff = now - timedelta(days=run_days)
        async with session_factory() as session:
            rows = (
                await session.execute(
                    select(Run.id).where(Run.finished_at.is_not(None), Run.finished_at < cutoff).limit(batch_size)
                )
            ).scalars().all()
            if rows:
                await session.execute(delete(Run).where(Run.id.in_(list(rows))))
                await session.commit()
                deleted["runs"] = len(rows)
    if trace_days > 0:
        cutoff = now - timedelta(days=trace_days)
        async with session_factory() as session:
            rows = (
                await session.execute(
                    select(TraceEvent.id).where(TraceEvent.created_at < cutoff).limit(batch_size)
                )
            ).scalars().all()
            if rows:
                await session.execute(delete(TraceEvent).where(TraceEvent.id.in_(list(rows))))
                await session.commit()
                deleted["trace_events"] = len(rows)
    if memory_days > 0:
        cutoff = now - timedelta(days=memory_days)
        async with session_factory() as session:
            rows = (
                await session.execute(
                    select(Memory.id)
                    .where(Memory.active.is_(True), Memory.created_at < cutoff)
                    .limit(batch_size)
                )
            ).scalars().all()
            if rows:
                from sqlalchemy import update

                await session.execute(update(Memory).where(Memory.id.in_(list(rows))).values(active=False))
                await session.commit()
                deleted["memories"] = len(rows)
    # TTL-expired memories (memory.ttl_days) are deactivated independently of
    # the age-based retention window above.
    try:
        from .memory import expire_memories

        deleted["memories_expired"] = await expire_memories(session_factory)
    except Exception:  # noqa: BLE001 - TTL sweep must not break retention
        logger.debug("memory TTL sweep failed", exc_info=True)
    return deleted


def retention_config(settings: Any) -> dict[str, int]:
    return {
        "trace_days": int(getattr(settings, "retention_trace_days", 0) or 0),
        "run_days": int(getattr(settings, "retention_run_days", 0) or 0),
        "memory_days": int(getattr(settings, "retention_memory_days", 0) or 0),
    }
