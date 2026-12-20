from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from agentrun.git_ops import commit_changes, ensure_repo, git_available
from agentrun.progress import (
    Progress,
    clean_state_check,
    merge_progress,
    progress_block_for_prompt,
    read_progress,
    write_progress,
)


def _make_workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "workspace"
    ws.mkdir()
    (ws / "app.py").write_text("print('hello')\n", encoding="utf-8")
    return ws


@pytest.mark.skipif(not git_available(), reason="git is not installed")
def test_git_baseline_and_commit_capture_changes(tmp_path):
    ws = _make_workspace(tmp_path)
    base = ensure_repo(ws)
    assert base["ok"] is True and base["initialized"] is True
    assert base["head"], "baseline commit should produce a sha"

    # agent edits a file and adds another
    (ws / "app.py").write_text("print('fixed')\n", encoding="utf-8")
    (ws / "new.py").write_text("x = 1\n", encoding="utf-8")
    result = commit_changes(ws, "agentrun: fix app")
    assert result["ok"] is True and result["committed"] is True
    assert result["head"] != base["head"]
    log = subprocess.run(
        ["git", "-C", str(ws), "log", "--oneline"], capture_output=True, text=True, check=False
    ).stdout
    assert "agentrun: fix app" in log
    # second commit with no changes reports nothing to commit
    again = commit_changes(ws, "noop")
    assert again["ok"] is True and again["committed"] is False


@pytest.mark.skipif(not git_available(), reason="git is not installed")
def test_git_commit_does_not_run_repo_hooks(tmp_path):
    ws = _make_workspace(tmp_path)
    ensure_repo(ws)
    hook = ws / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    (ws / "app.py").write_text("print('v2')\n", encoding="utf-8")
    result = commit_changes(ws, "should bypass hooks")
    assert result["ok"] is True and result["committed"] is True


def test_progress_roundtrip_and_clean_state_gate(tmp_path):
    ws = tmp_path / "workspace"
    ws.mkdir()
    # no progress file yet -> not clean when the gate is enabled
    assert clean_state_check(ws)["ok"] is False

    write_progress(ws, Progress(completed=["read repo"], next_steps=["fix sum()"], notes="halfway"))
    loaded = read_progress(ws)
    assert loaded.completed == ["read repo"] and loaded.next_steps == ["fix sum()"]
    assert clean_state_check(ws)["ok"] is True

    merged = merge_progress(ws, {"blockers": ["needs decision on API shape"]})
    assert merged.blockers == ["needs decision on API shape"]
    verdict = clean_state_check(ws)
    assert verdict["ok"] is False and "blockers" in verdict["reason"]

    # clearing blockers makes it clean again
    merge_progress(ws, {"blockers": []})
    assert clean_state_check(ws)["ok"] is True
    block = progress_block_for_prompt(ws)
    assert "Long-horizon progress" in block and "fix sum()" in block


def test_progress_missing_file_prompt_block_is_empty(tmp_path):
    ws = tmp_path / "workspace"
    ws.mkdir()
    assert progress_block_for_prompt(ws) == ""
    assert read_progress(ws).completed == []


def test_git_commit_env_default_applies_only_without_explicit_config(monkeypatch):
    from agentrun.config import get_settings
    from agentrun.runtime_config import normalize_run_config

    settings = get_settings()
    monkeypatch.setattr(settings, "git_commit_enabled", True)
    # no explicit git_commit in the request -> server env default wins
    cfg = normalize_run_config({"limits": {"max_steps": 3}})
    assert cfg["git_commit"]["enabled"] is True
    # explicit per-run preference always wins (both directions)
    cfg_off = normalize_run_config({"git_commit": {"enabled": False}})
    assert cfg_off["git_commit"]["enabled"] is False
    monkeypatch.setattr(settings, "git_commit_enabled", False)
    cfg_on = normalize_run_config({"git_commit": {"enabled": True}})
    assert cfg_on["git_commit"]["enabled"] is True
    cfg_default = normalize_run_config({})
    assert cfg_default["git_commit"]["enabled"] is False
    # new sections are normalized with sane types
    assert cfg_default["progress"] == {"enabled": True, "clean_state_check": False}
    assert cfg_default["limits"]["llm_stream"] is True
    assert normalize_run_config({"limits": {"llm_stream": False}})["limits"]["llm_stream"] is False
