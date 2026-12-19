from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from agentrun.config import Settings
from agentrun.engine.state import RunState
from agentrun.harness import (
    HarnessConfigError,
    HookBus,
    PlanTool,
    PluginContext,
    LoopGuardPolicy,
    ToolPolicyDecision,
    list_harness_profiles,
    load_plugins,
    resolve_harness,
)
from agentrun.prompts import tools_for_provider
from agentrun.providers.base import ToolCall
from agentrun.runtime_config import normalize_run_config


def _settings() -> Settings:
    return Settings(_env_file=None)


def _cfg(overrides: dict | None = None) -> dict:
    return normalize_run_config(overrides or {})


def _call(name: str, arguments: dict | None = None, **kwargs) -> ToolCall:
    return ToolCall(id=kwargs.pop("id", "call-1"), name=name, arguments=arguments or {}, **kwargs)


def test_default_profile_is_coding_and_matches_legacy_defaults():
    rt = resolve_harness(_cfg(), _settings())
    assert rt.name == "coding"
    assert rt.allowed_tools == ("search_code", "read_file", "edit_file", "run_command")
    assert rt.planning_enabled is True
    assert rt.verification_enabled is True
    assert rt.memory_cfg["enabled"] is True
    assert rt.approval.enabled is False
    assert rt.max_loop_blocks == 3
    assert rt.parallelism.can_parallel(_call("read_file"), replay_mode=False) is True
    assert rt.parallelism.can_parallel(_call("edit_file"), replay_mode=False) is False
    assert rt.system_prompt.startswith("You are AgentRun, an autonomous software engineering agent")


def test_profile_registry_lists_all_profiles():
    data = list_harness_profiles(_settings())
    assert data["default"] == "coding"
    names = {p["name"] for p in data["profiles"]}
    assert {"coding", "coding_strict", "coding_audit", "read_only_analysis"} <= names


def test_coding_strict_profile_enables_approval_without_run_config():
    rt = resolve_harness(_cfg({"harness": {"profile": "coding_strict"}}), _settings())
    assert rt.approval.enabled is True
    assert rt.approval.requires(_call("edit_file", {"path": "a.py"})) is True
    assert rt.approval.requires(_call("run_command", {"command": "pytest"})) is True
    assert rt.approval.requires(_call("read_file", {"path": "a.py"})) is False
    # replay never asks for approval
    assert rt.approval.requires(_call("edit_file", {"path": "a.py"}), replay_mode=True) is False


def test_explicit_run_config_overrides_profile_defaults():
    cfg = _cfg(
        {
            "harness": {"profile": "coding_strict"},
            "approval": {"enabled": False, "tools": ["run_command"]},
        }
    )
    rt = resolve_harness(cfg, _settings())
    assert rt.approval.enabled is False
    assert rt.approval.requires(_call("edit_file", {"path": "a.py"})) is False


def test_read_only_analysis_profile_whitelists_and_disables_side_effects():
    rt = resolve_harness(_cfg({"harness": {"profile": "read_only_analysis"}}), _settings())
    assert rt.allowed_tools == ("search_code", "read_file")
    assert rt.planning_enabled is True
    assert rt.verification_enabled is False
    assert rt.memory_cfg["enabled"] is False
    assert "read-only" in rt.system_prompt
    state = RunState()
    blocked = rt.whitelist.evaluate(_call("edit_file", {"path": "a.py"}), state)
    assert blocked is not None and blocked.action == "block"
    assert blocked.error_type == "tool_not_allowed"
    assert rt.whitelist.evaluate(_call("read_file", {"path": "a.py"}), state) is None
    assert rt.whitelist.evaluate(_call("update_plan", {"steps": []}), state) is None


def test_harness_config_errors_are_loud():
    with pytest.raises(HarnessConfigError):
        resolve_harness(_cfg({"harness": {"profile": "does-not-exist"}}), _settings())
    with pytest.raises(HarnessConfigError):
        resolve_harness(
            _cfg({"harness": {"profile": "coding", "plugins": ["no_such_module_xyz:register"]}}),
            _settings(),
        )


def test_tools_for_provider_filters_by_profile():
    dummy = SimpleNamespace(supports_tools=True)
    all_tools = tools_for_provider(dummy, include_plan=True, allowed_tools=None)
    assert len(all_tools) == 5
    filtered = tools_for_provider(
        dummy, include_plan=True, allowed_tools=("search_code", "read_file")
    )
    assert [t["function"]["name"] for t in filtered] == ["search_code", "read_file", "update_plan"]
    no_plan = tools_for_provider(
        dummy, include_plan=False, allowed_tools=("read_file",)
    )
    assert [t["function"]["name"] for t in no_plan] == ["read_file"]


def test_plan_tool_validation_and_update():
    tool = PlanTool()
    state = RunState()
    empty = tool.execute(state, _call("update_plan", {"steps": []}))
    assert empty.result.is_error and not empty.updated
    bad_status = tool.execute(
        state,
        _call("update_plan", {"steps": [{"title": "x", "status": "blocked"}]}),
    )
    assert bad_status.result.is_error and state.plan_revision == 0
    good = tool.execute(
        state,
        _call(
            "update_plan",
            {"steps": [{"title": "Read code", "status": "in_progress"}, {"title": "Fix it", "status": "pending"}]},
        ),
    )
    assert good.updated and not good.result.is_error
    assert state.plan_revision == 1 and len(state.plan) == 2
    assert good.event_payload and good.event_payload["revision"] == 1


def test_loop_guard_policy_blocks_only_identical_repeats():
    guard = LoopGuardPolicy(max_repeated_calls=3)
    state = RunState()
    call = _call("read_file", {"path": "app/service.py"})
    sig = guard.signature(call)
    for _ in range(2):
        state.record_tool_call(sig, call.name, "")
    assert guard.check(state, call).blocked is False
    state.record_tool_call(sig, call.name, "")
    result = guard.check(state, call)
    assert result.blocked is True and result.repeats == 3
    other = _call("read_file", {"path": "app/other.py"})
    assert guard.check(state, other).blocked is False


def test_hook_bus_isolates_failures_and_supports_dispose():
    bus = HookBus()
    seen: list[str] = []

    async def ok(payload):
        seen.append("ok")

    async def boom(payload):
        raise RuntimeError("boom")

    dispose = bus.on("run.start", ok)
    bus.on("run.start", boom)

    import asyncio

    res = asyncio.run(bus.publish("run.start", {"step": 0}))
    assert res.handled == 2 and len(res.errors) == 1 and "boom" in res.errors[0]
    assert seen == ["ok"]
    dispose()
    assert len(bus.handlers_for("run.start")) == 1
    with pytest.raises(ValueError):
        bus.on("not.a.hook", ok)


def test_bundled_audit_plugin_emits_trace_event_and_loads_from_config():
    import asyncio

    events: list[tuple[str, dict]] = []

    async def emit(event_type: str, payload: dict) -> None:
        events.append((event_type, payload))

    cfg = _cfg({"harness": {"profile": "coding_audit"}})
    rt = resolve_harness(cfg, _settings(), emit_event=emit)
    assert rt.plugins.items and rt.plugins.items[0]["module"].endswith("audit_log")
    res = asyncio.run(rt.hooks.publish("run.start", {"step": 0, "profile": "coding"}))
    assert res.handled == 1 and not res.errors
    assert events and events[0][0] == "harness.plugin"
    assert events[0][1]["plugin"] == "audit_log" and events[0][1]["hook"] == "run.start"


def test_external_plugin_module_can_add_tool_policy(tmp_path, monkeypatch):
    plugin_file = tmp_path / "agentrun_test_ext_plugin.py"
    plugin_file.write_text(
        "class DenyShellPolicy:\n"
        "    name = 'deny_shell'\n"
        "    def evaluate(self, call, state):\n"
        "        from agentrun.harness.policies import ToolPolicyDecision\n"
        "        if call.name == 'run_command':\n"
        "            return ToolPolicyDecision(action='block', reason='shell disabled by plugin', error_type='plugin_denied')\n"
        "        return None\n"
        "\n"
        "def register(ctx):\n"
        "    ctx.add_tool_policy(DenyShellPolicy())\n"
        "    ctx.on('run.start', lambda payload: None)\n"
        "    ctx.add_cleanup(lambda: None)\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))

    async def emit(event_type: str, payload: dict) -> None:
        return None

    hooks = HookBus()
    loaded, ctx = load_plugins(
        ["agentrun_test_ext_plugin:register"],
        profile=resolve_harness(_cfg(), _settings()).spec,
        hooks=hooks,
        emit_event=emit,
    )
    assert len(loaded.policies) == 1
    decision = loaded.policies[0].evaluate(_call("run_command", {"command": "ls"}), RunState())
    assert isinstance(decision, ToolPolicyDecision)
    assert decision.action == "block" and decision.error_type == "plugin_denied"
    assert hooks.handlers_for("run.start")
    ctx.dispose()
    assert hooks.handlers_for("run.start") == []

    # The same plugin can be declared through run config without touching YAML.
    rt = resolve_harness(
        _cfg({"harness": {"profile": "coding", "plugins": ["agentrun_test_ext_plugin:register"]}}),
        _settings(),
        emit_event=emit,
    )
    assert any(p.name == "deny_shell" for p in rt.extra_policies)
    assert rt.plugins.items[0]["spec"] == "agentrun_test_ext_plugin:register"
    monkeypatch.delattr(sys.modules["agentrun_test_ext_plugin"], "__spec__", raising=False)


def test_plugin_context_is_minimal_stable_surface():
    ctx = PluginContext(
        profile=resolve_harness(_cfg(), _settings()).spec,
        hooks=HookBus(),
        emit_event=lambda *a, **k: None,  # type: ignore[arg-type]
    )
    disposer = ctx.on("step.end", lambda payload: None)
    ctx.add_cleanup(disposer)
    assert len(ctx.hooks.handlers_for("step.end")) == 1
    ctx.dispose()
    assert ctx.hooks.handlers_for("step.end") == []
