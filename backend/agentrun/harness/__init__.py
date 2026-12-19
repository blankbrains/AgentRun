"""AgentRun Harness layer.

A thin, composable governance shell around the minimal agent loop:

    Agent = Model + Harness
    Harness = Profile (declarative config) + Policies + Hooks + Plugins

Everything here is deliberately independent from business logic:

- ``spec.py``     declarative profile schema (tools, approval, guard, memory, prompt)
- ``policies.py`` small pure decision components (approval / loop guard / whitelist / parallelism)
- ``plan.py``     built-in plan tool executed inside the harness (never touches the sandbox)
- ``hooks.py``    lifecycle event bus with reversible registrations
- ``plugins.py``  stable plugin context so out-of-tree harness extensions can attach
- ``runtime.py``  profile loader (``config/harness.yaml``) + runtime assembly

The agent loop only orchestrates; all governance decisions live here, so switching a
business scenario means adding/changing a profile or a plugin, not editing the loop.
"""

from .hooks import HOOK_EVENTS, HookBus, HookResult
from .plan import PlanOutcome, PlanTool
from .policies import (
    ApprovalPolicy,
    LoopCheck,
    LoopGuardPolicy,
    ParallelismPolicy,
    ToolPolicy,
    ToolPolicyDecision,
    WhitelistPolicy,
)
from .plugins import LoadedPlugins, PluginContext, load_plugins
from .runtime import (
    HarnessRuntime,
    list_harness_profiles,
    resolve_harness,
)
from .spec import HarnessConfigError, HarnessSpec

__all__ = [
    "ApprovalPolicy",
    "HOOK_EVENTS",
    "HarnessConfigError",
    "HarnessRuntime",
    "HarnessSpec",
    "HookBus",
    "HookResult",
    "LoadedPlugins",
    "LoopCheck",
    "LoopGuardPolicy",
    "ParallelismPolicy",
    "PlanOutcome",
    "PlanTool",
    "PluginContext",
    "ToolPolicy",
    "ToolPolicyDecision",
    "WhitelistPolicy",
    "list_harness_profiles",
    "load_plugins",
    "resolve_harness",
]
