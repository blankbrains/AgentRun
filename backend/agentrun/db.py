from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from .config import get_settings
from .models import Base

logger = logging.getLogger(__name__)

_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        settings = get_settings()
        _engine = create_async_engine(
            settings.database_url,
            pool_pre_ping=True,
            pool_size=10,
            max_overflow=20,
        )
    return _engine


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    global _sessionmaker
    if _sessionmaker is None:
        _sessionmaker = async_sessionmaker(get_engine(), expire_on_commit=False)
    return _sessionmaker


async def wait_for_db(retries: int = 30, delay: float = 1.0) -> None:
    engine = get_engine()
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            async with engine.connect() as conn:
                await conn.exec_driver_sql("SELECT 1")
            return
        except Exception as exc:  # pragma: no cover - depends on external services
            last_error = exc
            logger.warning("database not ready (%s/%s): %s", attempt + 1, retries, exc)
            await asyncio.sleep(delay)
    raise RuntimeError(f"database is not reachable: {last_error}")


async def init_db() -> None:
    """Create schema if missing. Serialized with a PostgreSQL advisory lock so
    API, worker and trace-consumer can start concurrently without racing."""
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.exec_driver_sql("SELECT pg_advisory_xact_lock(424242424)")
        await conn.run_sync(Base.metadata.create_all)
        await _apply_light_migrations(conn)


async def _apply_light_migrations(conn) -> None:
    """Idempotent additive migrations for existing deployments (create_all never
    alters existing tables)."""
    statements = [
        "ALTER TABLE run_approvals ADD COLUMN IF NOT EXISTS actor VARCHAR(128) NOT NULL DEFAULT 'anonymous'",
        "ALTER TABLE run_approvals ADD COLUMN IF NOT EXISTS risk VARCHAR(16) NOT NULL DEFAULT 'medium'",
        "ALTER TABLE runs ADD COLUMN IF NOT EXISTS created_by VARCHAR(128) NOT NULL DEFAULT 'anonymous'",
        "ALTER TABLE runs ADD COLUMN IF NOT EXISTS project_id VARCHAR(64) NOT NULL DEFAULT 'default'",
        "ALTER TABLE custom_tasks ADD COLUMN IF NOT EXISTS project_id VARCHAR(64) NOT NULL DEFAULT 'default'",
        "ALTER TABLE memories ADD COLUMN IF NOT EXISTS project_id VARCHAR(64) NOT NULL DEFAULT 'default'",
    ]
    for sql in statements:
        try:
            await conn.exec_driver_sql(sql)
        except Exception as exc:  # noqa: BLE001
            logger.warning("light migration skipped (%s): %s", sql, exc)


async def dispose_engine() -> None:
    global _engine, _sessionmaker
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _sessionmaker = None
