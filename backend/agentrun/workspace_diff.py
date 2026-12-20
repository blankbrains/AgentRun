from __future__ import annotations

import difflib
from pathlib import Path

from .config import Settings

_SKIP_DIRS = {
    "__pycache__",
    ".pytest_cache",
    ".git",
    ".venv",
    "venv",
    "node_modules",
    ".mypy_cache",
    ".ruff_cache",
}


def _collect_files(base: Path) -> set[str]:
    rels: set[str] = set()
    for path in base.rglob("*"):
        if path.is_symlink():
            # Never follow workspace symlinks on the host: they may point at
            # files outside the workspace (sandbox escape / data leak).
            continue
        if not path.is_file():
            continue
        rel = path.relative_to(base)
        if any(part in _SKIP_DIRS for part in rel.parts):
            continue
        rels.add(rel.as_posix())
    return rels


def _safe_read(base: Path, rel: str) -> str:
    target = base / rel
    try:
        if target.is_symlink() or not target.is_file():
            return ""
        resolved = target.resolve()
        resolved.relative_to(base.resolve())
        return target.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError, ValueError):
        return ""


def compute_workspace_diff(
    settings: Settings,
    run_id: str,
    task_id: str | None,
    max_chars: int = 12000,
    baseline_dir: Path | None = None,
) -> str:
    """Return a unified diff between the trusted baseline and the run workspace.

    Baseline resolution order:
      1. explicit ``baseline_dir``
      2. ``data/runs/<run_id>/base`` (snapshot created for custom/adhoc tasks)
      3. ``benchmarks/tasks/<task_id>/repo`` (built-in benchmark tasks)
    """
    workspace = settings.data_path / "runs" / run_id / "workspace"
    source = baseline_dir
    if source is None:
        candidate = settings.data_path / "runs" / run_id / "base"
        if candidate.is_dir():
            source = candidate
        elif task_id:
            source = settings.benchmarks_path / "tasks" / task_id / "repo"
    if source is None or not source.is_dir() or not workspace.is_dir():
        return ""
    if source.resolve() == workspace.resolve():
        return ""
    rels = _collect_files(source) | _collect_files(workspace)
    chunks: list[str] = []
    for rel in sorted(rels):
        if (workspace / rel).is_symlink() or (source / rel).is_symlink():
            continue
        old = _safe_read(source, rel)
        new = _safe_read(workspace, rel)
        if old == new:
            continue
        diff = difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile=f"a/{rel}",
            tofile=f"b/{rel}",
        )
        chunks.append("".join(diff))
    text = "".join(chunks)
    if len(text) > max_chars:
        text = text[: max_chars - 120] + f"\n...[diff truncated, {len(text) - max_chars + 120} chars omitted]..."
    return text
