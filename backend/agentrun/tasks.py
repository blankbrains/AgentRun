"""Task ingress helpers: benchmark tasks + business supplied custom tasks.

Internal-platform adaptation: besides filesystem benchmarks, callers can
register tasks through the API (inline files, git repository, server-side
directory, or an empty workspace) and choose prompt / test command / profile.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .benchmarks import task_meta as benchmark_task_meta
from .config import Settings
from .models import CustomTask
from .runtime_config import normalize_run_config

logger = logging.getLogger(__name__)

TASK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
MAX_WORKSPACE_FILES = 500
MAX_FILE_CHARS = 500_000
MAX_TOTAL_CHARS = 5_000_000


class TaskWorkspaceError(Exception):
    pass


def valid_task_id(task_id: str) -> bool:
    return bool(task_id and TASK_ID_RE.match(task_id) and ".." not in task_id)


def safe_rel_path(raw: Any) -> str:
    if not isinstance(raw, str):
        raise TaskWorkspaceError("file path must be a string")
    value = raw.strip().replace("\\", "/")
    if not value or value.startswith("/") or "\x00" in value:
        raise TaskWorkspaceError(f"invalid relative path: {raw!r}")
    parts = [p for p in value.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise TaskWorkspaceError(f"path must stay inside the workspace: {raw!r}")
    return "/".join(parts)


def _strip_symlinks(root: Path) -> None:
    for base, dirs, files in os.walk(root, topdown=True, followlinks=False):
        base_path = Path(base)
        for name in list(dirs) + list(files):
            candidate = base_path / name
            if candidate.is_symlink():
                candidate.unlink()
                if name in dirs:
                    dirs.remove(name)


def _copy_tree(src: Path, dst: Path) -> None:
    for item in src.rglob("*"):
        if item.is_symlink():
            continue
        rel = item.relative_to(src)
        target = dst / rel
        if item.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif item.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)


def materialize_workspace(workspace: Path, spec: dict[str, Any] | None, settings: Settings) -> None:
    """Create the run workspace from a declarative workspace spec."""
    spec = spec if isinstance(spec, dict) else {"type": "empty"}
    kind = str(spec.get("type") or "empty").lower()
    if workspace.exists():
        shutil.rmtree(workspace)
    workspace.mkdir(parents=True, exist_ok=True)

    if kind == "empty":
        return

    if kind == "files":
        files = spec.get("files") or []
        if not isinstance(files, list) or len(files) > MAX_WORKSPACE_FILES:
            raise TaskWorkspaceError(f"workspace.files must be a list of at most {MAX_WORKSPACE_FILES} files")
        total = 0
        for item in files:
            if not isinstance(item, dict):
                raise TaskWorkspaceError("each workspace file must be an object with path/content")
            rel = safe_rel_path(item.get("path"))
            content = item.get("content", "")
            if not isinstance(content, str):
                raise TaskWorkspaceError(f"content for {rel} must be a string")
            if len(content) > MAX_FILE_CHARS:
                raise TaskWorkspaceError(f"file {rel} is too large (max {MAX_FILE_CHARS} chars)")
            total += len(content)
            if total > MAX_TOTAL_CHARS:
                raise TaskWorkspaceError("workspace total content is too large")
            target = workspace / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        return

    if kind == "local_dir":
        base = (settings.data_path / "custom_sources").resolve()
        base.mkdir(parents=True, exist_ok=True)
        raw = str(spec.get("path") or "")
        source = (base / raw).resolve()
        try:
            source.relative_to(base)
        except ValueError as exc:
            raise TaskWorkspaceError("workspace.path must stay under data/custom_sources") from exc
        if not source.is_dir():
            raise TaskWorkspaceError(f"custom source directory not found: {raw}")
        _copy_tree(source, workspace)
        return

    if kind == "git":
        url = str(spec.get("url") or "").strip()
        _check_git_workspace(url, settings)
        ref = str(spec.get("ref") or "").strip()
        cmd = ["git", "clone", "--depth", "1", "--no-recurse-submodules"]
        if ref:
            cmd += ["--branch", ref]
        cmd += [url, str(workspace)]
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1"}
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180, env=env)
        except FileNotFoundError as exc:
            raise TaskWorkspaceError("git binary is not available in the worker image") from exc
        except subprocess.TimeoutExpired as exc:
            raise TaskWorkspaceError("git clone timed out after 180s") from exc
        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout or "")[-500:]
            raise TaskWorkspaceError(f"git clone failed: {tail}")
        # A cloned repo may contain symlinks: never keep links that point outside
        # the workspace (host-side tools refuse them, but a clean workspace is
        # simpler to reason about).
        _strip_symlinks(workspace)
        return

    raise TaskWorkspaceError(f"unsupported workspace.type '{kind}'")


_GIT_REF_RE = re.compile(r"^[A-Za-z0-9._/-]{1,200}$")


def _check_git_workspace(url: str, settings: Settings | None = None) -> None:
    """Validate a git workspace URL / ref against the clone policy."""
    settings = settings or _settings_safe()
    allow_file = bool(getattr(settings, "allow_local_git_clone", False))
    if re.match(r"^file://", url):
        if not allow_file:
            raise TaskWorkspaceError(
                "workspace.url: file:// clones are disabled on this server (set AGENTRUN_ALLOW_LOCAL_GIT_CLONE=true to enable)"
            )
        return
    if not re.match(r"^(https?://|ssh://|git@[A-Za-z0-9._-]+:)", url):
        raise TaskWorkspaceError("workspace.url must be an http(s), ssh or git@ URL")
    # An ssh URL must look like a real remote (git@host:owner/repo or ssh://host/path).
    if url.startswith("git@") and ":" not in url:
        raise TaskWorkspaceError("workspace.url: malformed git@ URL")


def _settings_safe() -> Settings:
    try:
        from .config import get_settings

        return get_settings()
    except Exception:  # pragma: no cover - config must never break validation
        return Settings(_env_file=None)


def validate_workspace_spec(spec: dict[str, Any] | None) -> str:
    """Validate a declarative workspace spec without touching the filesystem.

    Returns the normalized workspace kind. Raises TaskWorkspaceError on bad input.
    """
    if spec is None:
        return "empty"
    if not isinstance(spec, dict):
        raise TaskWorkspaceError("workspace must be an object")
    kind = str(spec.get("type") or "empty").lower()
    if kind == "empty":
        return kind
    if kind == "files":
        files = spec.get("files") or []
        if not isinstance(files, list) or len(files) > MAX_WORKSPACE_FILES:
            raise TaskWorkspaceError(f"workspace.files must be a list of at most {MAX_WORKSPACE_FILES} files")
        total = 0
        for item in files:
            if not isinstance(item, dict):
                raise TaskWorkspaceError("each workspace file must be an object with path/content")
            rel = safe_rel_path(item.get("path"))
            content = item.get("content", "")
            if not isinstance(content, str):
                raise TaskWorkspaceError(f"content for {rel} must be a string")
            if len(content) > MAX_FILE_CHARS:
                raise TaskWorkspaceError(f"file {rel} is too large (max {MAX_FILE_CHARS} chars)")
            total += len(content)
            if total > MAX_TOTAL_CHARS:
                raise TaskWorkspaceError("workspace total content is too large")
        return kind
    if kind == "local_dir":
        raw = str(spec.get("path") or "")
        if not raw or ".." in Path(raw).parts or raw.startswith(("/", "\\")):
            raise TaskWorkspaceError("workspace.path must be a relative directory under data/custom_sources")
        return kind
    if kind == "git":
        url = str(spec.get("url") or "").strip()
        _check_git_workspace(url)
        ref = spec.get("ref")
        if ref is not None and (not isinstance(ref, str) or not _GIT_REF_RE.match(ref.strip())):
            raise TaskWorkspaceError("workspace.ref must match ^[A-Za-z0-9._/-]{1,200}$")
        return kind
    raise TaskWorkspaceError(f"unsupported workspace.type '{kind}'")


def prepare_run_workspace(run_dir: Path, task_id: str, meta: dict[str, Any], settings: Settings) -> Path:
    """Create ``runs/<id>/workspace`` from the task definition (idempotent).

    Benchmark tasks copy ``benchmarks/tasks/<id>/repo``; custom tasks are
    materialized from their declarative ``workspace`` spec and a trusted
    baseline snapshot is kept at ``runs/<id>/base`` so diffs / verification
    restoration work the same way as for benchmarks.
    """
    workspace = run_dir / "workspace"
    if workspace.exists():
        return workspace
    run_dir.mkdir(parents=True, exist_ok=True)
    spec = meta.get("workspace")
    if isinstance(spec, dict):
        materialize_workspace(workspace, spec, settings)
        base = run_dir / "base"
        if base.exists():
            shutil.rmtree(base)
        base.mkdir(parents=True, exist_ok=True)
        _copy_tree(workspace, base)
        logger.info("materialized custom workspace for task %s at %s", task_id, workspace)
        return workspace
    source = settings.benchmarks_path / "tasks" / task_id / "repo"
    if not source.is_dir():
        raise TaskWorkspaceError(f"benchmark repo not found for task {task_id}")
    shutil.copytree(source, workspace)
    logger.info("prepared benchmark workspace for task %s at %s", task_id, workspace)
    return workspace


def custom_task_definition(raw_id: str, inline: dict[str, Any]) -> dict[str, Any]:
    """Normalize an inline task payload into the stored custom-task fields."""
    kind = validate_workspace_spec(inline.get("workspace"))
    workspace = dict(inline.get("workspace") or {})
    workspace["type"] = kind
    return {
        "title": str(inline.get("title") or raw_id)[:255],
        "category": str(inline.get("category") or "custom")[:64],
        "issue": str(inline.get("issue") or ""),
        "test_command": str(inline.get("test_command") or "").strip(),
        "workspace": workspace,
        "config": normalize_run_config(inline.get("config")),
    }


def same_custom_task_definition(existing: dict[str, Any], definition: dict[str, Any]) -> bool:
    """Whether an existing custom task meta matches a normalized definition.

    ``existing`` is a task meta dict (as produced by :func:`custom_task_meta`).
    Exact matches stay idempotent; any field difference means a different task.
    """
    return all(existing.get(key) == definition.get(key) for key in definition)


def custom_task_meta(row: CustomTask) -> dict[str, Any]:
    return {
        "id": row.id,
        "title": row.title or row.id,
        "category": row.category or "custom",
        "difficulty": "custom",
        "issue": row.issue or "",
        "test_command": row.test_command or "",
        "tags": ["custom"],
        "timeout_seconds": 120,
        "workspace": dict(row.workspace or {}),
        "task_type": "custom",
        "created_by": row.created_by or "",
        "config": dict(row.config or {}),
    }


def custom_task_public(meta: dict[str, Any]) -> dict[str, Any]:
    workspace = meta.get("workspace") or {}
    return {
        "id": meta["id"],
        "title": meta.get("title", meta["id"]),
        "category": meta.get("category", "custom"),
        "difficulty": "custom",
        "issue": meta.get("issue", ""),
        "test_command": meta.get("test_command", ""),
        "tags": meta.get("tags", ["custom"]),
        "source": "custom",
        "workspace_type": workspace.get("type", "empty"),
        "has_verification": bool(meta.get("test_command")),
    }


async def load_task_meta(
    session_factory: async_sessionmaker[AsyncSession],
    task_id: str,
    settings: Settings,
) -> dict[str, Any] | None:
    """Resolve a task id against benchmark tasks first, then custom tasks."""
    meta = benchmark_task_meta(task_id, settings)
    if meta is not None:
        return meta
    if not valid_task_id(task_id):
        return None
    async with session_factory() as session:
        row = (
            await session.execute(select(CustomTask).where(CustomTask.id == task_id))
        ).scalar_one_or_none()
    if row is None:
        return None
    return custom_task_meta(row)
