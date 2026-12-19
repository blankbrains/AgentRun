from __future__ import annotations

import asyncio
import json

import pytest

from agentrun.engine.tools import ReplaySnapshot, ToolProxy, ToolValidationError

LIMITS = {"max_tool_timeout_seconds": 120, "tool_timeout_seconds": 45, "max_output_chars": 20000}


class FakeMCP:
    def __init__(self):
        self.calls = []
        self.fail = False
        self.content = '{"ok": true, "exit_code": 0, "output": "hello"}'

    async def call_tool(self, name, arguments, timeout_seconds=None):
        self.calls.append((name, arguments, timeout_seconds))
        if self.fail:
            raise RuntimeError("mcp down")
        return self.content, False


def make_proxy(**kwargs):
    return ToolProxy(FakeMCP(), run_id="11111111-1111-1111-1111-111111111111", task_id="py-fix-001", limits=LIMITS, **kwargs)


def test_validate_search_and_read_paths():
    proxy = make_proxy()
    assert proxy.validate_and_normalize("search_code", {"pattern": "def foo"}) == {
        "pattern": "def foo",
        "path": ".",
        "max_results": 30,
    }
    assert proxy.validate_and_normalize("read_file", {"path": "app/service.py", "start_line": 1})["path"] == "app/service.py"
    with pytest.raises(ToolValidationError):
        proxy.validate_and_normalize("read_file", {"path": "../etc/passwd"})
    with pytest.raises(ToolValidationError):
        proxy.validate_and_normalize("read_file", {"path": "/etc/passwd"})
    with pytest.raises(ToolValidationError):
        proxy.validate_and_normalize("unknown_tool", {})


def test_run_command_permission_boundary_and_timeout_clamp():
    proxy = make_proxy()
    ok = proxy.validate_and_normalize("run_command", {"command": "pytest -q", "timeout_seconds": 999})
    assert ok["timeout_seconds"] == 120
    assert ok["cwd"] == "."
    for denied in ["sudo rm -rf /", "curl http://example.com", "git push origin main", "pip install requests", "rm -rf /"]:
        with pytest.raises(ToolValidationError):
            proxy.validate_and_normalize("run_command", {"command": denied})
    with pytest.raises(ToolValidationError):
        proxy.validate_and_normalize("run_command", {"command": "pytest", "cwd": "../outside"})


def test_edit_file_validation():
    proxy = make_proxy()
    n = proxy.validate_and_normalize(
        "edit_file", {"path": "app/service.py", "mode": "replace", "old_str": "a", "new_str": "b"}
    )
    assert n["mode"] == "replace" and n["replace_all"] is False
    with pytest.raises(ToolValidationError):
        proxy.validate_and_normalize("edit_file", {"path": "app/service.py", "mode": "replace", "new_str": "b"})
    with pytest.raises(ToolValidationError):
        proxy.validate_and_normalize("edit_file", {"path": "app/service.py", "mode": "delete", "new_str": "b"})


def test_execute_injects_run_id_and_flags_errors():
    proxy = make_proxy()
    proxy.mcp.content = '{"ok": false, "error": "old_str not found"}'
    result = asyncio.run(proxy.execute("edit_file", {"path": "app/service.py", "old_str": "x", "new_str": "y"}, 0))
    assert result.is_error is True
    assert result.infra_error is False
    name, args, timeout = proxy.mcp.calls[-1]
    assert name == "edit_file"
    assert args["run_id"] == proxy.run_id
    assert args["path"] == "app/service.py"
    assert timeout == 60.0  # 45 + 15 grace

    proxy.mcp.fail = True
    result2 = asyncio.run(proxy.execute("read_file", {"path": "app/service.py"}, 0))
    assert result2.is_error and result2.infra_error


def test_replay_matches_snapshot_and_rejects_mismatch():
    snapshots = [
        ReplaySnapshot(
            seq=1,
            tool_call_id="call_1",
            tool_name="read_file",
            arguments={"path": "app/service.py"},
            result={"content": "File: app/service.py", "is_error": False},
        )
    ]
    proxy = make_proxy(snapshots=snapshots, replay_mode="full")
    result = asyncio.run(proxy.execute("read_file", {"path": "app/service.py"}, 0))
    assert result.replayed is True
    assert result.content == "File: app/service.py"
    assert proxy.mcp.calls == [], "replay must not call the MCP backend"
    # next call has no snapshot
    result2 = asyncio.run(proxy.execute("read_file", {"path": "app/service.py"}, 0))
    assert result2.is_error and "replay exhausted" in result2.content
    # mismatch on a fresh proxy does not consume the snapshot
    proxy2 = make_proxy(snapshots=snapshots, replay_mode="full")
    result3 = asyncio.run(proxy2.execute("read_file", {"path": "other.py"}, 0))
    assert result3.is_error and "replay mismatch" in result3.content
    result4 = asyncio.run(proxy2.execute("read_file", {"path": "app/service.py"}, 0))
    assert result4.replayed and result4.content == "File: app/service.py"
