from __future__ import annotations

import asyncio
import inspect
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable

logger = logging.getLogger(__name__)

# Lifecycle hooks. Each one is fired by the engine at a well-defined point.
# Observation hooks (run.start, llm.response, ...) are read-mostly: handler
# failures are isolated and can never crash a run. Decision hooks
# (tool.pre / tool.post / stop_check) may return a HookOutcome to block or
# rewrite a tool call / result.
HOOK_EVENTS: tuple[str, ...] = (
    "run.start",
    "context.built",
    "llm.request",
    "llm.response",
    "tool.before",
    "tool.pre",
    "tool.after",
    "tool.post",
    "plan.updated",
    "approval.required",
    "verification.finished",
    "memory.updated",
    "step.end",
    "stop_check",
    "run.finish",
)

# Hooks whose handlers may veto or rewrite the action (Claude Code PreToolUse /
# PostToolUse semantics).
DECISION_HOOKS: frozenset[str] = frozenset({"tool.pre", "tool.post", "stop_check"})

HookHandler = Callable[[dict[str, Any]], Any]


@dataclass
class HookOutcome:
    """Optional return value of a decision hook handler.

    ``allow=False`` blocks the action (tool call or run completion);
    ``updated`` carries rewritten arguments (tool.pre) or result data
    (tool.post); ``message`` is surfaced to the model as feedback.
    """

    allow: bool = True
    updated: dict[str, Any] | None = None
    message: str = ""
    error_type: str = "hook_denied"


@dataclass
class HookResult:
    event: str
    handled: int = 0
    errors: list[str] = field(default_factory=list)
    blocked: bool = False
    message: str = ""
    error_type: str = ""
    updated: dict[str, Any] | None = None
    outcome: HookOutcome | None = None


@dataclass
class _Registration:
    handler: HookHandler
    priority: int


class HookBus:
    """Minimal in-process event bus with reversible registrations.

    ``on()`` returns a disposer, mirroring "registration is a reversible effect":
    when a plugin or session is torn down it can undo exactly what it added.
    Handlers run in descending priority order (default 0 = plugin order);
    decision hooks short-circuit as soon as one handler returns a blocking
    ``HookOutcome``.
    """

    def __init__(self) -> None:
        self._handlers: dict[str, list[_Registration]] = defaultdict(list)

    def on(
        self, event: str, handler: HookHandler, *, priority: int = 0
    ) -> Callable[[], None]:
        if event not in HOOK_EVENTS:
            raise ValueError(f"unknown harness hook '{event}' (known: {', '.join(HOOK_EVENTS)})")
        registration = _Registration(handler=handler, priority=int(priority))
        self._handlers[event].append(registration)
        self._handlers[event].sort(key=lambda item: item.priority, reverse=True)
        disposed = False

        def dispose() -> None:
            nonlocal disposed
            if disposed:
                return
            disposed = True
            try:
                self._handlers[event].remove(registration)
            except ValueError:
                pass

        return dispose

    def handlers_for(self, event: str) -> list[HookHandler]:
        return [item.handler for item in self._handlers.get(event, [])]

    def has_listeners(self, event: str) -> bool:
        return bool(self._handlers.get(event))

    def clear(self) -> None:
        self._handlers.clear()

    async def publish(
        self, event: str, payload: dict[str, Any], *, timeout_seconds: float = 5.0
    ) -> HookResult:
        """Run every handler for ``event`` sequentially; failures are isolated.

        Async handlers are bounded by ``timeout_seconds`` so a slow plugin can
        never stall the agent loop: a timeout is recorded in ``errors`` and the
        remaining handlers still run. For decision hooks the first blocking
        outcome short-circuits and is returned in ``blocked`` / ``message`` /
        ``updated``.
        """
        result = HookResult(event=event)
        decision_hook = event in DECISION_HOOKS
        for registration in list(self._handlers.get(event, [])):
            handler = registration.handler
            result.handled += 1
            try:
                outcome = handler(payload)
                if inspect.isawaitable(outcome):
                    outcome = await asyncio.wait_for(outcome, timeout=timeout_seconds)
            except asyncio.TimeoutError:
                message = f"TimeoutError: hook handler exceeded {timeout_seconds}s"
                result.errors.append(message)
                logger.warning("harness hook '%s' handler timed out after %ss", event, timeout_seconds)
                continue
            except Exception as exc:  # noqa: BLE001 - plugin failures must never break a run
                message = f"{type(exc).__name__}: {exc}"
                result.errors.append(message)
                logger.warning("harness hook '%s' handler failed: %s", event, message)
                continue
            if outcome is None or not isinstance(outcome, HookOutcome):
                continue
            result.outcome = outcome
            if outcome.message and not result.message:
                result.message = outcome.message
            if outcome.updated:
                merged = dict(result.updated or {})
                merged.update(outcome.updated)
                result.updated = merged
            if outcome.allow is False:
                result.blocked = True
                result.message = outcome.message or f"blocked by harness hook '{event}'"
                result.error_type = outcome.error_type or "hook_denied"
                if decision_hook:
                    break
        return result
