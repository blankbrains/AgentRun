"""Optional git integration for a run workspace.

When enabled (``config.git_commit.enabled`` / ``AGENTRUN_GIT_COMMIT=true``),
a successful run can leave a clean git baseline:

* the workspace is initialized as a git repo at baseline time (if it is not one),
* changed files are committed with a deterministic message and the resulting
  commit sha is recorded in the run result (``result.git.commit``).

All git commands run on the host against the run workspace, with a fixed
identity and hooks disabled, so agent-supplied files cannot execute code via
git hooks. Failures are reported, never raised: git integration must not break
a run.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_IDENTITY = ("-c", "user.name=AgentRun", "-c", "user.email=agentrun@localhost")
_TIMEOUT_SECONDS = 30


def _git(workspace: Path, args: list[str], *, timeout: int = _TIMEOUT_SECONDS) -> subprocess.CompletedProcess:
    env = {
        "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1",
        "HOME": str(workspace),
    }
    # ``-c core.hooksPath=/dev/null`` disables repository hooks so a workspace
    # cannot execute arbitrary code through git.
    cmd = [
        "git",
        "-C",
        str(workspace),
        "-c",
        "core.hooksPath=/dev/null",
        "-c",
        "core.autocrlf=false",
        *_IDENTITY,
        *args,
    ]
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
        check=False,
    )


def git_available() -> bool:
    return shutil.which("git") is not None


def ensure_repo(workspace: Path) -> dict[str, Any]:
    """Make sure ``workspace`` is a git repository (init + baseline commit)."""
    if not workspace.is_dir():
        return {"ok": False, "error": "workspace does not exist"}
    if not git_available():
        return {"ok": False, "error": "git is not installed"}
    if (workspace / ".git").exists():
        head = _git(workspace, ["rev-parse", "HEAD"])
        return {"ok": True, "initialized": False, "head": head.stdout.strip() if head.returncode == 0 else ""}
    init = _git(workspace, ["init", "-q"])
    if init.returncode != 0:
        return {"ok": False, "error": (init.stderr or "git init failed").strip()[:300]}
    _git(workspace, ["add", "-A"])
    commit = _git(workspace, ["commit", "-q", "-m", "baseline", "--allow-empty"])
    head = _git(workspace, ["rev-parse", "HEAD"])
    return {
        "ok": True,
        "initialized": True,
        "head": head.stdout.strip() if head.returncode == 0 else "",
        "commit_ok": commit.returncode == 0,
    }


def commit_changes(
    workspace: Path,
    message: str,
    *,
    paths: list[str] | None = None,
    allow_empty: bool = False,
) -> dict[str, Any]:
    """Commit the current workspace changes and return the new commit sha."""
    if not workspace.is_dir():
        return {"ok": False, "error": "workspace does not exist"}
    if not git_available():
        return {"ok": False, "error": "git is not installed"}
    if not (workspace / ".git").exists():
        ensured = ensure_repo(workspace)
        if not ensured.get("ok"):
            return ensured
    add_args = ["add", "-A"] + (["--", *paths] if paths else [])
    added = _git(workspace, add_args)
    if added.returncode != 0:
        return {"ok": False, "error": (added.stderr or "git add failed").strip()[:300]}
    status = _git(workspace, ["status", "--porcelain"])
    if not status.stdout.strip() and not allow_empty:
        head = _git(workspace, ["rev-parse", "HEAD"])
        return {"ok": True, "committed": False, "head": head.stdout.strip(), "message": "nothing to commit"}
    commit = _git(workspace, ["commit", "-q", "-m", message[:2000], *([] if not allow_empty else ["--allow-empty"])])
    if commit.returncode != 0:
        return {"ok": False, "error": (commit.stderr or "git commit failed").strip()[:300]}
    head = _git(workspace, ["rev-parse", "HEAD"])
    return {"ok": True, "committed": True, "head": head.stdout.strip(), "message": message[:200]}


def log_summary(workspace: Path, limit: int = 5) -> list[dict[str, str]]:
    if not workspace.is_dir() or not (workspace / ".git").exists() or not git_available():
        return []
    result = _git(workspace, ["log", f"-{limit}", "--pretty=format:%H%x09%s"])
    if result.returncode != 0:
        return []
    entries = []
    for line in result.stdout.splitlines():
        if "\t" in line:
            sha, subject = line.split("\t", 1)
            entries.append({"sha": sha, "subject": subject})
    return entries
