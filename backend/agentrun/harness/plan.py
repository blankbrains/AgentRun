from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any

from ..engine.state import RunState
from ..engine.tools import PLAN_TOOL_NAME, ToolExecutionResult
from ..providers.base import ToolCall


@dataclass
class PlanOutcome:
    result: ToolExecutionResult
    updated: bool = False
    event_payload: dict[str, Any] | None = None


class PlanTool:
    """Built-in ``update_plan`` tool executed inside the harness (never touches the sandbox)."""

    name = PLAN_TOOL_NAME
    max_steps = 20
    allowed_status = ("pending", "in_progress", "done")

    def execute(self, state: RunState, call: ToolCall) -> PlanOutcome:
        started = time.perf_counter()
        error = call.parse_error
        normalized: list[dict[str, str]] = []
        if not error:
            args = call.arguments if isinstance(call.arguments, dict) else {}
            steps = args.get("steps")
            if not isinstance(steps, list) or not (1 <= len(steps) <= self.max_steps):
                error = "'steps' must be a list with 1-20 items"
            else:
                for item in steps:
                    if not isinstance(item, dict):
                        error = "each plan step must be an object"
                        break
                    title = str(item.get("title") or "").strip()
                    status = str(item.get("status") or "pending")
                    if not title or len(title) > 200:
                        error = "each plan step needs a non-empty title (<= 200 chars)"
                        break
                    if status not in self.allowed_status:
                        error = "step status must be pending, in_progress or done"
                        break
                    normalized.append({"title": title, "status": status})
        duration_ms = int((time.perf_counter() - started) * 1000)
        if error:
            return PlanOutcome(
                result=ToolExecutionResult(
                    content=json.dumps(
                        {"ok": False, "error": error, "error_type": "invalid_plan"},
                        ensure_ascii=False,
                    ),
                    is_error=True,
                    duration_ms=duration_ms,
                    meta={"validation_error": True},
                )
            )
        state.plan = normalized
        state.plan_revision += 1
        result = ToolExecutionResult(
            content=json.dumps(
                {
                    "ok": True,
                    "revision": state.plan_revision,
                    "steps": normalized,
                    "message": "plan updated",
                },
                ensure_ascii=False,
            ),
            duration_ms=duration_ms,
        )
        return PlanOutcome(
            result=result,
            updated=True,
            event_payload={
                "step": state.step_index,
                "revision": state.plan_revision,
                "steps": normalized,
            },
        )
