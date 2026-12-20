from __future__ import annotations

import asyncio
import inspect
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable

logger = logging.getLogger(__name__)

# Lifecycle hooks. Each one is fired by the engine at a well-defined point and is
# deliberately read-mostly: handlers observe payloads and may emit their own trace
# events, but they can never crash or block the run (errors are isolated).
HOOK_EVENTS: tuple[str, ...] = (
    "run.start",
    "context.built",
    "llm.request",
    "llm.response",
    "tool.before",
    "tool.after",
    "plan.updated",
    "approval.required",
    "verification.finished",
    "memory.updated",
    "step.end",
    "run.finish",
)

HookHandler = Callable[[dict[str, Any]], Any]


@dataclass
class HookResult:
    event: str
    handled: int = 0
    errors: list[str] = field(default_factory=list)


class HookBus:
    """Minimal in-process event bus with reversible registrations.

    ``on()`` returns a disposer, mirroring "registration is a reversible effect":
    when a plugin or session is torn down it can undo exactly what it added.
    """

    def __init__(self) -> None:
        self._handlers: dict[str, list[HookHandler]] = defaultdict(list)

    def on(self, event: str, handler: HookHandler) -> Callable[[], None]:
        if event not in HOOK_EVENTS:
            raise ValueError(f"unknown harness hook '{event}' (known: {', '.join(HOOK_EVENTS)})")
        self._handlers[event].append(handler)
        disposed = False

        def dispose() -> None:
            nonlocal disposed
            if disposed:
                return
            disposed = True
            try:
                self._handlers[event].remove(handler)
            except ValueError:
                pass

        return dispose

    def handlers_for(self, event: str) -> list[HookHandler]:
        return list(self._handlers.get(event, []))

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
        remaining handlers still run.
        """
        result = HookResult(event=event)
        for handler in self.handlers_for(event):
            result.handled += 1
            try:
                outcome = handler(payload)
                if inspect.isawaitable(outcome):
                    await asyncio.wait_for(outcome, timeout=timeout_seconds)
            except asyncio.TimeoutError:
                message = f"TimeoutError: hook handler exceeded {timeout_seconds}s"
                result.errors.append(message)
                logger.warning("harness hook '%s' handler timed out after %ss", event, timeout_seconds)
            except Exception as exc:  # noqa: BLE001 - plugin failures must never break a run
                message = f"{type(exc).__name__}: {exc}"
                result.errors.append(message)
                logger.warning("harness hook '%s' handler failed: %s", event, message)
        return result
