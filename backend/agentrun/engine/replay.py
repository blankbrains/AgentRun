from __future__ import annotations

from typing import Any

from ..providers.base import ChatRequest, ChatResponse, InvalidRequestError, ProviderProfile, ToolCall, Usage


class ReplayLLMProvider:
    """Deterministic provider that replays recorded LLM responses (full replay)."""

    def __init__(self, profile: ProviderProfile, responses: list[dict[str, Any]]):
        self.profile = profile
        self._responses = list(responses)
        self._cursor = 0

    async def chat(self, request: ChatRequest) -> ChatResponse:
        if self._cursor >= len(self._responses):
            raise InvalidRequestError(
                f"replay exhausted: recorded {len(self._responses)} LLM responses, "
                f"but replay requested response #{self._cursor + 1}"
            )
        item = self._responses[self._cursor]
        self._cursor += 1
        tool_calls = [
            ToolCall(
                id=tc.get("id") or f"call_replay_{self._cursor}_{i}",
                name=tc.get("name", ""),
                arguments=tc.get("arguments") or {},
                raw_arguments="",
            )
            for i, tc in enumerate(item.get("tool_calls") or [])
        ]
        usage = Usage.from_dict(item.get("usage"))
        if request.stream and request.on_delta is not None and item.get("content"):
            try:
                result = request.on_delta("content", item.get("content") or "")
                if hasattr(result, "__await__"):
                    await result
            except Exception:
                pass
        return ChatResponse(
            content=item.get("content") or "",
            tool_calls=tool_calls,
            finish_reason=item.get("finish_reason") or ("tool_calls" if tool_calls else "stop"),
            usage=usage,
            reasoning_content=item.get("reasoning_content"),
            model=item.get("model") or request.model or self.profile.model,
        )

    async def aclose(self) -> None:
        return None
