from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .config import Settings, get_settings
from .models import BenchmarkTask

logger = logging.getLogger(__name__)
_TASK_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def tasks_root(settings: Settings | None = None) -> Path:
    return (settings or get_settings()).benchmarks_path / "tasks"


def task_meta(task_id: str, settings: Settings | None = None) -> dict[str, Any] | None:
    if not task_id or not _TASK_ID_RE.match(task_id) or ".." in task_id:
        return None
    path = tasks_root(settings) / task_id / "meta.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("invalid task meta %s: %s", path, exc)
        return None


def _repo_files_count(task_id: str, settings: Settings) -> int:
    repo = tasks_root(settings) / task_id / "repo"
    if not repo.is_dir():
        return 0
    return sum(1 for p in repo.rglob("*") if p.is_file())


def list_task_metas(settings: Settings | None = None) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    root = tasks_root(settings)
    if not root.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for folder in sorted(root.iterdir()):
        if not folder.is_dir():
            continue
        meta = task_meta(folder.name, settings)
        if meta:
            meta["repo_files"] = _repo_files_count(folder.name, settings)
            items.append(meta)
    return items


def task_public(meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": meta["id"],
        "title": meta.get("title", meta["id"]),
        "category": meta.get("category", "general"),
        "difficulty": meta.get("difficulty", "easy"),
        "issue": meta.get("issue", ""),
        "test_command": meta.get("test_command", "pytest -q"),
        "tags": meta.get("tags", []),
        "timeout_seconds": meta.get("timeout_seconds", 120),
        "repo_files": meta.get("repo_files", 0),
        "fail_to_pass_count": len(meta.get("fail_to_pass") or []),
    }


async def seed_benchmark_tasks(
    session_factory: async_sessionmaker[AsyncSession], settings: Settings | None = None
) -> int:
    settings = settings or get_settings()
    metas = list_task_metas(settings)
    if not metas:
        logger.warning("no benchmark tasks found under %s", tasks_root(settings))
        return 0
    async with session_factory() as session:
        async with session.begin():
            for meta in metas:
                stmt = pg_insert(BenchmarkTask).values(
                    id=meta["id"],
                    title=meta.get("title", meta["id"]),
                    category=meta.get("category", "general"),
                    difficulty=meta.get("difficulty", "easy"),
                    issue=meta.get("issue", ""),
                    test_command=meta.get("test_command", "pytest -q"),
                    tags=meta.get("tags", []),
                    timeout_seconds=int(meta.get("timeout_seconds", 120)),
                    repo_files=int(meta.get("repo_files", 0)),
                )
                stmt = stmt.on_conflict_do_update(
                    index_elements=["id"],
                    set_={
                        "title": stmt.excluded.title,
                        "category": stmt.excluded.category,
                        "difficulty": stmt.excluded.difficulty,
                        "issue": stmt.excluded.issue,
                        "test_command": stmt.excluded.test_command,
                        "tags": stmt.excluded.tags,
                        "timeout_seconds": stmt.excluded.timeout_seconds,
                        "repo_files": stmt.excluded.repo_files,
                    },
                )
                await session.execute(stmt)
    logger.info("seeded %s benchmark tasks", len(metas))
    return len(metas)
