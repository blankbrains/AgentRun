from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from agentrun.config import Settings
from agentrun.mcp_server.sandbox import SandboxManager
from agentrun.prompts import build_user_prompt, load_project_instructions, tools_for_provider
from agentrun.providers.base import ToolCall
from agentrun.workspace_diff import compute_workspace_diff


def _settings(tmp_path: Path) -> Settings:
    s = Settings(_env_file=None)
    s.data_dir = str(tmp_path)
    return s


def _outside_secret(tmp_path: Path) -> Path:
    secret = tmp_path / "host_secret.txt"
    secret.write_text("TOP-SECRET-HOST-CONTENT-12345", encoding="utf-8")
    return secret


RUN_ID = "00000000-0000-0000-0000-000000000001"


def _workspace_with_symlink(tmp_path: Path) -> tuple[Path, Path]:
    settings = _settings(tmp_path)
    workspace = settings.data_path / "runs" / RUN_ID / "workspace"
    workspace.mkdir(parents=True)
    (workspace / "app.py").write_text("print('hello')\n", encoding="utf-8")
    secret = _outside_secret(tmp_path)
    link = workspace / "loot.txt"
    try:
        os.symlink(secret, link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not available on this platform")
    return workspace, secret


def test_search_code_refuses_workspace_symlink_escape(tmp_path):
    workspace, _secret = _workspace_with_symlink(tmp_path)
    mgr = SandboxManager(_settings(tmp_path))
    import asyncio

    result = asyncio.run(mgr.search_code(RUN_ID, "TOP-SECRET"))
    assert "TOP-SECRET-HOST-CONTENT" not in result
    assert "No matches" in result
    direct = asyncio.run(mgr.search_code(RUN_ID, "TOP-SECRET", path="loot.txt"))
    assert "TOP-SECRET-HOST-CONTENT" not in direct and "symlink" in direct.lower()


def test_workspace_diff_never_follows_symlink(tmp_path):
    workspace, _secret = _workspace_with_symlink(tmp_path)
    settings = _settings(tmp_path)
    base = settings.data_path / "runs" / RUN_ID / "base"
    base.mkdir(parents=True)
    (base / "app.py").write_text("print('hello')\n", encoding="utf-8")
    (workspace / "app.py").write_text("print('changed')\n", encoding="utf-8")
    diff = compute_workspace_diff(settings, RUN_ID, None)
    assert "TOP-SECRET" not in diff
    assert "loot.txt" not in diff
    assert "app.py" in diff and "changed" in diff


def test_verify_task_copy_strips_symlinks(tmp_path):
    workspace, _secret = _workspace_with_symlink(tmp_path)
    mgr = SandboxManager(_settings(tmp_path))
    eval_dir = mgr.eval_workspace_path(RUN_ID)
    # Same copy logic as SandboxManager.verify_task:_copy_workspace
    import shutil

    shutil.copytree(workspace, eval_dir, symlinks=True)
    for root, dirs, files in os.walk(eval_dir, topdown=True, followlinks=False):
        root_path = Path(root)
        for name in list(dirs) + list(files):
            p = root_path / name
            if p.is_symlink():
                p.unlink()
                if name in dirs:
                    dirs.remove(name)
    assert not (eval_dir / "loot.txt").exists()
    assert not (eval_dir / "loot.txt").is_symlink()
    assert not any(p.is_symlink() for p in eval_dir.rglob("*"))


def test_project_instructions_are_loaded_and_symlinks_ignored(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "AGENTS.md").write_text("Run pytest before finishing.\n", encoding="utf-8")
    rules = workspace / ".agentrun" / "rules"
    rules.mkdir(parents=True)
    (rules / "style.md").write_text("Use type hints.\n", encoding="utf-8")
    outside = tmp_path / "outside.md"
    outside.write_text("OUTSIDE-SECRET", encoding="utf-8")
    try:
        os.symlink(outside, workspace / "CLAUDE.md")
    except (OSError, NotImplementedError):
        pass
    text = load_project_instructions(workspace)
    assert "AGENTS.md" in text and "Run pytest before finishing." in text
    assert "style.md" in text and "Use type hints." in text
    assert "OUTSIDE-SECRET" not in text


def test_memory_tool_rejects_path_traversal_and_symlink(tmp_path):
    from agentrun.harness.memory_tool import MemoryTool

    root = tmp_path / "memory" / "cat"
    tool = MemoryTool(root, "category:cat")
    call = lambda **kw: ToolCall(id="c1", name="memory", arguments=kw)  # noqa: E731

    bad = tool.execute(call(command="view", path="/memories/../etc/passwd"))
    assert bad.result.is_error and ".." in bad.result.content
    bad2 = tool.execute(call(command="create", path="/etc/passwd", file_text="x"))
    assert bad2.result.is_error
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    try:
        os.symlink(outside, root / "leak.md") if root.exists() else None
    except (OSError, NotImplementedError):
        pass
    created = tool.execute(call(command="create", path="/memories/notes.md", file_text="line1\nline2\n"))
    assert not created.result.is_error and created.changed
    assert json.loads(created.result.content)["ok"] is True
    viewed = tool.execute(call(command="view", path="/memories/notes.md"))
    assert "line1" in viewed.result.content
    replaced = tool.execute(
        call(command="str_replace", path="/memories/notes.md", old_str="line1", new_str="LINE1")
    )
    assert replaced.changed and "LINE1" in (root / "notes.md").read_text(encoding="utf-8")
    inserted = tool.execute(
        call(command="insert", path="/memories/notes.md", insert_line=1, new_str="middle")
    )
    assert inserted.changed
    assert (root / "notes.md").read_text(encoding="utf-8").splitlines()[1] == "middle"
    deleted = tool.execute(call(command="delete", path="/memories/notes.md"))
    assert deleted.changed and not (root / "notes.md").exists()
    missing = tool.execute(call(command="view", path="/memories/notes.md"))
    assert missing.result.is_error


def test_memory_tool_rejects_symlink_file(tmp_path):
    from agentrun.harness.memory_tool import MemoryTool

    root = tmp_path / "memory" / "cat"
    root.mkdir(parents=True)
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    try:
        os.symlink(outside, root / "leak.md")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not available on this platform")
    tool = MemoryTool(root, "category:cat")
    viewed = tool.execute(ToolCall(id="c1", name="memory", arguments={"command": "view", "path": "/memories/leak.md"}))
    assert viewed.result.is_error
    assert "secret" not in viewed.result.content


def test_memory_tool_is_only_exposed_when_enabled():
    dummy = type("P", (), {"supports_tools": True, "model": "mock"})()
    names_off = [t["function"]["name"] for t in tools_for_provider(dummy, include_plan=True, include_memory=False)]
    names_on = [t["function"]["name"] for t in tools_for_provider(dummy, include_plan=True, include_memory=True)]
    assert "memory" not in names_off
    assert "memory" in names_on


def test_user_prompt_is_task_generic():
    prompt = build_user_prompt("Summarise the architecture of this repository.")
    assert "Summarise the architecture of this repository." in prompt
    assert "fix the issue" not in prompt.lower()


def test_redaction_masks_secrets_in_trace_events_and_verification_output():
    from agentrun.harness.risk import redact_payload, redact_secrets

    assert redact_secrets("api_key=abcd1234efgh5678") == "api_key=[REDACTED]"
    payload = {
        "tool_name": "run_command",
        "arguments": {"command": "export TOKEN=supersecretvalue && pytest"},
    }
    redacted = redact_payload(payload)
    assert "supersecretvalue" not in redacted["arguments"]["command"]
    assert "[REDACTED]" in redacted["arguments"]["command"]


def test_git_workspace_clone_policy_blocks_local_file_urls_and_bad_refs():
    from agentrun.tasks import TaskWorkspaceError, validate_workspace_spec

    # remote https + normal ref is accepted
    assert validate_workspace_spec({"type": "git", "url": "https://github.com/org/repo.git", "ref": "main"}) == "git"
    # file:// clones are disabled by default (host directory exfiltration)
    try:
        validate_workspace_spec({"type": "git", "url": "file:///etc"})
        raise AssertionError("file:// URL must be rejected by default")
    except TaskWorkspaceError as exc:
        assert "file://" in str(exc)
    # option injection through ref is rejected
    for ref in ("--upload-pack=evil", "a b", "", "x" * 300):
        try:
            validate_workspace_spec({"type": "git", "url": "https://github.com/org/repo.git", "ref": ref})
            raise AssertionError(f"ref {ref!r} must be rejected")
        except TaskWorkspaceError:
            pass
    # non-git schemes are rejected
    try:
        validate_workspace_spec({"type": "git", "url": "ftp://example.com/repo"})
        raise AssertionError("ftp URL must be rejected")
    except TaskWorkspaceError:
        pass
