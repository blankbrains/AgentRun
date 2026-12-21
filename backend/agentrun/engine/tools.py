from __future__ import annotations

import asyncio
import copy
import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

from ..mcp_client import MCPClient

logger = logging.getLogger(__name__)

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search_code",
            "description": "Search text or a regular expression in files under the workspace. Returns file:line:content matches.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Text or regex pattern to search for."},
                    "path": {"type": "string", "description": "Relative directory or file to search, default '.'."},
                    "max_results": {"type": "integer", "description": "Maximum number of matches, 1-100.", "default": 30},
                },
                "required": ["pattern"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a text file in the workspace with line numbers.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative file path inside /workspace."},
                    "start_line": {"type": "integer", "description": "1-based start line (optional)."},
                    "end_line": {"type": "integer", "description": "1-based inclusive end line (optional)."},
                },
                "required": ["path"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Edit a file in the workspace. mode=replace replaces old_str with new_str (old_str must occur exactly once unless replace_all=true); mode=create writes new_str as a new file; mode=append appends new_str.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative file path inside /workspace."},
                    "mode": {"type": "string", "enum": ["replace", "create", "append"], "default": "replace"},
                    "old_str": {"type": "string", "description": "Exact text to replace (required for mode=replace)."},
                    "new_str": {"type": "string", "description": "Replacement text or content to write."},
                    "replace_all": {"type": "boolean", "default": False},
                },
                "required": ["path", "new_str"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "Run a shell command inside the isolated sandbox (no network) and return exit code and output. Use for tests or quick Python checks.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Shell command, e.g. 'pytest -q tests_public' or 'python -c \"...\"'."},
                    "cwd": {"type": "string", "description": "Relative working directory, default '.'."},
                    "timeout_seconds": {"type": "integer", "description": "Timeout in seconds.", "default": 30},
                },
                "required": ["command"],
                "additionalProperties": False,
            },
        },
    },
]

EXPOSED_TOOL_NAMES = {"search_code", "read_file", "edit_file", "run_command"}
READ_ONLY_TOOLS = {"search_code", "read_file"}
PLAN_TOOL_NAME = "update_plan"
MEMORY_TOOL_NAME = "memory"
SKILL_TOOL_NAME = "skill"

SKILL_TOOL_DEFINITION: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": SKILL_TOOL_NAME,
        "description": (
            "Load the full instructions of a workspace skill (progressive disclosure). "
            "The system prompt lists available skill names and one-line descriptions; "
            "call this tool with the skill name before doing that kind of work. "
            "Optional `resource` loads an extra .md file shipped with the skill."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Skill name from the skills index."},
                "resource": {
                    "type": "string",
                    "description": "Optional extra .md file name inside the skill directory.",
                },
            },
            "required": ["name"],
            "additionalProperties": False,
        },
    },
}

MEMORY_TOOL_DEFINITION: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": MEMORY_TOOL_NAME,
        "description": (
            "Read and write durable notes stored outside the context window under "
            "/memories (persist across runs of the same scope). Commands: "
            "view (list directory when path is /memories, otherwise read a file), "
            "create (write a new file), str_replace (replace old_str with new_str once), "
            "insert (insert text after a 1-based line, 0 = at very top), delete."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "command": {
                    "type": "string",
                    "enum": ["view", "create", "str_replace", "insert", "delete"],
                },
                "path": {
                    "type": "string",
                    "description": "Absolute virtual path under /memories, e.g. /memories/notes.md.",
                },
                "file_text": {"type": "string", "description": "Content for create."},
                "old_str": {"type": "string", "description": "Exact text to replace for str_replace."},
                "new_str": {"type": "string", "description": "Replacement text for str_replace / insert."},
                "insert_line": {
                    "type": "integer",
                    "description": "1-based line after which to insert (0 inserts at the top).",
                },
            },
            "required": ["command"],
            "additionalProperties": False,
        },
    },
}

PLAN_TOOL_DEFINITION: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": PLAN_TOOL_NAME,
        "description": (
            "Create or update the visible task plan (todo list). Call it before multi-step work, "
            "and keep step statuses current (pending / in_progress / done)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "steps": {
                    "type": "array",
                    "description": "Ordered plan steps (1-20).",
                    "items": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string", "description": "Short step description."},
                            "status": {
                                "type": "string",
                                "enum": ["pending", "in_progress", "done"],
                            },
                        },
                        "required": ["title", "status"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["steps"],
            "additionalProperties": False,
        },
    },
}

# A dangerous command name only counts when it appears in *command position*:
# at the start of the command or right after a shell separator / whitespace /
# quote (so nested `sh -c 'docker ps'` is still caught). A plain ``\bword\b``
# mis-matched substrings inside quoted literals and identifiers
# (e.g. ``word_count('a\tb\nc')`` matched ``nc``; ``python -c`` also contains
# ``nc``), which escalated legitimate read-only test commands to manual
# approval and stalled runs.
_CMD_START = r"(?:^|[;&|(`'\"]\s*|\s)"


def _cmd(name: str) -> str:
    return _CMD_START + name + r"\b"


_DENY_COMMAND_PATTERNS = [
    _cmd(r"sudo"),
    _cmd(r"su"),
    _cmd(r"mount"),
    _cmd(r"umount"),
    _cmd(r"chroot"),
    _cmd(r"mkfs"),
    _cmd(r"reboot"),
    _cmd(r"shutdown"),
    _cmd(r"poweroff"),
    _cmd(r"curl"),
    _cmd(r"wget"),
    _cmd(r"nc"),
    _cmd(r"ncat"),
    _cmd(r"netcat"),
    _cmd(r"ssh"),
    _cmd(r"scp"),
    _cmd(r"ftp"),
    _cmd(r"telnet"),
    _cmd(r"docker"),
    _cmd(r"podman"),
    _cmd(r"kubectl"),
    _cmd(r"git") + r"\s+(push|fetch|pull|clone|remote)\b",
    _cmd(r"pip3?") + r"\s+install\b",
    _cmd(r"apt(-get)?") + r"\s+install\b",
    _CMD_START + r"rm\s+-[a-zA-Z]*r[a-zA-Z]*f?\s+/(\s|$)",
    r"/etc/shadow",
    r"/proc/sys",
    _cmd(r"dd") + r"\s+if=",
]
_DENY_COMMAND_RE = re.compile("|".join(_DENY_COMMAND_PATTERNS))
DENY_COMMAND_REGEX = _DENY_COMMAND_RE.pattern


class ToolValidationError(Exception):
    pass


@dataclass
class ToolExecutionResult:
    content: str
    is_error: bool = False
    infra_error: bool = False
    duration_ms: int = 0
    replayed: bool = False
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class ReplaySnapshot:
    seq: int
    tool_call_id: str
    tool_name: str
    arguments: dict[str, Any]
    result: dict[str, Any]


def _json_error(message: str, error_type: str = "validation_error") -> str:
    return json.dumps({"ok": False, "error": message, "error_type": error_type}, ensure_ascii=False)


def _check_rel_path(value: Any, field_name: str, *, allow_dot: bool = False) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ToolValidationError(f"'{field_name}' must be a non-empty relative path")
    raw = value.strip().replace("\\", "/")
    if raw.startswith("/") or "\x00" in raw:
        raise ToolValidationError(f"'{field_name}' must be a relative path inside the workspace")
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise ToolValidationError(f"'{field_name}' must not contain '..'")
    normalized = "/".join(parts) if parts else "."
    if normalized == "." and not allow_dot:
        raise ToolValidationError(f"'{field_name}' must point to a file")
    return normalized


class ToolProxy:
    """Proxy layer between the agent loop and MCP tools.

    Responsible for parameter validation, permission boundaries, timeout
    control, replay of recorded tool snapshots, and internal verification
    calls. Tool execution itself happens in the MCP server / sandbox.
    External MCP tools (names starting with ``mcp__``) are routed through the
    optional ``registry`` instead of the built-in sandbox server.
    """

    def __init__(
        self,
        mcp: MCPClient,
        *,
        run_id: str,
        task_id: str,
        limits: dict[str, Any],
        snapshots: list[ReplaySnapshot] | None = None,
        replay_mode: str | None = None,
        registry: Any | None = None,
        external_tools: Iterable[str] | None = None,
    ):
        self.mcp = mcp
        self.run_id = run_id
        self.task_id = task_id
        self.limits = limits
        self.snapshots = sorted(snapshots or [], key=lambda s: s.seq)
        self.replay_mode = replay_mode
        self.registry = registry
        self.external_tools = frozenset(external_tools or ())
        self._replay_cursor = 0
        self.replay_mismatches = 0

    # ---------- validation / normalization ----------

    def validate_and_normalize(
        self, name: str, arguments: Any, *, approved: bool = False
    ) -> dict[str, Any]:
        if name not in EXPOSED_TOOL_NAMES:
            if name.startswith("mcp__"):
                if name not in self.external_tools:
                    raise ToolValidationError(f"unknown or disallowed tool '{name}'")
                if arguments is None:
                    arguments = {}
                if not isinstance(arguments, dict):
                    raise ToolValidationError("tool arguments must be a JSON object")
                if len(json.dumps(arguments, ensure_ascii=False)) > 20_000:
                    raise ToolValidationError("tool arguments are too large")
                return dict(arguments)
            raise ToolValidationError(f"unknown or disallowed tool '{name}'")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            raise ToolValidationError("tool arguments must be a JSON object")

        if name == "search_code":
            pattern = arguments.get("pattern")
            if not isinstance(pattern, str) or not pattern.strip():
                raise ToolValidationError("'pattern' is required and must be a non-empty string")
            if len(pattern) > 500:
                raise ToolValidationError("'pattern' is too long (max 500 chars)")
            path = _check_rel_path(arguments.get("path", "."), "path", allow_dot=True)
            max_results = arguments.get("max_results", 30)
            try:
                max_results = int(max_results)
            except (TypeError, ValueError) as exc:
                raise ToolValidationError("'max_results' must be an integer") from exc
            max_results = max(1, min(100, max_results))
            return {"pattern": pattern, "path": path, "max_results": max_results}

        if name == "read_file":
            path = _check_rel_path(arguments.get("path"), "path")
            normalized: dict[str, Any] = {"path": path}
            for key in ("start_line", "end_line"):
                if arguments.get(key) is not None:
                    try:
                        val = int(arguments[key])
                    except (TypeError, ValueError) as exc:
                        raise ToolValidationError(f"'{key}' must be an integer") from exc
                    if val < 1:
                        raise ToolValidationError(f"'{key}' must be >= 1")
                    normalized[key] = val
            if "start_line" in normalized and "end_line" in normalized and normalized["end_line"] < normalized["start_line"]:
                raise ToolValidationError("'end_line' must be >= 'start_line'")
            return normalized

        if name == "edit_file":
            path = _check_rel_path(arguments.get("path"), "path")
            mode = str(arguments.get("mode", "replace"))
            if mode not in ("replace", "create", "append"):
                raise ToolValidationError("'mode' must be one of replace, create, append")
            new_str = arguments.get("new_str")
            if not isinstance(new_str, str):
                raise ToolValidationError("'new_str' is required and must be a string")
            normalized = {"path": path, "mode": mode, "new_str": new_str}
            if mode == "replace":
                old_str = arguments.get("old_str")
                if not isinstance(old_str, str) or old_str == "":
                    raise ToolValidationError("'old_str' must be a non-empty string for mode=replace")
                normalized["old_str"] = old_str
                normalized["replace_all"] = bool(arguments.get("replace_all", False))
            if len(new_str) > 200_000:
                raise ToolValidationError("'new_str' is too large")
            return normalized

        if name == "run_command":
            command = arguments.get("command")
            if not isinstance(command, str) or not command.strip():
                raise ToolValidationError("'command' is required and must be a non-empty string")
            if len(command) > 1000:
                raise ToolValidationError("'command' is too long (max 1000 chars)")
            # The regex deny-list is defence-in-depth only: the primary boundary
            # is the sandbox + approval gate. A command explicitly approved by
            # an operator is allowed through (Claude Code ask-rule semantics).
            if not approved and _DENY_COMMAND_RE.search(command):
                raise ToolValidationError("command rejected by permission policy")
            cwd = _check_rel_path(arguments.get("cwd", "."), "cwd", allow_dot=True)
            timeout = arguments.get("timeout_seconds", 30)
            try:
                timeout = int(timeout)
            except (TypeError, ValueError) as exc:
                raise ToolValidationError("'timeout_seconds' must be an integer") from exc
            max_timeout = int(self.limits.get("max_tool_timeout_seconds", 120))
            timeout = max(1, min(max_timeout, timeout))
            return {"command": command, "cwd": cwd, "timeout_seconds": timeout}

        raise ToolValidationError(f"unhandled tool '{name}'")

    # ---------- execution ----------

    async def execute(
        self, name: str, arguments: Any, step_index: int, *, approved: bool = False
    ) -> ToolExecutionResult:
        started = time.perf_counter()
        try:
            normalized = self.validate_and_normalize(name, arguments, approved=approved)
        except ToolValidationError as exc:
            return ToolExecutionResult(
                content=_json_error(str(exc)),
                is_error=True,
                infra_error=False,
                duration_ms=int((time.perf_counter() - started) * 1000),
                meta={"validation_error": True},
            )

        if self.replay_mode:
            replayed = self._replay_lookup(name, arguments if isinstance(arguments, dict) else normalized, normalized)
            if replayed is not None:
                replayed.duration_ms = int((time.perf_counter() - started) * 1000)
                return replayed

        if name.startswith("mcp__"):
            return await self._execute_external(name, normalized, started)

        server_args = dict(normalized)
        server_args["run_id"] = self.run_id
        timeout = float(self.limits.get("tool_timeout_seconds", 45))
        if name == "run_command":
            timeout = float(normalized["timeout_seconds"])
        wait_timeout = timeout + 15.0
        try:
            content, is_error = await asyncio.wait_for(
                self.mcp.call_tool(name, server_args, timeout_seconds=wait_timeout), timeout=wait_timeout
            )
            # JSON tool replies containing ok=false are treated as tool errors.
            if not is_error:
                try:
                    parsed = json.loads(content)
                    if isinstance(parsed, dict) and parsed.get("ok") is False:
                        is_error = True
                except Exception:
                    pass
            return ToolExecutionResult(
                content=content,
                is_error=is_error,
                infra_error=False,
                duration_ms=int((time.perf_counter() - started) * 1000),
            )
        except asyncio.TimeoutError:
            return ToolExecutionResult(
                content=_json_error(f"tool '{name}' timed out after {wait_timeout:.0f}s", "timeout"),
                is_error=True,
                infra_error=True,
                duration_ms=int((time.perf_counter() - started) * 1000),
                meta={"timeout": True},
            )
        except Exception as exc:
            logger.warning("tool %s failed via MCP: %s", name, exc)
            return ToolExecutionResult(
                content=_json_error(f"tool backend error: {exc}", "backend_error"),
                is_error=True,
                infra_error=True,
                duration_ms=int((time.perf_counter() - started) * 1000),
                meta={"backend_error": True},
            )

    async def _execute_external(
        self, name: str, arguments: dict[str, Any], started: float
    ) -> ToolExecutionResult:
        if self.registry is None:
            return ToolExecutionResult(
                content=_json_error(f"external tool '{name}' has no configured MCP registry", "tool_unavailable"),
                is_error=True,
                infra_error=False,
                duration_ms=int((time.perf_counter() - started) * 1000),
            )
        timeout = float(self.limits.get("tool_timeout_seconds", 45))
        try:
            content = await self.registry.call(name, arguments, timeout_seconds=timeout)
            return ToolExecutionResult(
                content=content,
                is_error=False,
                infra_error=False,
                duration_ms=int((time.perf_counter() - started) * 1000),
            )
        except asyncio.TimeoutError:
            return ToolExecutionResult(
                content=_json_error(f"external tool '{name}' timed out after {timeout:.0f}s", "timeout"),
                is_error=True,
                infra_error=True,
                duration_ms=int((time.perf_counter() - started) * 1000),
                meta={"timeout": True},
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("external tool %s failed: %s", name, exc)
            return ToolExecutionResult(
                content=_json_error(f"external tool error: {exc}", "backend_error"),
                is_error=True,
                infra_error=True,
                duration_ms=int((time.perf_counter() - started) * 1000),
                meta={"backend_error": True},
            )

    def _replay_lookup(
        self, name: str, original_args: dict[str, Any], normalized: dict[str, Any]
    ) -> ToolExecutionResult | None:
        if self._replay_cursor >= len(self.snapshots):
            return ToolExecutionResult(
                content=_json_error(
                    f"replay exhausted: no recorded snapshot for tool '{name}'", "replay_missing"
                ),
                is_error=True,
                infra_error=False,
                replayed=True,
            )
        snap = self.snapshots[self._replay_cursor]
        same_name = snap.tool_name == name
        same_args = snap.arguments == original_args or snap.arguments == normalized
        if not same_name or not same_args:
            self.replay_mismatches += 1
            expected = json.dumps(snap.arguments, ensure_ascii=False)[:300]
            return ToolExecutionResult(
                content=_json_error(
                    f"replay mismatch: next recorded call is {snap.tool_name}({expected}), "
                    f"got {name}({json.dumps(original_args, ensure_ascii=False)[:300]})",
                    "replay_mismatch",
                ),
                is_error=True,
                infra_error=False,
                replayed=True,
                meta={"replay_mismatch": True},
            )
        self._replay_cursor += 1
        result = snap.result or {}
        return ToolExecutionResult(
            content=str(result.get("content", "")),
            is_error=bool(result.get("is_error", False)),
            infra_error=False,
            duration_ms=0,
            replayed=True,
            meta={"replayed": True, "snapshot_seq": snap.seq},
        )

    async def verify(
        self,
        test_command: str,
        timeout_seconds: int,
        step_index: int,
        *,
        recorded: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        started = time.perf_counter()
        if self.replay_mode and recorded is not None:
            data = copy.deepcopy(recorded)
            data["replayed"] = True
            data["duration_ms"] = 0
            return data
        wait_timeout = float(timeout_seconds) + 20.0
        args = {
            "run_id": self.run_id,
            "task_id": self.task_id,
            "test_command": test_command,
            "timeout_seconds": int(timeout_seconds),
        }
        try:
            content, is_error = await asyncio.wait_for(
                self.mcp.call_tool("verify_task", args, timeout_seconds=wait_timeout), timeout=wait_timeout
            )
        except asyncio.TimeoutError as exc:
            raise ToolValidationError(f"verification timed out after {wait_timeout:.0f}s") from exc
        try:
            data = json.loads(content)
        except Exception:
            data = {}
        if is_error or not isinstance(data, dict) or "passed" not in data or data.get("infra_error"):
            raise ToolValidationError(f"verification backend error: {content[:500]}")
        data["duration_ms"] = int(data.get("duration_ms") or (time.perf_counter() - started) * 1000)
        return data

    async def cleanup(self) -> None:
        try:
            await asyncio.wait_for(
                self.mcp.call_tool("cleanup_sandbox", {"run_id": self.run_id}, timeout_seconds=20.0),
                timeout=25.0,
            )
        except Exception as exc:
            logger.debug("sandbox cleanup failed for run %s: %s", self.run_id, exc)
