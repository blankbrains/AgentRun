"""Progressive-disclosure skills: on-demand domain instruction packs.

Mirrors Claude Code / Codex "skills" (and Anthropic's agent-skills idea): a
workspace can ship small markdown instruction packs under::

    .agentrun/skills/<name>/SKILL.md
    .agentrun/skills/<name>/reference.md   (optional extra files)
    skills/<name>/SKILL.md                 (also accepted at the repo root)

Only a **compact index** (name + one-line description) is injected into the
system prompt so the model knows what exists. The full instructions are loaded
only when the model calls the built-in ``skill`` tool with the skill name
(progressive disclosure: the context cost is paid only when the skill is used).

Safety: symlinks / path traversal / oversized files are rejected, the number of
skills and the loaded body size are bounded, and only ``.md`` files inside a
skill directory are readable.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..engine.tools import SKILL_TOOL_NAME, ToolExecutionResult
from ..providers.base import ToolCall

SKILL_DIRS: tuple[str, ...] = (".agentrun/skills", "skills")
SKILL_FILENAME = "SKILL.md"
MAX_SKILLS = 50
MAX_SKILL_FILE_CHARS = 40_000
MAX_LOADED_CHARS = 16_000
MAX_EXTRA_FILES = 20

_FRONT_MATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?", re.S)


@dataclass
class SkillInfo:
    name: str
    description: str
    path: str  # relative to workspace
    files: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "description": self.description, "path": self.path, "files": list(self.files)}


def _safe_read(path: Path, workspace: Path, max_chars: int = MAX_SKILL_FILE_CHARS) -> str:
    try:
        if path.is_symlink() or not path.is_file():
            return ""
        resolved = path.resolve()
        resolved.relative_to(workspace.resolve())
        if path.stat().st_size > max_chars * 4:
            return ""
        text = path.read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return ""
    return text[:max_chars]


def _parse_front_matter(text: str) -> tuple[dict[str, str], str]:
    """Parse a tiny ``--- key: value ---`` header (no YAML dependency needed)."""
    meta: dict[str, str] = {}
    match = _FRONT_MATTER_RE.match(text or "")
    if not match:
        return meta, text or ""
    for line in match.group(1).splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        meta[key.strip().lower()] = value.strip().strip("'\"")
    return meta, text[match.end() :]


def _first_heading_or_line(body: str) -> str:
    for line in (body or "").splitlines():
        stripped = line.strip().lstrip("#").strip()
        if stripped:
            return stripped[:160]
    return ""


class SkillLibrary:
    """Index + loader for workspace skills (read-only, host side)."""

    def __init__(self, workspace: Path, *, max_skills: int = MAX_SKILLS):
        self.workspace = workspace
        self.max_skills = max_skills
        self._skills: dict[str, SkillInfo] = {}
        self._indexed = False

    def refresh(self) -> "SkillLibrary":
        self._skills = {}
        self._indexed = True
        if not self.workspace.is_dir():
            return self
        for rel_dir in SKILL_DIRS:
            root = self.workspace / rel_dir
            try:
                if root.is_symlink() or not root.is_dir():
                    continue
            except OSError:
                continue
            for entry in sorted(root.iterdir()):
                if len(self._skills) >= self.max_skills:
                    return self
                try:
                    if entry.is_symlink() or not entry.is_dir():
                        continue
                except OSError:
                    continue
                skill_md = entry / SKILL_FILENAME
                text = _safe_read(skill_md, self.workspace)
                if not text:
                    continue
                meta, body = _parse_front_matter(text)
                name = (meta.get("name") or entry.name).strip()[:80]
                if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", name):
                    continue
                if name in self._skills:
                    continue
                description = (meta.get("description") or _first_heading_or_line(body)).strip()[:240]
                extra: list[str] = []
                try:
                    for candidate in sorted(entry.iterdir()):
                        if len(extra) >= MAX_EXTRA_FILES:
                            break
                        if candidate.name == SKILL_FILENAME or candidate.suffix.lower() != ".md":
                            continue
                        if candidate.is_symlink() or not candidate.is_file():
                            continue
                        extra.append(candidate.name)
                except OSError:
                    pass
                self._skills[name] = SkillInfo(
                    name=name,
                    description=description,
                    path=f"{rel_dir}/{entry.name}/{SKILL_FILENAME}",
                    files=extra,
                )
        return self

    @property
    def skills(self) -> dict[str, SkillInfo]:
        if not self._indexed:
            self.refresh()
        return self._skills

    def __bool__(self) -> bool:
        return bool(self.skills)

    def prompt_index(self, max_chars: int = 1200) -> str:
        """Compact index injected into the system prompt (name + description only)."""
        skills = self.skills
        if not skills:
            return ""
        lines = [
            "[Skills - progressive-disclosure instruction packs. Only the index is shown; "
            "call the `skill` tool with a name to load its full instructions before doing that kind of work]"
        ]
        for info in skills.values():
            desc = " ".join(info.description.split())[:160]
            lines.append(f"- {info.name}: {desc}")
        text = "\n".join(lines)
        if len(text) > max_chars:
            text = text[: max_chars - 24] + "\n...[skills index truncated]"
        return text

    def load(self, name: str, resource: str | None = None) -> tuple[str | None, str | None]:
        """Return ``(text, error)`` for a skill (or one of its extra .md files)."""
        info = self.skills.get(name)
        if info is None:
            available = ", ".join(sorted(self.skills)) or "(none)"
            return None, f"unknown skill '{name}'; available skills: {available}"
        skill_dir = (self.workspace / info.path).parent
        filename = SKILL_FILENAME
        if resource:
            cleaned = str(resource).strip().replace("\\", "/")
            if not cleaned.endswith(".md") or "/" in cleaned or ".." in cleaned:
                return None, "resource must be a plain .md file name inside the skill directory"
            filename = cleaned
        target = skill_dir / filename
        if not target.is_file():
            files = ", ".join([SKILL_FILENAME, *info.files])
            return None, f"resource '{filename}' not found; files: {files}"
        text = _safe_read(target, self.workspace)
        if not text:
            return None, f"skill file '{filename}' is unreadable or too large"
        if len(text) > MAX_LOADED_CHARS:
            text = text[: MAX_LOADED_CHARS - 40] + "\n...[skill truncated]..."
        header = f"[Skill: {info.name} — {filename}]"
        return f"{header}\n{text}", None

    def execute(self, call: ToolCall) -> ToolExecutionResult:
        """Execute the built-in ``skill`` tool call."""
        started = time.perf_counter()
        if call.parse_error:
            return self._error(call.parse_error, started)
        args = call.arguments if isinstance(call.arguments, dict) else {}
        name = str(args.get("name") or "").strip()
        if not name:
            return self._error("'name' is required", started)
        resource = args.get("resource")
        text, error = self.load(name, str(resource) if resource else None)
        if error is not None or text is None:
            return self._error(error or "skill load failed", started)
        return ToolExecutionResult(
            content=text,
            is_error=False,
            duration_ms=int((time.perf_counter() - started) * 1000),
            meta={"skill": name, "resource": resource or SKILL_FILENAME},
        )

    @staticmethod
    def _error(message: str, started: float) -> ToolExecutionResult:
        return ToolExecutionResult(
            content=json.dumps({"ok": False, "error": message, "error_type": "skill_error"}, ensure_ascii=False),
            is_error=True,
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
