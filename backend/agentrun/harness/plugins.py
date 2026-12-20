from __future__ import annotations

import importlib
import logging
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from .hooks import HookBus
from .policies import ToolPolicy
from .spec import HarnessConfigError, HarnessSpec

logger = logging.getLogger(__name__)

EmitEvent = Callable[[str, dict[str, Any]], Awaitable[None]]


@dataclass
class LoadedPlugins:
    items: list[dict[str, str]] = field(default_factory=list)
    policies: list[ToolPolicy] = field(default_factory=list)


@dataclass
class PluginContext:
    """Stable surface handed to out-of-tree harness plugins.

    A plugin is any importable module exposing ``register(ctx)`` and is referenced
    from configuration as ``"package.module:register"``. It can subscribe to
    lifecycle hooks, add tool policies and emit trace events -- all reversible and
    isolated from the core loop.
    """

    profile: HarnessSpec
    hooks: HookBus
    emit_event: EmitEvent
    _policies: list[ToolPolicy] = field(default_factory=list)
    _disposers: list[Callable[[], None]] = field(default_factory=list)

    def on(
        self, event: str, handler: Callable[[dict[str, Any]], Any], *, priority: int = 0
    ) -> Callable[[], None]:
        disposer = self.hooks.on(event, handler, priority=priority)
        self._disposers.append(disposer)
        return disposer

    def add_tool_policy(self, policy: ToolPolicy) -> None:
        self._policies.append(policy)

    def add_cleanup(self, fn: Callable[[], None]) -> None:
        self._disposers.append(fn)

    def dispose(self) -> None:
        for disposer in reversed(self._disposers):
            try:
                disposer()
            except Exception:  # pragma: no cover - defensive
                logger.debug("plugin disposer failed", exc_info=True)
        self._disposers.clear()


async def _noop_emit(event_type: str, payload: dict[str, Any]) -> None:
    return None


def load_plugins(
    specs: list[str],
    *,
    profile: HarnessSpec,
    hooks: HookBus,
    emit_event: EmitEvent | None = None,
) -> tuple[LoadedPlugins, PluginContext]:
    """Import and register each plugin spec (``module:attr``).

    Raises ``HarnessConfigError`` on import or registration failure so a typo in
    configuration fails loudly instead of silently dropping governance behavior.
    """
    loaded = LoadedPlugins()
    ctx = PluginContext(profile=profile, hooks=hooks, emit_event=emit_event or _noop_emit)
    seen: set[str] = set()
    for raw in specs:
        spec = str(raw).strip()
        if not spec or spec in seen:
            continue
        seen.add(spec)
        module_name, _, attr = spec.partition(":")
        attr = attr or "register"
        try:
            module = importlib.import_module(module_name)
        except Exception as exc:
            raise HarnessConfigError(
                f"failed to import harness plugin '{spec}': {type(exc).__name__}: {exc}"
            ) from exc
        entry = getattr(module, attr, None)
        if entry is None or not callable(entry):
            raise HarnessConfigError(f"harness plugin '{spec}' has no callable entry '{attr}'")
        try:
            entry(ctx)
        except Exception as exc:
            raise HarnessConfigError(
                f"harness plugin '{spec}' failed during register(): {type(exc).__name__}: {exc}"
            ) from exc
        loaded.items.append({"spec": spec, "module": module_name, "entry": attr})
    loaded.policies = list(ctx._policies)
    return loaded, ctx
