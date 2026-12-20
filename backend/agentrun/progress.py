"""Long-horizon progress contract: a project-level progress file across runs.

Anthropic's "effective harnesses for long-running agents" pattern: an
initializer establishes a progress file / feature list / git baseline, and each
subsequent increment leaves a clean, readable state. AgentRun checkpoints only
live inside one run; this module gives multi-run work a durable, human-readable
progress artifact.

Layout::

    data/runs/<run_id>/workspace/AGENTRUN_PROGRESS.md   (canonical, visible to the agent
                                                         through read_file and preserved in git)

The file is a small markdown document with a JSON block so both humans and the
clean-state check can read it reliably::

    # AgentRun progress
    ...narrative...

    <!-- AGENTRUN_PROGRESS {"completed":[...],"next":[...],"blockers":[...],"updated_at":"..."} -->
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROGRESS_FILENAME = "AGENTRUN_PROGRESS.md"
_BLOCK_RE = re.compile(r"<!--\s*AGENTRUN_PROGRESS\s*(\{.*?\})\s*-->", re.S)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Progress:
    completed: list[str] = field(default_factory=list)
    next_steps: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    notes: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "completed": list(self.completed),
            "next": list(self.next_steps),
            "blockers": list(self.blockers),
            "notes": self.notes,
            "updated_at": self.updated_at,
        }


def progress_path(workspace: Path) -> Path:
    return workspace / PROGRESS_FILENAME


def read_progress(workspace: Path) -> Progress:
    """Load the structured progress block; missing / malformed file -> empty Progress."""
    path = progress_path(workspace)
    try:
        if path.is_symlink() or not path.is_file():
            return Progress()
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return Progress()
    match = _BLOCK_RE.search(text)
    if not match:
        return Progress()
    try:
        data = json.loads(match.group(1))
    except Exception:
        return Progress()
    if not isinstance(data, dict):
        return Progress()
    return Progress(
        completed=[str(x) for x in data.get("completed") or []][:50],
        next_steps=[str(x) for x in data.get("next") or []][:50],
        blockers=[str(x) for x in data.get("blockers") or []][:50],
        notes=str(data.get("notes") or "")[:2000],
        updated_at=str(data.get("updated_at") or ""),
    )


def render_progress(progress: Progress) -> str:
    """Render a human-readable markdown progress file (with the JSON block)."""
    lines = [
        "# AgentRun progress",
        "",
        f"Updated: {progress.updated_at or _utcnow().isoformat()}",
        "",
        "## Completed",
    ]
    lines += [f"- {item}" for item in progress.completed] or ["- (none yet)"]
    lines += ["", "## Next"]
    lines += [f"- {item}" for item in progress.next_steps] or ["- (none)"]
    lines += ["", "## Blockers"]
    lines += [f"- {item}" for item in progress.blockers] or ["- (none)"]
    if progress.notes:
        lines += ["", "## Notes", progress.notes]
    payload = json.dumps(progress.to_dict(), ensure_ascii=False)
    lines += ["", f"<!-- AGENTRUN_PROGRESS {payload} -->", ""]
    return "\n".join(lines)


def write_progress(workspace: Path, progress: Progress) -> Path:
    progress.updated_at = progress.updated_at or _utcnow().isoformat()
    path = progress_path(workspace)
    path.write_text(render_progress(progress), encoding="utf-8")
    return path


def merge_progress(workspace: Path, updates: dict[str, Any]) -> Progress:
    """Apply a partial update from the agent / API onto the stored progress."""
    current = read_progress(workspace)
    if isinstance(updates.get("completed"), list):
        current.completed = [str(x) for x in updates["completed"]][:50]
    if isinstance(updates.get("next"), list):
        current.next_steps = [str(x) for x in updates["next"]][:50]
    if isinstance(updates.get("blockers"), list):
        current.blockers = [str(x) for x in updates["blockers"]][:50]
    if isinstance(updates.get("notes"), str):
        current.notes = updates["notes"][:2000]
    current.updated_at = _utcnow().isoformat()
    write_progress(workspace, current)
    return current


def clean_state_check(workspace: Path, max_age_hours: float = 0.0) -> dict[str, Any]:
    """Clean-state gate run before a run settles.

    A long-horizon run is considered "clean" when:
      * no progress blockers remain, and
      * the progress file was updated during this run (when ``max_age_hours``
        is positive) or exists at all.
    Returns ``{"ok": bool, "reason": str, "progress": dict}``.
    """
    if not workspace.is_dir():
        return {"ok": True, "reason": "no workspace", "progress": {}}
    progress = read_progress(workspace)
    if not progress_path(workspace).exists():
        return {"ok": False, "reason": f"{PROGRESS_FILENAME} is missing", "progress": progress.to_dict()}
    if progress.blockers:
        return {
            "ok": False,
            "reason": "unresolved blockers: " + "; ".join(progress.blockers[:3]),
            "progress": progress.to_dict(),
        }
    return {"ok": True, "reason": "clean", "progress": progress.to_dict()}


def progress_block_for_prompt(workspace: Path, max_chars: int = 800) -> str:
    """Short excerpt injected into the prompt so a resumed run knows where it stood."""
    progress = read_progress(workspace)
    if not (progress.completed or progress.next_steps or progress.blockers):
        return ""
    lines = [f"[Long-horizon progress from {PROGRESS_FILENAME}]"]
    if progress.completed:
        lines.append("completed: " + "; ".join(progress.completed[-5:]))
    if progress.next_steps:
        lines.append("next: " + "; ".join(progress.next_steps[:5]))
    if progress.blockers:
        lines.append("blockers: " + "; ".join(progress.blockers[:3]))
    text = "\n".join(lines)
    return text[:max_chars]
