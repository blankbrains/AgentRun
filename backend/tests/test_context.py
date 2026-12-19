from __future__ import annotations

import json

from agentrun.context.manager import ContextManager, estimate_tools_tokens
from agentrun.providers.base import Message, ProviderProfile
from agentrun.runtime_config import normalize_run_config


def _profile(context_window: int = 8192, max_output: int = 1024) -> ProviderProfile:
    return ProviderProfile(name="test", type="mock", model="mock", context_window=context_window, max_output_tokens=max_output)


def _long_tool_round(step: int, size: int = 3000) -> list[Message]:
    call = [{"id": f"call_{step}", "name": "read_file", "arguments": {"path": "app/service.py"}}]
    assistant = Message(
        role="assistant",
        content="",
        tool_calls=[
            __import__("agentrun.providers.base", fromlist=["ToolCall"]).ToolCall(
                id=f"call_{step}", name="read_file", arguments={"path": "app/service.py"}
            )
        ],
    )
    tool = Message(role="tool", tool_call_id=f"call_{step}", name="read_file", content=("line of code " * size))
    final = Message(role="assistant", content=f"Step {step} analysis complete.")
    return [assistant, tool, final]


def _base_messages() -> list[Message]:
    return [Message(role="system", content="You are a coding agent."), Message(role="user", content="Fix the bug.")]


def test_tier1_truncates_large_tool_output():
    cfg = normalize_run_config({"context": {"strategy": "optimized", "max_context_tokens": 30000}})
    messages = _base_messages() + _long_tool_round(0)
    result = ContextManager(cfg, _profile()).build(messages, None)
    assert result.stats.truncated_tool_outputs >= 1
    tool_msgs = [m for m in result.messages if m.role == "tool"]
    assert len(tool_msgs) == 1
    assert "truncated" in tool_msgs[0].content
    assert len(tool_msgs[0].content) < len(messages[3].content)
    assert result.stats.after_tokens <= result.stats.budget_tokens


def test_naive_strategy_does_not_manage_context():
    cfg = normalize_run_config({"context": {"strategy": "naive", "max_context_tokens": 1000}})
    messages = _base_messages() + _long_tool_round(0)
    result = ContextManager(cfg, _profile()).build(messages, {"modified_files": ["app/service.py"]})
    assert result.stats.actions[0].startswith("naive")
    assert result.stats.truncated_tool_outputs == 0
    assert result.stats.reclaimed_rounds == 0
    assert result.stats.overflow_after is True
    assert len(result.messages) == len(messages)


def test_compaction_reclaims_whole_rounds_and_keeps_tool_pairing():
    cfg = normalize_run_config(
        {
            "context": {
                "strategy": "optimized",
                "max_context_tokens": 1500,
                "reserve_output_tokens": 256,
                "keep_recent_rounds": 1,
                "summary_token_budget": 300,
            }
        }
    )
    messages = _base_messages()
    for step in range(4):
        messages.extend(_long_tool_round(step, size=250))
    # current pending round should also survive pairing
    messages.append(
        Message(
            role="assistant",
            content="",
            tool_calls=[__import__("agentrun.providers.base", fromlist=["ToolCall"]).ToolCall(id="last", name="run_command", arguments={"command": "pytest -q"})],
        )
    )
    result = ContextManager(cfg, _profile()).build(messages, {"modified_files": ["app/service.py"], "steps_completed": 4})
    assert result.stats.reclaimed_rounds >= 1
    assert result.stats.compacted is True
    # validate OpenAI tool pairing invariant: every tool message follows an assistant tool_call with matching id
    open_calls: set[str] = set()
    for msg in result.messages:
        if msg.role == "assistant":
            open_calls = {c.id for c in msg.tool_calls}
            for call in msg.tool_calls:
                assert call.id
        elif msg.role == "tool":
            assert msg.tool_call_id in open_calls, "orphaned tool message after compaction"
        else:
            assert not open_calls, "assistant tool_calls without tool results"
    # state injection survives compaction
    system_content = result.messages[0].content
    assert "Runtime state" in system_content
    assert "app/service.py" in system_content
    assert "[Compacted history" in system_content


def test_within_budget_no_modification_when_small():
    cfg = normalize_run_config({"context": {"strategy": "optimized", "max_context_tokens": 8000}})
    messages = _base_messages() + _long_tool_round(0, size=5)
    before = [m.to_dict() for m in messages]
    result = ContextManager(cfg, _profile()).build(messages, None)
    assert [m.to_dict() for m in messages] == before, "canonical messages must not be mutated"
    assert result.stats.reclaimed_rounds == 0
    assert result.stats.truncated_tool_outputs == 0
    assert result.stats.after_tokens <= result.stats.budget_tokens


def test_state_recovery_injected_even_without_compaction():
    cfg = normalize_run_config({})
    state = {
        "modified_files": ["app/service.py"],
        "file_changes": [{"path": "app/service.py", "operation": "replace", "summary": "fixed"}],
        "last_verification": {"passed": False, "exit_code": 1, "output": "AssertionError"},
        "verification_failures": 1,
    }
    result = ContextManager(cfg, _profile()).build(_base_messages(), state)
    system = result.messages[0].content
    assert "last_verification: FAILED" in system
    assert "AssertionError" in system
    assert result.stats.state_recovered is True


def test_effective_budget_min_of_config_and_model_window():
    cfg = normalize_run_config({"context": {"max_context_tokens": 24000, "reserve_output_tokens": 2048}})
    manager = ContextManager(cfg, _profile(context_window=8192))
    assert manager.effective_budget() == 8192 - 2048
    manager2 = ContextManager(cfg, _profile(context_window=65536))
    assert manager2.effective_budget() == 24000


def test_estimate_tools_tokens_positive():
    tools = [{"type": "function", "function": {"name": "read_file", "description": "Read a file"}}]
    assert estimate_tools_tokens(tools) > 0
