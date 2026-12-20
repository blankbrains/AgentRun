"""Risk assessment and preview for gated tool calls / redaction for traces.

Two small, pure helpers used by the API and the engine:

* ``assess_risk(tool, arguments)`` classifies a gated call as low/medium/high
  and produces a short human-readable preview for the approver (Claude Code
  style "approval prompt with diff preview / command annotation").
* ``redact_secrets(text)`` masks common credential shapes before tool output
  or verification output is persisted into trace events / memory.
"""

from __future__ import annotations

import fnmatch
import re
from typing import Any

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)(sk-[A-Za-z0-9_-]{12,})"),
    re.compile(r"(?i)(gh[pousr]_[A-Za-z0-9]{20,})"),
    re.compile(r"(?i)(akia[0-9a-z]{16})"),
    re.compile(r"(?i)(xox[baprs]-[A-Za-z0-9-]{10,})"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{16,}"),
    re.compile(
        r"(?i)((?:api[_-]?key|secret|token|password|passwd|pwd|authorization)\s*[:=]\s*['\"]?)([^\s'\",;}]{6,})"
    ),
    re.compile(r"(?i)(-----BEGIN [A-Z ]*PRIVATE KEY-----)(.*?)(-----END [A-Z ]*PRIVATE KEY-----)", re.S),
)

_FREEZE_PATHS = ("requirements*.txt", "poetry.lock", "package-lock.json", "pnpm-lock.yaml", "go.sum", "cargo.lock")
_HIGH_RISK_COMMANDS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\brm\s+-[a-zA-Z]*r[a-zA-Z]*f?\b"),
    re.compile(r"\b(curl|wget|nc|ncat|ssh|scp|ftp|telnet)\b"),
    re.compile(r"\b(git\s+push|git\s+reset|git\s+checkout\s+--|git\s+clean)\b"),
    re.compile(r"\b(pip3?\s+install|npm\s+install\s+-g|apt(-get)?\s+install)\b"),
    re.compile(r"\b(docker|podman|kubectl|chmod\s+-R|chown\s+-R)\b"),
)


def redact_secrets(text: str | None, *, replacement: str = "[REDACTED]") -> str:
    """Mask common credential shapes; keeps surrounding structure readable."""
    if not text:
        return ""
    out = text
    for idx, pattern in enumerate(_SECRET_PATTERNS):
        if idx == 0 or idx == 1 or idx == 2 or idx == 3:
            out = pattern.sub(lambda m: replacement, out)
        elif idx == 4:  # bearer <token> keep prefix
            out = pattern.sub(lambda m: m.group(1) + replacement, out)
        elif idx == 5:  # key=value keep key
            out = pattern.sub(lambda m: m.group(1) + replacement, out)
        elif idx == 6:  # pem blocks
            out = pattern.sub(lambda m: m.group(1) + "\n" + replacement + "\n" + m.group(3), out)
    return out


def redact_payload(value: Any) -> Any:
    """Recursively redact strings inside JSON-like structures."""
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, list):
        return [redact_payload(item) for item in value]
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            lowered = str(key).lower()
            if lowered in ("api_key", "token", "password", "secret", "authorization"):
                out[key] = "[REDACTED]" if item else item
            else:
                out[key] = redact_payload(item)
        return out
    return value


def tool_preview(tool_name: str, arguments: dict[str, Any] | None, max_chars: int = 400) -> str:
    """Short, safe preview of what a gated call would do."""
    args = arguments if isinstance(arguments, dict) else {}
    if tool_name == "edit_file":
        path = str(args.get("path") or "")
        mode = str(args.get("mode") or "replace")
        new_str = str(args.get("new_str") or "")
        old_str = str(args.get("old_str") or "")
        if mode == "replace":
            text = (
                f"edit_file {path} (replace)\n"
                f"- old: {_first_lines(old_str, 3)}\n"
                f"+ new: {_first_lines(new_str, 3)}"
            )
        else:
            text = f"edit_file {path} (mode={mode}, {len(new_str)} chars)"
    elif tool_name == "run_command":
        text = f"run_command: {str(args.get('command') or '')[:240]}"
        cwd = str(args.get("cwd") or ".")
        if cwd not in ("", "."):
            text += f"\n(cwd: {cwd})"
    elif tool_name == "read_file":
        text = f"read_file {str(args.get('path') or '')}"
    elif tool_name == "search_code":
        text = f"search_code {str(args.get('pattern') or '')!r} under {str(args.get('path') or '.')}"
    elif tool_name == "memory":
        text = f"memory {str(args.get('command') or '')} {str(args.get('path') or '')}"
    else:
        text = f"{tool_name} {str(args)[:240]}"
    return text[:max_chars]


def _first_lines(text: str, limit: int) -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if not lines:
        return "(empty)"
    joined = " | ".join(lines[:limit])
    if len(lines) > limit:
        joined += f" | ... (+{len(lines) - limit} lines)"
    return joined[:160]


def assess_risk(tool_name: str, arguments: dict[str, Any] | None) -> str:
    """Return 'low' | 'medium' | 'high' for a gated call (risk hint for approvers)."""
    args = arguments if isinstance(arguments, dict) else {}
    if tool_name in ("read_file", "search_code", "memory", "update_plan"):
        return "low"
    if tool_name == "edit_file":
        path = str(args.get("path") or "").lower()
        mode = str(args.get("mode") or "replace")
        if mode in ("create", "append"):
            return "medium"
        if any(fnmatch.fnmatch(path, glob) for glob in _FREEZE_PATHS):
            return "high"
        return "medium"
    if tool_name == "run_command":
        command = str(args.get("command") or "")
        if any(p.search(command) for p in _HIGH_RISK_COMMANDS):
            return "high"
        return "medium"
    return "medium"
