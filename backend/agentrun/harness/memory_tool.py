"""Model-driven long-term memory tool (Anthropic ``memory`` tool pattern).

Unlike the offline ``MemoryStore`` consolidation that runs after a run ends,
this built-in tool lets the model *actively* inspect and update durable notes
during a run:

    view / create / str_replace / insert / delete   on  /memories/...

Files are stored under ``<data_dir>/memory/<scope>/`` (one directory per
memory scope), so notes survive across runs without ever entering the sandbox
workspace or the code diff. All paths are virtualized under ``/memories`` and
path traversal / symlink escapes are rejected.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..engine.tools import MEMORY_TOOL_NAME, ToolExecutionResult
from ..providers.base import ToolCall

_VIRTUAL_ROOT = "/memories"
_SCOPE_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def scope_directory_name(scope: str) -> str:
    value = _SCOPE_RE.sub("_", str(scope or "global")).strip("_")
    return value[:120] or "global"


def memory_root_for(data_path: Path, scope: str) -> Path:
    return data_path / "memory" / scope_directory_name(scope)


@dataclass
class MemoryToolOutcome:
    result: ToolExecutionResult
    changed: bool = False
    event_payload: dict[str, Any] | None = None


class MemoryTool:
    """File-backed ``/memories`` virtual filesystem executed inside the harness."""

    name = MEMORY_TOOL_NAME
    max_file_chars = 20_000
    max_files = 100

    def __init__(self, root: Path, scope: str):
        self.root = root
        self.scope = scope

    # ------------------------------------------------------------ path guard

    def _resolve(self, raw_path: Any, *, allow_root: bool = False) -> tuple[Path | None, str | None]:
        if not isinstance(raw_path, str) or not raw_path.strip():
            return None, "'path' is required (virtual path under /memories)"
        value = raw_path.strip().replace("\\", "/")
        if value != _VIRTUAL_ROOT and not value.startswith(_VIRTUAL_ROOT + "/"):
            return None, f"path must stay under {_VIRTUAL_ROOT}"
        rel = value[len(_VIRTUAL_ROOT) :].strip("/")
        parts = [p for p in rel.split("/") if p and p != "."]
        if any(p == ".." for p in parts):
            return None, "path must not contain '..'"
        if not parts:
            if not allow_root:
                return None, "path must point to a file under /memories"
            self.root.mkdir(parents=True, exist_ok=True)
            return self.root, None
        target = self.root.joinpath(*parts)
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            probe = self.root
            for part in parts:
                probe = probe / part
                if probe.is_symlink():
                    return None, "symlinks are not allowed inside /memories"
            resolved_root = self.root.resolve()
            target.resolve().relative_to(resolved_root)
        except (ValueError, OSError):
            return None, "path escapes /memories"
        return target, None

    def _list_files(self) -> list[Path]:
        if not self.root.is_dir():
            return []
        files: list[Path] = []
        for path in sorted(self.root.rglob("*")):
            if path.is_symlink() or not path.is_file():
                continue
            files.append(path)
            if len(files) >= self.max_files:
                break
        return files

    def directory_index(self, max_entries: int = 30, max_chars: int = 800) -> str:
        """Compact listing injected into the prompt so the model knows what exists."""
        files = self._list_files()
        if not files:
            return ""
        lines: list[str] = []
        for path in files[:max_entries]:
            rel = path.relative_to(self.root).as_posix()
            try:
                size = path.stat().st_size
            except OSError:
                continue
            lines.append(f"- /memories/{rel} ({size} chars)")
        extra = f"\n- ... (+{len(files) - max_entries} more)" if len(files) > max_entries else ""
        text = "\n".join(lines) + extra
        if len(text) > max_chars:
            text = text[: max_chars - 20] + "\n...[truncated]"
        return text

    # --------------------------------------------------------------- execute

    def execute(self, call: ToolCall) -> MemoryToolOutcome:
        started = time.perf_counter()
        error: str | None = call.parse_error
        args = call.arguments if isinstance(call.arguments, dict) else {}
        command = str(args.get("command") or "")
        changed = False

        def fail(message: str) -> MemoryToolOutcome:
            return MemoryToolOutcome(
                result=ToolExecutionResult(
                    content=json.dumps(
                        {"ok": False, "error": message, "error_type": "memory_error"},
                        ensure_ascii=False,
                    ),
                    is_error=True,
                    duration_ms=int((time.perf_counter() - started) * 1000),
                )
            )

        if error:
            return fail(error)
        if command not in ("view", "create", "str_replace", "insert", "delete"):
            return fail("'command' must be one of view, create, str_replace, insert, delete")

        target, path_error = self._resolve(args.get("path"), allow_root=(command == "view"))
        if path_error is not None or target is None:
            return fail(path_error or "invalid path")

        if command == "view":
            if target == self.root:
                files = self._list_files()
                if not files:
                    content = "Directory /memories is empty."
                else:
                    rows = [
                        f"/memories/{p.relative_to(self.root).as_posix()} ({p.stat().st_size} bytes)"
                        for p in files
                    ]
                    content = "Files under /memories:\n" + "\n".join(rows)
                return self._ok(content, started, changed=False)
            if not target.is_file():
                return fail(f"file not found: {args.get('path')}")
            try:
                text = target.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                return fail(f"read failed: {exc}")
            lines = text.splitlines()
            numbered = "\n".join(f"{idx:4d} | {line}" for idx, line in enumerate(lines, start=1))
            header = f"/memories/{target.relative_to(self.root).as_posix()} ({len(lines)} lines)"
            return self._ok(header + ("\n" + numbered if numbered else ""), started, changed=False)

        if command == "create":
            if target.exists() and target.is_file():
                return fail(f"file already exists: {args.get('path')}")
            if len(self._list_files()) >= self.max_files:
                return fail("memory file limit reached; delete or consolidate notes first")
            text = args.get("file_text")
            if not isinstance(text, str):
                return fail("'file_text' is required for create")
            if len(text) > self.max_file_chars:
                return fail(f"file_text too large (max {self.max_file_chars} chars)")
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding="utf-8")
            except OSError as exc:
                return fail(f"write failed: {exc}")
            changed = True
            return self._ok(f"created {args.get('path')} ({len(text)} chars)", started, changed)

        if not target.is_file():
            return fail(f"file not found: {args.get('path')}")

        if command == "str_replace":
            old_str = args.get("old_str")
            new_str = args.get("new_str")
            if not isinstance(old_str, str) or old_str == "":
                return fail("'old_str' must be a non-empty string")
            if not isinstance(new_str, str):
                return fail("'new_str' must be a string")
            try:
                content = target.read_text(encoding="utf-8")
            except OSError as exc:
                return fail(f"read failed: {exc}")
            occurrences = content.count(old_str)
            if occurrences == 0:
                return fail("old_str was not found; view the file and copy exact text")
            if occurrences > 1:
                return fail(f"old_str occurs {occurrences} times; provide more context")
            updated = content.replace(old_str, new_str, 1)
            if len(updated) > self.max_file_chars:
                return fail("resulting file too large")
            try:
                target.write_text(updated, encoding="utf-8")
            except OSError as exc:
                return fail(f"write failed: {exc}")
            changed = True
            return self._ok(f"replaced 1 occurrence in {args.get('path')}", started, changed)

        if command == "insert":
            new_str = args.get("new_str")
            if not isinstance(new_str, str):
                return fail("'new_str' is required for insert")
            try:
                insert_line = int(args.get("insert_line", 0))
            except (TypeError, ValueError):
                return fail("'insert_line' must be an integer")
            try:
                lines = target.read_text(encoding="utf-8").splitlines(keepends=True)
            except OSError as exc:
                return fail(f"read failed: {exc}")
            if insert_line < 0 or insert_line > len(lines):
                return fail(f"insert_line must be between 0 and {len(lines)}")
            addition = new_str if new_str.endswith("\n") else new_str + "\n"
            lines.insert(insert_line, addition)
            updated = "".join(lines)
            if len(updated) > self.max_file_chars:
                return fail("resulting file too large")
            try:
                target.write_text(updated, encoding="utf-8")
            except OSError as exc:
                return fail(f"write failed: {exc}")
            changed = True
            return self._ok(f"inserted after line {insert_line} in {args.get('path')}", started, changed)

        if command == "delete":
            try:
                target.unlink()
            except OSError as exc:
                return fail(f"delete failed: {exc}")
            changed = True
            return self._ok(f"deleted {args.get('path')}", started, changed)

        return fail("unhandled memory command")

    def _ok(self, message: str, started: float, changed: bool) -> MemoryToolOutcome:
        content = json.dumps({"ok": True, "message": message}, ensure_ascii=False)
        return MemoryToolOutcome(
            result=ToolExecutionResult(
                content=content,
                duration_ms=int((time.perf_counter() - started) * 1000),
            ),
            changed=changed,
            event_payload={"command": "memory", "message": message, "scope": self.scope} if changed else None,
        )
