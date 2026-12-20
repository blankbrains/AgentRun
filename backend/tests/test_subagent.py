from __future__ import annotations

import asyncio
import json

from agentrun.harness.subagent import (
    SPAWN_AGENT_TOOL_NAME,
    SubAgentRunner,
    spawn_result_json,
)
from agentrun.providers.base import ChatRequest, ChatResponse, Message, ProviderProfile, ToolCall, Usage


class ScriptedProvider:
    """Returns scripted responses and records the messages it was called with."""

    def __init__(self, responses):
        self.profile = ProviderProfile(name="scripted", type="mock", model="m")
        self.responses = list(responses)
        self.calls: list[ChatRequest] = []

    async def chat(self, request: ChatRequest) -> ChatResponse:
        self.calls.append(request)
        item = self.responses[min(len(self.calls) - 1, len(self.responses) - 1)]
        return ChatResponse(
            content=item.get("content", ""),
            tool_calls=list(item.get("tool_calls") or []),
            usage=Usage(10, 5, 15),
            model="m",
        )

    async def aclose(self):
        return None


class RecordingProxy:
    def __init__(self):
        self.calls = []

    async def execute(self, name, arguments, step_index, *, approved=False):
        self.calls.append((name, arguments))
        from agentrun.engine.tools import ToolExecutionResult

        return ToolExecutionResult(content=json.dumps({"ok": True, "tool": name}), is_error=False)


def test_subagent_has_isolated_context_and_returns_only_summary():
    provider = ScriptedProvider(
        [
            {"content": "", "tool_calls": [ToolCall(id="c1", name="read_file", arguments={"path": "a.py"})]},
            {"content": "The retry logic lives in app/service.py:42."},
        ]
    )
    proxy = RecordingProxy()
    runner = SubAgentRunner(
        provider=provider,
        model="m",
        tool_proxy=proxy,
        read_only_tools=["search_code", "read_file"],
        max_steps=4,
    )
    result = asyncio.run(runner.run("Find where retries are implemented"))
    assert result.error is None
    assert result.steps == 2
    assert "retry logic" in result.summary
    assert result.tokens == 30  # 2 child calls * 15
    # child used the read-only tool through the shared proxy
    assert proxy.calls == [("read_file", {"path": "a.py"})]
    # child saw its own system prompt and only read-only tool schemas
    first_request = provider.calls[0]
    assert "read-only research sub-agent" in first_request.messages[0].content
    tool_names = {t["function"]["name"] for t in first_request.tools}
    assert tool_names == {"search_code", "read_file"}


def test_subagent_blocks_write_tools_and_cannot_spawn_children():
    provider = ScriptedProvider(
        [
            {"content": "", "tool_calls": [ToolCall(id="c1", name="edit_file", arguments={"path": "a.py", "new_str": "x"})]},
            {"content": "Done."},
        ]
    )
    proxy = RecordingProxy()
    runner = SubAgentRunner(
        provider=provider,
        model="m",
        tool_proxy=proxy,
        read_only_tools=["search_code", "read_file"],
        max_steps=3,
    )
    asyncio.run(runner.run("try to edit"))
    # write tool was never dispatched to the proxy
    assert proxy.calls == []
    # the second child call carried the tool error back to the model
    history = provider.calls[1].messages
    tool_messages = [m for m in history if m.role == "tool"]
    assert tool_messages and "not available to a read-only sub-agent" in tool_messages[-1].content


def test_spawn_agent_tool_is_exposed_only_when_profile_enables_it(tmp_path):
    from agentrun.harness import resolve_harness
    from agentrun.prompts import tools_for_provider
    from tests.test_harness import _cfg, _settings

    settings = _settings()
    rt = resolve_harness(_cfg({"harness": {"profile": "coding_strict"}}), settings)
    assert rt.subagent_enabled is False
    profile = ProviderProfile(name="m", type="mock", model="m", supports_tools=True)
    names = {t["function"]["name"] for t in tools_for_provider(profile, include_plan=True, include_subagent=False)}
    assert SPAWN_AGENT_TOOL_NAME not in names
    names_on = {t["function"]["name"] for t in tools_for_provider(profile, include_plan=True, include_subagent=True)}
    assert SPAWN_AGENT_TOOL_NAME in names_on


def test_spawn_result_json_truncates_long_summary():
    from agentrun.harness.subagent import SubAgentResult

    out = json.loads(spawn_result_json(SubAgentResult(summary="x" * 9000, steps=2, tokens=20), max_chars=500))
    assert out["ok"] is True
    assert len(out["summary"]) < 600
    assert "truncated" in out["summary"]


def test_subagent_allowlist_cannot_be_widened_to_spawn_or_write_tools():
    from agentrun.harness.subagent import CHILD_ALLOWED_TOOLS

    provider = ScriptedProvider([{"content": "nothing to do"}])
    proxy = RecordingProxy()
    # caller tries to grant spawn_agent / edit_file / run_command: must be ignored
    runner = SubAgentRunner(
        provider=provider,
        model="m",
        tool_proxy=proxy,
        read_only_tools=["search_code", "read_file", "spawn_agent", "edit_file", "run_command"],
        max_steps=2,
    )
    assert set(runner.read_only_tools) == set(CHILD_ALLOWED_TOOLS)
    assert "spawn_agent" not in runner.read_only_tools
    asyncio.run(runner.run("find something"))
    tool_names = {t["function"]["name"] for t in provider.calls[0].tools}
    assert tool_names == {"search_code", "read_file"}
    assert "spawn_agent" not in tool_names
