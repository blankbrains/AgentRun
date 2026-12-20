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
    """Create/upgrade the schema.

    Prefers the Alembic migration chain (``alembic upgrade head``) so deployed
    databases receive additive migrations deterministically; falls back to
    ``create_all`` + light migrations when alembic is not installed or the
    migration script directory is missing. Serialized with a PostgreSQL
    advisory lock so API, worker and trace-consumer can start concurrently.
    """
    if await _try_alembic_upgrade():
        # Databases bootstrapped by an earlier release may already be stamped
        # at the alembic head while still missing additive columns/tables
        # introduced later; the light migrations are idempotent (IF NOT EXISTS
        # / create_all checkfirst) so running them is always safe.
        engine = get_engine()
        async with engine.begin() as conn:
            await conn.exec_driver_sql("SELECT pg_advisory_xact_lock(424242424)")
            await conn.run_sync(Base.metadata.create_all)
            await _apply_light_migrations(conn)
        return
    engine = get_engine()
    async with engine.begin() as conn:
        await conn.exec_driver_sql("SELECT pg_advisory_xact_lock(424242424)")
        await conn.run_sync(Base.metadata.create_all)
        await _apply_light_migrations(conn)


def _migrations_dir():
    from pathlib import Path

    here = Path(__file__).resolve().parent
    for candidate in (here.parent / "migrations", Path.cwd() / "migrations", Path.cwd() / "backend" / "migrations"):
        if (candidate / "env.py").exists():
            return candidate
    return None


async def _try_alembic_upgrade() -> bool:
    """Run ``alembic upgrade head`` in a worker thread; False means fall back."""
    try:
        from alembic import command
        from alembic.config import Config
    except Exception:  # noqa: BLE001 - alembic is optional at runtime
        logger.info("alembic not installed; using create_all for schema setup")
        return False
    migrations = _migrations_dir()
    if migrations is None:
        logger.info("migrations directory not found; using create_all for schema setup")
        return False
    try:
        cfg = Config()
        cfg.set_main_option("script_location", str(migrations))
        cfg.set_main_option("prepend_sys_path", str(migrations.parent))
        await asyncio.to_thread(command.upgrade, cfg, "head")
        logger.info("schema upgraded via alembic (%s)", migrations)
        return True
    except Exception as exc:  # noqa: BLE001 - never block startup on migration tooling
        logger.warning("alembic upgrade failed (%s); falling back to create_all", exc)
        return False


async def _apply_light_migrations(conn) -> None:
    """Idempotent additive migrations for existing deployments (create_all never
    alters existing tables)."""
    statements = [
        "ALTER TABLE run_approvals ADD COLUMN IF NOT EXISTS actor VARCHAR(128) NOT NULL DEFAULT 'anonymous'",
        "ALTER TABLE run_approvals ADD COLUMN IF NOT EXISTS risk VARCHAR(16) NOT NULL DEFAULT 'medium'",
        "ALTER TABLE run_approvals ADD COLUMN IF NOT EXISTS actor_role VARCHAR(32) NOT NULL DEFAULT ''",
        "ALTER TABLE runs ADD COLUMN IF NOT EXISTS created_by VARCHAR(128) NOT NULL DEFAULT 'anonymous'",
        "ALTER TABLE runs ADD COLUMN IF NOT EXISTS project_id VARCHAR(64) NOT NULL DEFAULT 'default'",
        "ALTER TABLE custom_tasks ADD COLUMN IF NOT EXISTS project_id VARCHAR(64) NOT NULL DEFAULT 'default'",
        "ALTER TABLE memories ADD COLUMN IF NOT EXISTS project_id VARCHAR(64) NOT NULL DEFAULT 'default'",
        "ALTER TABLE experiments ADD COLUMN IF NOT EXISTS project_id VARCHAR(64) NOT NULL DEFAULT 'default'",
        "ALTER TABLE memories ADD COLUMN IF NOT EXISTS expires_at TIMESTAMP WITH TIME ZONE",
        "ALTER TABLE memories ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP WITH TIME ZONE",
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
