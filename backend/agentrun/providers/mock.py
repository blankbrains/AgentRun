from __future__ import annotations

import asyncio
import json
import uuid

from ..context.tokens import estimate_messages_tokens, estimate_text_tokens
from .base import (
    ChatRequest,
    ChatResponse,
    ContextOverflowError,
    ProviderProfile,
    ToolCall,
    Usage,
)


class MockProvider:
    """Deterministic local provider used for tests, demos and offline evaluation.

    It consumes a scripted plan from request.metadata["mock_plan"] (or
    ["mock_responses"]), indexed by metadata["step_index"]. Plans are a list of
    entries such as:
        {"tool": "read_file", "arguments": {"path": "app/service.py"}}
        {"final": "Fixed the bug."}
        {"error": "context_overflow" | "rate_limit" | "server_error" | "auth"}
    It also enforces the profile context window so the context manager can be
    exercised without a real LLM.
    """

    def __init__(self, profile: ProviderProfile):
        self.profile = profile

    async def chat(self, request: ChatRequest) -> ChatResponse:
        response = await self._chat_inner(request)
        if request.stream and request.on_delta is not None and response.content:
            # Replay the final content as a single delta so streaming consumers
            # (SSE timeline, tests) see the same event shape as a real provider.
            try:
                result = request.on_delta("content", response.content)
                if hasattr(result, "__await__"):
                    await result
            except Exception:
                pass
        return response

    async def _chat_inner(self, request: ChatRequest) -> ChatResponse:
        metadata = request.metadata or {}
        delay = float(metadata.get("mock_step_delay_seconds") or 0.0)
        if delay > 0:
            await asyncio.sleep(min(delay, 10.0))
        prompt_tokens_est = estimate_messages_tokens(request.messages) + (
            estimate_text_tokens(json.dumps(request.tools, ensure_ascii=False)) if request.tools else 0
        )
        context_window = int(self.profile.context_window or 32768)
        if metadata.get("enforce_context_window", True) and prompt_tokens_est + 32 > context_window:
            raise ContextOverflowError(
                f"mock context overflow: prompt est {prompt_tokens_est} tokens > window {context_window}"
            )

        plan = metadata.get("mock_responses") or metadata.get("mock_plan") or []
        step_index = int(metadata.get("step_index", 0))
        if not plan:
            response = ChatResponse(
                content="No plan provided; nothing to do.",
                usage=Usage(
                    prompt_tokens=prompt_tokens_est,
                    completion_tokens=estimate_text_tokens("No plan provided; nothing to do."),
                    total_tokens=prompt_tokens_est + 12,
                ),
                model=request.model or self.profile.model,
                finish_reason="stop",
            )
            response.usage.total_tokens = response.usage.prompt_tokens + response.usage.completion_tokens
            return response

        idx = min(step_index, len(plan) - 1)
        item = plan[idx]
        if not isinstance(item, dict):
            item = {"final": str(item)}

        error_kind = item.get("error")
        if error_kind == "context_overflow":
            raise ContextOverflowError("mock planned context overflow")
        if error_kind == "rate_limit":
            from .errors import RateLimitError

            raise RateLimitError("mock planned rate limit", retry_after=0.05)
        if error_kind == "server_error":
            from .errors import ServerError

            raise ServerError("mock planned server error", status_code=503)
        if error_kind == "auth":
            from .errors import AuthError

            raise AuthError("mock planned auth error", status_code=401)

        content = ""
        tool_calls: list[ToolCall] = []
        if "final" in item:
            content = str(item.get("final") or "")
        elif "tool" in item:
            content = str(item.get("content") or "")
            names = item["tool"]
            arg_sets = item.get("arguments") or {}
            if isinstance(names, str):
                names = [names]
                arg_sets = [arg_sets]
            for i, name in enumerate(names):
                args = arg_sets[i] if isinstance(arg_sets, list) else arg_sets
                tool_calls.append(
                    ToolCall(
                        id=item.get("id") or f"call_mock_{step_index}_{i}_{uuid.uuid4().hex[:6]}",
                        name=name,
                        arguments=args or {},
                        raw_arguments=json.dumps(args or {}, ensure_ascii=False),
                    )
                )
        else:
            content = str(item.get("content") or "")
            for i, tc in enumerate(item.get("tool_calls") or []):
                fn = tc.get("function") if isinstance(tc, dict) else None
                if fn:
                    name = fn.get("name", "")
                    raw_args = fn.get("arguments", {})
                    if isinstance(raw_args, str):
                        try:
                            args = json.loads(raw_args)
                        except Exception:
                            args = {}
                    else:
                        args = raw_args or {}
                else:
                    name = tc.get("name", "")
                    args = tc.get("arguments", {}) or {}
                tool_calls.append(
                    ToolCall(
                        id=tc.get("id") or f"call_mock_{step_index}_{i}_{uuid.uuid4().hex[:6]}",
                        name=name,
                        arguments=args,
                        raw_arguments=json.dumps(args, ensure_ascii=False),
                    )
                )

        completion_est = estimate_text_tokens(content) + (
            estimate_text_tokens(json.dumps([tc.to_dict() for tc in tool_calls], ensure_ascii=False))
            if tool_calls
            else 0
        )
        usage = Usage(
            prompt_tokens=prompt_tokens_est,
            completion_tokens=max(1, completion_est),
            total_tokens=prompt_tokens_est + max(1, completion_est),
        )
        return ChatResponse(
            content=content,
            tool_calls=tool_calls,
            finish_reason="tool_calls" if tool_calls else "stop",
            usage=usage,
            model=request.model or self.profile.model,
        )

    async def aclose(self) -> None:
        return None
