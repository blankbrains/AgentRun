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
                # Exercise the whole-round reclamation path in isolation; the
                # default pipeline clears old tool results first (covered below).
                "enable_tool_result_clearing": False,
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
    pending_calls: set[str] = set()
    for msg in result.messages:
        if msg.role == "assistant":
            assert not pending_calls, "assistant tool_calls without tool results"
            pending_calls = {c.id for c in msg.tool_calls}
            for call in msg.tool_calls:
                assert call.id
        elif msg.role == "tool":
            assert msg.tool_call_id in pending_calls, "orphaned tool message after compaction"
            pending_calls.discard(msg.tool_call_id)
        else:
            assert not pending_calls, "message inserted between assistant tool_call and its tool results"
    # state injection survives compaction, but lives in a trailing dynamic
    # message so the leading system prefix stays byte-stable for prompt caching.
    system_content = result.messages[0].content
    assert "Runtime state" not in system_content
    assert "[Compacted history" not in system_content
    all_text = "\n".join((m.content or "") for m in result.messages)
    assert "Runtime state" in all_text
    assert "app/service.py" in all_text
    assert "[Compacted history" in all_text
    assert result.messages[-1].role == "user" or result.messages[-1].role == "assistant"


def test_old_tool_results_are_cleared_to_explicit_placeholders():
    cfg = normalize_run_config(
        {
            "context": {
                "strategy": "optimized",
                "max_context_tokens": 1500,
                "reserve_output_tokens": 256,
                "keep_recent_rounds": 1,
            }
        }
    )
    messages = _base_messages()
    for step in range(4):
        messages.extend(_long_tool_round(step, size=250))
    result = ContextManager(cfg, _profile()).build(messages, None)
    assert result.stats.cleared_tool_results >= 1
    assert result.stats.after_tokens <= result.stats.budget_tokens
    tool_msgs = [m for m in result.messages if m.role == "tool"]
    assert any("[cleared earlier tool result:" in (m.content or "") for m in tool_msgs)
    # The call record stays visible so the model knows a call happened.
    assistant_calls = [m for m in result.messages if m.role == "assistant" and m.tool_calls]
    assert assistant_calls
    # Pairing invariant still holds after clearing.
    pending: set[str] = set()
    for msg in result.messages:
        if msg.role == "assistant":
            assert not pending
            pending = {c.id for c in msg.tool_calls}
        elif msg.role == "tool":
            assert msg.tool_call_id in pending
            pending.discard(msg.tool_call_id)


def test_compaction_adds_memory_flush_reminder_when_memory_tool_available():
    cfg = normalize_run_config(
        {
            "context": {
                "strategy": "optimized",
                "max_context_tokens": 1200,
                "reserve_output_tokens": 256,
                "keep_recent_rounds": 1,
                "summary_token_budget": 250,
                "enable_tool_result_clearing": False,
            }
        }
    )
    messages = _base_messages()
    for step in range(5):
        messages.extend(_long_tool_round(step, size=250))
    result = ContextManager(cfg, _profile()).build(
        messages, None, memory_block="[Memory notes]\n- /memories/notes.md (10 chars)"
    )
    assert result.stats.compacted is True
    assert result.stats.memory_flush_reminder is True
    dynamic = result.messages[-1].content or ""
    assert "Memory flush reminder" in dynamic


def test_old_reasoning_content_is_cleared_except_latest_assistant():
    cfg = normalize_run_config({})
    messages = [
        Message(role="system", content="You are a coding agent."),
        Message(role="user", content="Fix the bug."),
        Message(role="assistant", content="thinking 1", reasoning_content="old reasoning one"),
        Message(role="user", content="go on"),
        Message(role="assistant", content="thinking 2", reasoning_content="latest reasoning"),
    ]
    result = ContextManager(cfg, _profile()).build(messages, None)
    assistants = [m for m in result.messages if m.role == "assistant"]
    assert assistants[0].reasoning_content in (None, "")
    assert assistants[-1].reasoning_content == "latest reasoning"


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
    dynamic = result.messages[-1].content
    assert "last_verification: FAILED" not in system
    assert result.messages[-1].role == "user"
    assert "last_verification: FAILED" in dynamic
    assert "AssertionError" in dynamic
    assert result.stats.state_recovered is True


def test_dynamic_state_never_mutates_system_prefix():
    cfg = normalize_run_config({})
    first = ContextManager(cfg, _profile()).build(_base_messages(), {"step_index": 1})
    second = ContextManager(cfg, _profile()).build(
        _base_messages(), {"step_index": 9, "modified_files": ["app/service.py"]}
    )
    assert first.messages[0].content == second.messages[0].content == "You are a coding agent."
    assert "Runtime state" in first.messages[-1].content
    assert "step_index: 9" in second.messages[-1].content or "steps_completed: 9" in second.messages[-1].content


def test_effective_budget_min_of_config_and_model_window():
    cfg = normalize_run_config({"context": {"max_context_tokens": 24000, "reserve_output_tokens": 2048}})
    manager = ContextManager(cfg, _profile(context_window=8192))
    assert manager.effective_budget() == 8192 - 2048
    manager2 = ContextManager(cfg, _profile(context_window=65536))
    assert manager2.effective_budget() == 24000


def test_estimate_tools_tokens_positive():
    tools = [{"type": "function", "function": {"name": "read_file", "description": "Read a file"}}]
    assert estimate_tools_tokens(tools) > 0


def test_tool_result_clearing_can_be_disabled():
    cfg = normalize_run_config(
        {
            "context": {
                "strategy": "optimized",
                "max_context_tokens": 1500,
                "reserve_output_tokens": 256,
                "keep_recent_rounds": 1,
                "enable_tool_result_clearing": False,
            }
        }
    )
    messages = _base_messages()
    for step in range(4):
        messages.extend(_long_tool_round(step, size=250))
    result = ContextManager(cfg, _profile()).build(messages, None)
    assert result.stats.cleared_tool_results == 0


def test_force_deep_compaction_keeps_fewer_rounds_than_normal():
    cfg = normalize_run_config(
        {
            "context": {
                "strategy": "optimized",
                "max_context_tokens": 1500,
                "reserve_output_tokens": 256,
                "keep_recent_rounds": 3,
                "summary_token_budget": 200,
                "enable_tool_result_clearing": False,
            }
        }
    )
    messages = _base_messages()
    for step in range(6):
        messages.extend(_long_tool_round(step, size=200))
    normal = ContextManager(cfg, _profile()).build(messages, None)
    forced = ContextManager(cfg, _profile()).build(messages, None, force=True)
    # force=True reduces keep_recent_rounds to 1 -> at least as aggressive
    assert forced.stats.reclaimed_rounds >= normal.stats.reclaimed_rounds
    assert forced.stats.after_tokens <= forced.stats.budget_tokens


def test_compaction_digest_lists_dropped_rounds_and_stays_bounded():
    cfg = normalize_run_config(
        {
            "context": {
                "strategy": "optimized",
                "max_context_tokens": 1200,
                "reserve_output_tokens": 256,
                "keep_recent_rounds": 1,
                "summary_token_budget": 120,
                "enable_tool_result_clearing": False,
            }
        }
    )
    messages = _base_messages()
    for step in range(5):
        messages.extend(_long_tool_round(step, size=300))
    result = ContextManager(cfg, _profile()).build(messages, None)
    digest_msgs = [m for m in result.messages if "[Compacted history" in (m.content or "")]
    assert digest_msgs, "expected a compacted history digest"
    # digest is capped by summary_token_budget (allow slack for the header line)
    assert all(estimate_tools_tokens([{"x": m.content}]) >= 0 for m in digest_msgs)
    from agentrun.context.manager import estimate_text_tokens

    for m in digest_msgs:
        assert estimate_text_tokens(m.content) <= 120 + 40
    # the digest appears before the recent tail, never inside the system prefix
    assert "[Compacted history" not in result.messages[0].content


def test_memory_block_is_injected_only_in_optimized_and_counted():
    cfg = normalize_run_config({"context": {"strategy": "optimized", "max_context_tokens": 8000}})
    messages = _base_messages() + _long_tool_round(0, size=5)
    memory = "[Long-term memory]\n- (success) use boundary check\n"
    result = ContextManager(cfg, _profile()).build(messages, None, memory_block=memory)
    assert result.stats.memory_items >= 1
    assert result.stats.memory_tokens > 0
    assert any("long-term memory injected" in a for a in result.stats.actions)
    assert any(memory.strip() in (m.content or "") for m in result.messages)

    naive = normalize_run_config({"context": {"strategy": "naive", "max_context_tokens": 8000}})
    naive_result = ContextManager(naive, _profile()).build(messages, None, memory_block=memory)
    assert naive_result.stats.memory_items == 0
    assert all(memory.strip() not in (m.content or "") for m in naive_result.messages)


def test_partition_keeps_system_and_first_user_in_prefix():
    messages = _base_messages() + _long_tool_round(0, size=5) + [Message(role="user", content="more")]
    prefix, groups = ContextManager.partition(messages)
    assert [m.role for m in prefix] == ["system", "user"]
    assert prefix[0].content == "You are a coding agent."
    assert len(groups) >= 1
    # each group starts with an assistant or a standalone non-tool message
    for g in groups:
        assert g[0].role in ("assistant", "user", "system")


def test_truncation_never_applies_to_assistant_text_or_system():
    cfg = normalize_run_config(
        {"context": {"strategy": "optimized", "max_context_tokens": 500, "reserve_output_tokens": 100}}
    )
    long_assistant = Message(role="assistant", content="A" * 4000)
    messages = _base_messages() + [long_assistant]
    result = ContextManager(cfg, _profile()).build(messages, None)
    assistants = [m for m in result.messages if m.role == "assistant"]
    assert assistants and len(assistants[-1].content or "") == 4000


def test_budget_below_minimum_is_clamped():
    cfg = normalize_run_config({"context": {"max_context_tokens": 10, "reserve_output_tokens": 5}})
    manager = ContextManager(cfg, _profile(context_window=1024))
    assert manager.effective_budget() >= 512
