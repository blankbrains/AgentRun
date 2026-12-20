"""Regression tests for platform-level extras added after the gap analysis.

Covers: profile provider/model binding, external MCP tool federation, inside
the profile ceiling, and the registry routing contract.
"""

from __future__ import annotations

import asyncio
import json

from agentrun.config import Settings
from agentrun.engine.tools import ToolProxy
from agentrun.harness import resolve_harness, resolve_profile_binding
from agentrun.runtime_config import normalize_run_config


def _settings() -> Settings:
    return Settings(_env_file=None)


def _cfg(overrides: dict | None = None) -> dict:
    return normalize_run_config(overrides or {})


def _write_harness(tmp_path, content: str) -> Settings:
    cfg_file = tmp_path / "harness.yaml"
    cfg_file.write_text(content, encoding="utf-8")
    settings = _settings()
    settings.harness_file = str(cfg_file)
    return settings


HARNESS_WITH_BINDING = """\
default_profile: a
profiles:
  a:
    provider: deepseek
    model: deepseek-chat
  b:
    tools: [read_file]
"""

HARNESS_WITH_MCP = """\
default_profile: coding
profiles:
  coding:
    tools: [search_code, read_file, edit_file, run_command]
    mcp_tools: ['mcp__github__*']
  plain:
    tools: [read_file]
"""


def test_profile_can_bind_provider_and_model(tmp_path):
    settings = _write_harness(tmp_path, HARNESS_WITH_BINDING)
    assert resolve_profile_binding(_cfg(), settings) == {"provider": "deepseek", "model": "deepseek-chat"}
    binding = resolve_profile_binding(_cfg({"harness": {"profile": "b"}}), settings)
    assert binding == {"provider": "", "model": ""}


def test_external_mcp_tool_is_only_exposed_when_profile_declares_it(tmp_path):
    settings = _write_harness(tmp_path, HARNESS_WITH_MCP)
    external = {"mcp__github__get_issue", "mcp__docs__search"}
    rt = resolve_harness(_cfg(), settings, external_tools=external)
    assert "mcp__github__get_issue" in rt.allowed_tools
    assert "mcp__docs__search" not in rt.allowed_tools
    assert rt.external_tool_names == ("mcp__github__get_issue",)
    rt_plain = resolve_harness(_cfg({"harness": {"profile": "plain"}}), settings, external_tools=external)
    assert "mcp__github__get_issue" not in rt_plain.allowed_tools


def test_tool_proxy_routes_external_mcp_tools_to_registry():
    class FakeMCP:
        def __init__(self):
            self.calls = []

        async def call_tool(self, name, arguments, timeout_seconds=None):
            self.calls.append(name)
            return json.dumps({"ok": True}), False

    class FakeRegistry:
        def __init__(self):
            self.calls = []

        async def call(self, name, arguments, timeout_seconds=60.0):
            self.calls.append((name, arguments))
            return json.dumps({"ok": True, "issue": 42})

    mcp = FakeMCP()
    registry = FakeRegistry()
    proxy = ToolProxy(
        mcp,
        run_id="11111111-1111-1111-1111-111111111111",
        task_id="t",
        limits={"tool_timeout_seconds": 5, "max_tool_timeout_seconds": 10},
        registry=registry,
        external_tools={"mcp__github__get_issue"},
    )
    result = asyncio.run(proxy.execute("mcp__github__get_issue", {"number": 7}, 0))
    assert not result.is_error and "issue" in result.content
    assert registry.calls == [("mcp__github__get_issue", {"number": 7})]
    assert mcp.calls == []
    denied = asyncio.run(proxy.execute("mcp__docs__search", {"q": "x"}, 0))
    assert denied.is_error and "unknown or disallowed tool" in denied.content


def test_harness_yaml_hot_reloads_when_file_mtime_changes(tmp_path):
    import os
    import time

    settings = _write_harness(
        tmp_path, "default_profile: a\nprofiles:\n  a:\n    provider: p1\n"
    )
    first = resolve_profile_binding(_cfg(), settings)
    assert first["provider"] == "p1"
    cfg_file = tmp_path / "harness.yaml"
    cfg_file.write_text("default_profile: a\nprofiles:\n  a:\n    provider: p2\n", encoding="utf-8")
    # ensure mtime advances even on coarse filesystem clocks
    stat = cfg_file.stat()
    os.utime(cfg_file, (stat.st_atime, stat.st_mtime + 2))
    time.sleep(0.01)
    second = resolve_profile_binding(_cfg(), settings)
    assert second["provider"] == "p2"
