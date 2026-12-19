from __future__ import annotations

import difflib
from pathlib import Path

from .config import Settings

_SKIP_DIRS = {"__pycache__", ".pytest_cache", ".git", ".venv"}


def compute_workspace_diff(
    settings: Settings, run_id: str, task_id: str | None, max_chars: int = 12000
) -> str:
    """Return a unified diff between the original task repo and the run workspace."""
    if not task_id:
        return ""
    source = settings.benchmarks_path / "tasks" / task_id / "repo"
    workspace = settings.data_path / "runs" / run_id / "workspace"
    if not source.is_dir() or not workspace.is_dir():
        return ""
    rels: set[str] = set()
    for base in (source, workspace):
        for path in base.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(base)
            if any(part in _SKIP_DIRS for part in rel.parts):
                continue
            rels.add(rel.as_posix())
    chunks: list[str] = []
    for rel in sorted(rels):
        src_file = source / rel
        ws_file = workspace / rel
        try:
            old = src_file.read_text(encoding="utf-8") if src_file.is_file() else ""
            new = ws_file.read_text(encoding="utf-8") if ws_file.is_file() else ""
        except (UnicodeDecodeError, OSError):
            continue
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
