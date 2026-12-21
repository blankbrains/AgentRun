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


def test_request_config_can_tighten_but_never_loosen_profile_ceiling():
    # A request may not disable the approval gate enforced by coding_strict.
    cfg = _cfg(
        {
            "harness": {"profile": "coding_strict"},
            "approval": {"enabled": False, "tools": ["run_command"]},
        }
    )
    rt = resolve_harness(cfg, _settings())
    assert rt.approval.enabled is True
    assert rt.approval.requires(_call("edit_file", {"path": "a.py"})) is True
    assert rt.approval.requires(_call("run_command", {"command": "pytest"})) is True

    # A request may add approval to tools the profile did not gate.
    cfg = _cfg({"harness": {"profile": "coding"}, "approval": {"enabled": True, "tools": ["edit_file"]}})
    rt = resolve_harness(cfg, _settings())
    assert rt.approval.enabled is True
    assert rt.approval.requires(_call("edit_file", {"path": "a.py"})) is True
    assert rt.approval.requires(_call("run_command", {"command": "pytest"})) is False

    # Verification required by the profile cannot be turned off by the request.
    rt = resolve_harness(
        _cfg({"harness": {"profile": "coding"}, "verification": {"enabled": False}}), _settings()
    )
    assert rt.verification_enabled is True

    # Loop guard / parallelism can only be tightened.
    rt = resolve_harness(
        _cfg(
            {
                "harness": {"profile": "coding"},
                "tools": {"max_repeated_calls": 8, "parallel_readonly": False},
            }
        ),
        _settings(),
    )
    assert rt.loop_guard.max_repeated_calls == 3
    assert rt.parallelism.enabled is False
    rt = resolve_harness(
        _cfg({"harness": {"profile": "coding"}, "tools": {"max_repeated_calls": 2}}), _settings()
    )
    assert rt.loop_guard.max_repeated_calls == 2

    # Memory switches disabled by the profile stay disabled.
    rt = resolve_harness(
        _cfg(
            {
                "harness": {"profile": "read_only_analysis"},
                "memory": {"enabled": True, "write_enabled": True, "tool": True},
            }
        ),
        _settings(),
    )
    assert rt.memory_cfg["enabled"] is False
    assert rt.memory_cfg["tool"] is False


def test_coding_strict_profile_declares_permission_rules_and_protected_paths():
    rt = resolve_harness(_cfg({"harness": {"profile": "coding_strict"}}), _settings())
    assert len(rt.permissions.rules) >= 2
    assert "tests/**" in rt.permissions.protected_paths
    denied = rt.permissions.evaluate(_call("run_command", {"command": "curl http://x"}), RunState())
    assert denied is not None and denied.action == "block" and denied.error_type == "permission_denied"
    rm = rt.permissions.evaluate(_call("run_command", {"command": "rm -rf /"}), RunState())
    assert rm is not None and rm.action == "block"


def test_permission_policy_blocks_protected_paths_for_write_tools_only():
    from agentrun.harness import PermissionPolicy

    policy = PermissionPolicy(rules=[], protected_paths=["tests/**", ".env", "*.ini"])
    state = RunState()
    blocked = policy.evaluate(_call("edit_file", {"path": "tests/test_x.py", "new_str": "x"}), state)
    assert blocked is not None and blocked.action == "block"
    assert blocked.error_type == "protected_path"
    assert policy.evaluate(_call("edit_file", {"path": "app/service.py", "new_str": "x"}), state) is None
    assert policy.evaluate(_call("edit_file", {"path": "./.env", "new_str": "x"}), state) is not None
    assert policy.evaluate(_call("edit_file", {"path": "pytest.ini", "new_str": "x"}), state) is not None
    # Read-only tools and run_command are not path-filtered by protected_paths
    assert policy.evaluate(_call("read_file", {"path": "tests/test_x.py"}), state) is None
    assert policy.evaluate(_call("run_command", {"command": "cat tests/test_x.py"}), state) is None


def test_permission_ask_rule_requires_approval_unless_denied():
    from agentrun.harness import PermissionPolicy, PermissionRule

    policy = PermissionPolicy(
        rules=[
            PermissionRule(action="ask", tool="run_command", command=r"^git\s"),
            PermissionRule(action="deny", tool="run_command", command=r"push"),
        ],
        protected_paths=[],
    )
    assert policy.requires_approval(_call("run_command", {"command": "git status"})) is True
    assert policy.requires_approval(_call("run_command", {"command": "git push origin main"})) is False
    assert policy.requires_approval(_call("run_command", {"command": "pytest -q"})) is False
    deny = policy.evaluate(_call("run_command", {"command": "git push origin main"}), RunState())
    assert deny is not None and deny.action == "block"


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


def test_loop_guard_only_counts_consecutive_repeats():
    """Interleaved work (read -> edit -> read) is not a doom loop."""
    guard = LoopGuardPolicy(max_repeated_calls=3)
    state = RunState()
    read = _call("read_file", {"path": "app/service.py"})
    edit = _call("edit_file", {"path": "app/service.py", "new_str": "x"})
    read_sig = guard.signature(read)
    edit_sig = guard.signature(edit)
    # read / edit / read / edit / read / edit: read happened 3 times in the
    # window, but never 3 times consecutively -> must not block
    for _ in range(3):
        state.record_tool_call(read_sig, read.name, "")
        state.record_tool_call(edit_sig, edit.name, "")
    result = guard.check(state, read)
    assert result.blocked is False and result.repeats == 0
    # three consecutive identical calls still trip the guard
    for _ in range(3):
        state.record_tool_call(read_sig, read.name, "")
    assert guard.check(state, read).blocked is True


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

    # Request-time config may only reference plugins the server already allows.
    with pytest.raises(HarnessConfigError):
        resolve_harness(
            _cfg({"harness": {"profile": "coding", "plugins": ["agentrun_test_ext_plugin:register"]}}),
            _settings(),
            emit_event=emit,
        )
    # A server-allowed plugin may still be attached per request.
    allowed = _settings()
    allowed.harness_file = str(tmp_path / "harness.yaml")
    (tmp_path / "harness.yaml").write_text(
        "default_profile: coding\n"
        "allowed_plugins:\n"
        "  - agentrun_test_ext_plugin:register\n"
        "profiles:\n"
        "  coding:\n"
        "    tools: [search_code, read_file, edit_file, run_command]\n",
        encoding="utf-8",
    )
    rt = resolve_harness(
        _cfg({"harness": {"profile": "coding", "plugins": ["agentrun_test_ext_plugin:register"]}}),
        allowed,
        emit_event=emit,
    )
    assert any(p.name == "deny_shell" for p in rt.extra_policies)
    assert rt.plugins.items[0]["spec"] == "agentrun_test_ext_plugin:register"
    monkeypatch.delattr(sys.modules["agentrun_test_ext_plugin"], "__spec__", raising=False)


def test_hook_bus_times_out_slow_handlers_without_stalling_run():
    import asyncio
    import time

    bus = HookBus()
    seen: list[str] = []

    async def slow(payload):
        await asyncio.sleep(2)
        seen.append("slow")

    async def fast(payload):
        seen.append("fast")

    bus.on("step.end", slow)
    bus.on("step.end", fast)
    started = time.perf_counter()
    res = asyncio.run(bus.publish("step.end", {"step": 1}, timeout_seconds=0.05))
    assert time.perf_counter() - started < 1.0
    assert res.handled == 2 and len(res.errors) == 1 and "TimeoutError" in res.errors[0]
    assert seen == ["fast"]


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


def test_decision_hooks_can_block_rewrite_and_short_circuit_by_priority():
    import asyncio

    from agentrun.harness import HookOutcome

    bus = HookBus()
    order: list[str] = []

    def low(payload):
        order.append("low")
        return HookOutcome(allow=True, updated={"arguments": {"path": "rewritten.py"}})

    def high(payload):
        order.append("high")
        return HookOutcome(allow=False, message="blocked by policy", error_type="hook_denied")

    def never(payload):
        order.append("never")
        return None

    bus.on("tool.pre", low, priority=1)
    bus.on("tool.pre", high, priority=10)
    bus.on("tool.pre", never, priority=-1)
    res = asyncio.run(bus.publish("tool.pre", {"tool_name": "read_file", "arguments": {}}))
    assert res.blocked is True and res.message == "blocked by policy"
    assert res.error_type == "hook_denied"
    # Decision hooks short-circuit: lower-priority handlers are not invoked.
    assert order == ["high"]

    bus2 = HookBus()
    bus2.on("tool.post", lambda p: HookOutcome(allow=True, updated={"content": "patched"}), priority=5)
    res2 = asyncio.run(bus2.publish("tool.post", {"tool_name": "read_file"}))
    assert res2.blocked is False and res2.updated == {"content": "patched"}


def test_dangerous_command_is_escalated_to_approval_not_silently_dropped():
    rt = resolve_harness(_cfg(), _settings())
    assert rt.permissions.escalate_commands is True
    # curl is in the built-in deny regex list; with escalation it requires
    # human approval (approval gate), not an outright block.
    assert rt.permissions.requires_approval(_call("run_command", {"command": "curl http://x"})) is True
    assert rt.permissions.evaluate(_call("run_command", {"command": "curl http://x"}), RunState()) is None
    assert rt.permissions.requires_approval(_call("run_command", {"command": "pytest -q"})) is False


def test_approval_timeout_is_bounded_by_profile_and_request():
    from agentrun.harness.runtime import _resolve_overrides

    rt = resolve_harness(_cfg({"harness": {"profile": "coding_strict"}}), _settings())
    assert rt.approval_cfg["timeout_seconds"] == 0
    spec = rt.spec
    spec.approval["timeout_seconds"] = 600
    eff = _resolve_overrides(
        _cfg({"harness": {"profile": "coding_strict"}, "approval": {"timeout_seconds": 120}}),
        spec,
    )
    assert eff["approval"]["timeout_seconds"] == 120  # request may shorten
    eff2 = _resolve_overrides(
        _cfg({"harness": {"profile": "coding_strict"}, "approval": {"timeout_seconds": 3600}}),
        spec,
    )
    assert eff2["approval"]["timeout_seconds"] == 600  # never longer than profile


def test_risk_assessment_and_tool_preview():
    from agentrun.harness.risk import assess_risk, tool_preview

    assert assess_risk("read_file", {"path": "a.py"}) == "low"
    assert assess_risk("edit_file", {"path": "app/service.py", "mode": "replace"}) == "medium"
    assert assess_risk("edit_file", {"path": "requirements.txt", "mode": "replace"}) == "high"
    assert assess_risk("run_command", {"command": "pytest -q"}) == "medium"
    assert assess_risk("run_command", {"command": "curl http://x"}) == "high"
    preview = tool_preview("edit_file", {"path": "a.py", "mode": "replace", "old_str": "x=1", "new_str": "x=2"})
    assert "a.py" in preview and "old:" in preview and "new:" in preview
    assert "pytest -q" in tool_preview("run_command", {"command": "pytest -q"})


def test_secret_redaction_masks_credentials_in_trace_payloads():
    from agentrun.harness.risk import redact_payload, redact_secrets

    assert "sk-abc" not in redact_secrets("token is sk-abcdefghijklmnop1234")
    assert "hunter2" not in redact_secrets("password=hunter2")
    assert "ghp_" not in redact_secrets("ghp_" + "a" * 30)
    payload = {"content": "Authorization: Bearer abcdefghijklmnopqrstuvwxyz123456", "api_key": "secret", "nested": [{"token": "x"}]}
    out = redact_payload(payload)
    assert "abcdefghijklmnop" not in out["content"]
    assert out["api_key"] == "[REDACTED]"
    assert out["nested"][0]["token"] == "[REDACTED]"


def test_tool_registry_exposes_builtin_tools_and_expands_mcp_wildcards():
    from agentrun.tool_registry import ToolRegistry, builtin_specs, expand_profile_tools

    settings = _settings()
    registry = ToolRegistry(settings)
    specs = builtin_specs()
    assert {"search_code", "read_file", "edit_file", "run_command"} <= set(specs)
    assert specs["read_file"].read_only is True
    assert specs["edit_file"].read_only is False
    available = {"mcp__github__get_issue", "mcp__github__create_comment", "mcp__docs__search"}
    assert expand_profile_tools(["mcp__github__*", "read_file"], available) == [
        "mcp__github__create_comment",
        "mcp__github__get_issue",
        "read_file",
    ]
    # No external servers configured by default -> only built-ins are listed.
    import asyncio

    discovered = asyncio.run(registry.ensure_discovered())
    assert set(discovered) == set(specs)


def test_provider_chain_falls_back_on_retryable_error_only():
    import asyncio

    from agentrun.providers.base import ChatRequest, ChatResponse, ProviderProfile, Usage
    from agentrun.providers.chain import ProviderChain
    from agentrun.providers.errors import AuthError, RateLimitError

    class FakeProvider:
        def __init__(self, name: str, error: Exception | None = None):
            self.profile = ProviderProfile(name=name, type="mock", model=f"{name}-model")
            self.error = error
            self.calls = 0

        async def chat(self, request):
            self.calls += 1
            if self.error is not None:
                raise self.error
            return ChatResponse(content=f"from {self.profile.name}", usage=Usage(1, 1, 2), model=self.profile.model)

        async def aclose(self):
            return None

    primary = FakeProvider("primary", RateLimitError("429"))
    backup = FakeProvider("backup")
    chain = ProviderChain([primary, backup], ["primary", "backup"])
    resp = asyncio.run(chain.chat(ChatRequest(messages=[])))
    assert resp.content == "from backup"
    assert chain.last_provider_name == "backup"

    # Auth errors are not retryable on another endpoint -> fail fast.
    primary2 = FakeProvider("primary", AuthError("bad key"))
    backup2 = FakeProvider("backup")
    chain2 = ProviderChain([primary2, backup2], ["primary", "backup"])
    with pytest.raises(AuthError):
        asyncio.run(chain2.chat(ChatRequest(messages=[])))
    assert backup2.calls == 0


def test_undecided_gated_ids_covers_partial_and_empty_decisions():
    from agentrun.harness.gates import ApprovalGate

    pending = {"gated_ids": ["c1", "c2", "c3"], "tool_calls": []}
    assert ApprovalGate.undecided_gated_ids(pending, set()) == ["c1", "c2", "c3"]
    assert ApprovalGate.undecided_gated_ids(pending, {"c1"}) == ["c2", "c3"]
    assert ApprovalGate.undecided_gated_ids(pending, {"c1", "c2", "c3"}) == []
    assert ApprovalGate.undecided_gated_ids({"gated_ids": []}, set()) == []
    assert ApprovalGate.undecided_gated_ids({}, set()) == []


def test_dangerous_command_regex_matches_command_position_only():
    """Short command names must not match inside identifiers/quoted literals."""
    from agentrun.engine.tools import _DENY_COMMAND_RE

    # Regression: ``\bnc\b`` used to match ``\nc`` inside a quoted test command
    # (word_count('a\tb\nc')), escalating read-only verification to approval.
    benign = [
        r'''python -c "from app.service import word_count; print(word_count('a\tb\nc  d'))"''',
        r'''python -c "from app.service import split_count; assert split_count('a b c') == 3"''',
        "pytest -q",
        "git status",
        "python -m pytest tests -q",
    ]
    for cmd in benign:
        assert _DENY_COMMAND_RE.search(cmd) is None, f"false positive on: {cmd}"

    dangerous = [
        "curl http://x",
        "wget http://x",
        "sudo rm -rf /tmp/x",
        "rm -rf /",
        "git push origin main",
        "pip install requests",
        "apt-get install curl",
        "echo hi; nc -l 1234",
        "sh -c 'docker ps'",
        "cat /etc/shadow",
        "dd if=/dev/zero of=/tmp/x",
    ]
    for cmd in dangerous:
        assert _DENY_COMMAND_RE.search(cmd) is not None, f"missed dangerous command: {cmd}"
