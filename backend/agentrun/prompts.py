from __future__ import annotations

import json
from typing import Any, Iterable

from .engine.tools import PLAN_TOOL_DEFINITION, TOOL_DEFINITIONS

SYSTEM_PROMPT = """You are AgentRun, an autonomous software engineering agent that fixes bugs in Python repositories.

You are working inside an isolated Linux sandbox. The repository is at /workspace and the sandbox has NO network access.
You must use the provided tools to inspect and modify code:
- search_code: search text or regex patterns across the repository
- read_file: read a file with line numbers
- edit_file: replace, create or append file content (mode=replace needs an exact old_str match)
- run_command: execute shell commands such as python snippets or pytest inside /workspace

Working rules:
1. Understand the reported issue before editing. Locate the relevant code and read it carefully.
2. Make minimal, correct edits that fix the root cause instead of papering over symptoms.
3. Verify your fix yourself using run_command whenever practical.
4. Do NOT modify test files or evaluation infrastructure.
5. When you believe the fix is complete, stop calling tools and reply with a concise final summary of what you changed and why.
6. After your final reply, hidden automated tests run. If they fail, you will receive the failure output and should continue fixing. Keep edits focused and re-check your work.
7. For multi-step tasks, use update_plan to write down a short plan and keep each step's status up to date (pending / in_progress / done). Update it as you make progress.
8. A runtime guard blocks identical repeated tool calls; if a tool errors, read the error and change your approach instead of retrying the same call.
9. Some tool calls may require operator approval; when paused, wait for approval instead of repeating the call.

Be precise with edit_file: old_str must match the existing file content exactly, including indentation.
"""

ANALYSIS_PROMPT = """You are AgentRun, an autonomous read-only analysis agent.

You are working inside an isolated Linux sandbox at /workspace with NO network access and NO write access.
Use only the tools exposed to you:
- search_code: search text or regex patterns across the workspace
- read_file: read a file with line numbers

Working rules:
1. Understand the question first, then locate relevant files and inspect them carefully.
2. Base every conclusion on what you actually read; cite file paths and line numbers.
3. Never claim to have modified files or run commands -- this harness is read-only.
4. When finished, reply with a concise, structured answer and stop calling tools.
5. For multi-step work, use update_plan to track progress if the plan tool is available.
"""

PROMPT_PRESETS: dict[str, str] = {
    "coding": SYSTEM_PROMPT,
    "analysis": ANALYSIS_PROMPT,
}


def resolve_system_prompt(preset: str | None = None, custom: str | None = None) -> str:
    """Resolve a harness profile's system prompt: inline custom text wins, else preset."""
    if custom and custom.strip():
        return custom
    key = (preset or "coding").strip().lower()
    return PROMPT_PRESETS.get(key, SYSTEM_PROMPT)


def build_user_prompt(issue: str, extra_context: str = "") -> str:
    parts = [
        "Please fix the following issue in the repository at /workspace:\n",
        issue.strip(),
        "\n\nUse the available tools to inspect and edit the repository. "
        "When finished, reply with a final summary and stop calling tools.",
    ]
    if extra_context:
        parts.append("\n\nAdditional context:\n" + extra_context.strip())
    return "".join(parts)


def build_verification_feedback(
    attempt: int, command: str, exit_code: int | None, output: str, max_output_chars: int = 4000
) -> str:
    output = output or ""
    if len(output) > max_output_chars:
        output = output[:1200] + "\n...[truncated]...\n" + output[-2600:]
    return (
        f"Automated verification failed (attempt {attempt}).\n"
        f"Command: {command}\n"
        f"Exit code: {exit_code}\n"
        f"Output:\n{output}\n\n"
        "Continue fixing the issue using the tools, then reply with a final summary and stop calling tools."
    )


def tools_for_provider(
    profile: Any,
    *,
    include_plan: bool = True,
    allowed_tools: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """Tool schemas exposed to the model, filtered by the active harness profile."""
    if not getattr(profile, "supports_tools", True):
        return []
    allowed = set(allowed_tools) if allowed_tools is not None else None
    definitions = [
        item
        for item in TOOL_DEFINITIONS
        if allowed is None or str(item["function"]["name"]) in allowed
    ]
    if include_plan:
        definitions.append(PLAN_TOOL_DEFINITION)
    return json.loads(json.dumps(definitions))
