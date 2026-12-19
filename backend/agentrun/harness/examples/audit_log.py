"""Example out-of-tree harness plugin (also used as a template for new ones).

Enable it on any profile from configuration:

    profiles:
      coding_audit:
        ...
        plugins:
          - "agentrun.harness.examples.audit_log:register"

The plugin listens to lifecycle hooks and emits a lightweight trace event for each
one, so every attachment point can be inspected in the console timeline.
"""

from __future__ import annotations

from typing import Any

RECORDED_HOOKS = ("run.start", "tool.after", "verification.finished", "run.finish")


def register(ctx: Any) -> None:
    async def emit(hook_name: str, payload: dict[str, Any]) -> None:
        summary = {
            key: payload.get(key)
            for key in ("step", "status", "failure_reason", "passed", "tool_name", "is_error", "resumed")
            if key in payload
        }
        await ctx.emit_event(
            "harness.plugin",
            {
                "plugin": "audit_log",
                "hook": hook_name,
                "profile": ctx.profile.name,
                "summary": summary,
            },
        )

    for hook_name in RECORDED_HOOKS:

        async def handler(payload: dict[str, Any], _hook: str = hook_name) -> None:
            await emit(_hook, payload)

        ctx.on(hook_name, handler)
