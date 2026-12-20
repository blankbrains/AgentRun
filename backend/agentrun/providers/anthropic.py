"""Native Anthropic Messages API adapter (``/v1/messages``).

The internal protocol is OpenAI ``chat/completions`` shaped (messages with
``tool_calls`` / ``role=tool``, function-style tools). This adapter translates
to/from Anthropic Messages:

* system messages are lifted into the top-level ``system`` string (Anthropic
  does not accept a system role inside ``messages``);
* assistant ``tool_calls`` become ``tool_use`` content blocks;
* ``role=tool`` messages become ``user`` messages carrying a ``tool_result``
  block (consecutive tool results are merged into one user message, which the
  API requires after a parallel tool-use turn);
* function tools are converted to Anthropic tool schemas (``input_schema``);
* responses map ``text`` blocks -> content, ``tool_use`` blocks -> ToolCall,
  ``thinking`` blocks -> reasoning_content, and ``stop_reason`` -> finish_reason;
* streaming parses SSE events (``content_block_delta`` for text_delta /
  thinking_delta / input_json_delta) and assembles the same ChatResponse.

Supports ``tool_choice`` (auto / any / tool / none), ``reasoning_effort``
mapped to extended-thinking budget tokens, and structured output via a
``json_schema``-like tool fallback is intentionally NOT emulated: Anthropic
has no ``response_format``, so ``request.response_format`` is ignored and callers
should use tool_choice with an extraction tool.
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

import httpx

from ..context.tokens import estimate_messages_tokens, estimate_text_tokens
from .base import ChatRequest, ChatResponse, Message, ProviderProfile, ToolCall, Usage
from .errors import (
    AuthError,
    ContextOverflowError,
    InvalidRequestError,
    NetworkError,
    ProviderConfigError,
    ProviderTimeoutError,
    RateLimitError,
    ServerError,
)
from .openai_compat import _extract_error_message, _looks_like_context_overflow, _parse_retry_after

_REASONING_BUDGETS: dict[str, int] = {
    "low": 1024,
    "medium": 2048,
    "high": 4096,
    "xhigh": 8192,
}


class AnthropicProvider:
    """Adapter for Anthropic's native ``/v1/messages`` API."""

    def __init__(self, profile: ProviderProfile):
        self.profile = profile
        self._client: httpx.AsyncClient | None = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.profile.timeout_seconds, connect=min(10.0, self.profile.timeout_seconds)),
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
            )
        return self._client

    def _endpoint(self) -> str:
        base = (self.profile.base_url or "").strip().rstrip("/")
        if not base:
            raise ProviderConfigError(f"provider '{self.profile.name}' has no base_url configured")
        path = self.profile.chat_path or "/messages"
        if path.startswith("/v1/") and base.endswith("/v1"):
            path = path[3:]
        return f"{base}/{path.lstrip('/')}"

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "anthropic-version": "2023-06-01",
        }
        headers.update(self.profile.headers or {})
        has_key = any(k.lower() == "x-api-key" for k in headers)
        if self.profile.api_key and not has_key:
            headers["x-api-key"] = self.profile.api_key
        return headers

    # ------------------------------------------------------------ request
    @staticmethod
    def _system_prompt(messages: list[Message]) -> str:
        parts = [str(m.content or "") for m in messages if m.role == "system" and m.content]
        return "\n\n".join(parts)

    @staticmethod
    def _blocks_for_assistant(message: Message) -> list[dict[str, Any]]:
        blocks: list[dict[str, Any]] = []
        if message.reasoning_content:
            # Thinking blocks require the provider's signature to be replayed;
            # historical reasoning is intentionally not sent back (the harness
            # keeps only the latest round anyway).
            pass
        if message.content:
            blocks.append({"type": "text", "text": message.content})
        for call in message.tool_calls:
            args = call.arguments if isinstance(call.arguments, dict) and call.arguments else {}
            if not args and call.raw_arguments:
                try:
                    parsed = json.loads(call.raw_arguments)
                    if isinstance(parsed, dict):
                        args = parsed
                except Exception:
                    args = {}
            blocks.append(
                {"type": "tool_use", "id": call.id or f"toolu_{uuid.uuid4().hex[:12]}", "name": call.name, "input": args}
            )
        if not blocks:
            blocks.append({"type": "text", "text": ""})
        return blocks

    @classmethod
    def _convert_messages(cls, messages: list[Message]) -> list[dict[str, Any]]:
        """Convert internal messages to Anthropic ``messages`` (alternating roles)."""
        out: list[dict[str, Any]] = []
        for message in messages:
            if message.role == "system":
                continue
            if message.role == "assistant":
                out.append({"role": "assistant", "content": cls._blocks_for_assistant(message)})
                continue
            if message.role == "tool":
                block = {
                    "type": "tool_result",
                    "tool_use_id": message.tool_call_id or "",
                    "content": str(message.content or ""),
                }
                if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list):
                    # Parallel tool calls produce several consecutive tool results;
                    # Anthropic requires them in a single user turn.
                    prev = out[-1]["content"]
                    if prev and all(isinstance(b, dict) and b.get("type") == "tool_result" for b in prev):
                        prev.append(block)
                        continue
                out.append({"role": "user", "content": [block]})
                continue
            # user (and any other role) -> plain user text
            out.append({"role": "user", "content": str(message.content or "")})
        # Anthropic requires the first message to be user; drop an empty leading assistant text.
        return out

    @staticmethod
    def _convert_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
        converted: list[dict[str, Any]] = []
        for item in tools or []:
            fn = item.get("function") if isinstance(item, dict) else None
            if not isinstance(fn, dict):
                continue
            schema = fn.get("parameters") if isinstance(fn.get("parameters"), dict) else {"type": "object", "properties": {}}
            converted.append(
                {
                    "name": fn.get("name") or "",
                    "description": fn.get("description") or "",
                    "input_schema": schema,
                }
            )
        return converted

    def _tool_choice(self, request: ChatRequest) -> dict[str, Any] | None:
        choice = request.tool_choice
        if choice is None:
            return {"type": "auto"}
        if isinstance(choice, dict):
            name = str(choice.get("name") or (choice.get("function") or {}).get("name") or "")
            if name:
                return {"type": "tool", "name": name}
            return {"type": "auto"}
        if choice == "required":
            return {"type": "any"}
        if choice == "none":
            return {"type": "none"}
        if isinstance(choice, str) and choice:
            return {"type": "tool", "name": choice}
        return {"type": "auto"}

    def _build_body(self, request: ChatRequest) -> dict[str, Any]:
        max_tokens = int(request.max_tokens or self.profile.max_output_tokens or 1024)
        body: dict[str, Any] = {
            "model": request.model or self.profile.model,
            "max_tokens": min(max_tokens, int(self.profile.max_output_tokens or max_tokens)),
            "messages": self._convert_messages(request.messages),
        }
        system = self._system_prompt(request.messages)
        if system:
            body["system"] = system
        if request.stream:
            body["stream"] = True
        temperature = request.temperature if request.temperature is not None else self.profile.temperature
        if temperature is not None:
            body["temperature"] = float(temperature)
        if request.tools and self.profile.supports_tools:
            body["tools"] = self._convert_tools(request.tools)
            body["tool_choice"] = self._tool_choice(request)
        effort = request.reasoning_effort or self.profile.reasoning_effort
        if effort and effort in _REASONING_BUDGETS:
            budget = _REASONING_BUDGETS[effort]
            # Extended thinking requires max_tokens > budget and temperature=1.
            if body["max_tokens"] <= budget:
                body["max_tokens"] = budget + 1024
            body["thinking"] = {"type": "enabled", "budget_tokens": budget}
            body["temperature"] = 1.0
        if self.profile.extra_body:
            body.update(self.profile.extra_body)
        return body

    async def chat(self, request: ChatRequest) -> ChatResponse:
        if self.profile.requires_api_key and not self.profile.api_key:
            raise ProviderConfigError(
                f"provider '{self.profile.name}' requires an API key; set the configured environment variable"
            )
        url = self._endpoint()
        if request.stream:
            return await self._chat_stream(request, url)
        body = self._build_body(request)
        try:
            response = await self._get_client().post(url, json=body, headers=self._headers())
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(f"request to provider '{self.profile.name}' timed out: {exc}") from exc
        except httpx.HTTPError as exc:
            raise NetworkError(f"network error calling provider '{self.profile.name}': {exc}") from exc
        if response.status_code >= 400:
            self._raise_http_error(response)
        try:
            data = response.json()
        except Exception as exc:
            raise InvalidRequestError(f"provider '{self.profile.name}' returned non-JSON response") from exc
        return self._parse_response(data, request)

    def _parse_response(self, data: dict[str, Any], request: ChatRequest) -> ChatResponse:
        text_parts: list[str] = []
        thinking_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        for block in data.get("content") or []:
            if not isinstance(block, dict):
                continue
            btype = block.get("type")
            if btype == "text":
                text_parts.append(str(block.get("text") or ""))
            elif btype == "thinking":
                thinking_parts.append(str(block.get("thinking") or ""))
            elif btype == "tool_use":
                tool_calls.append(
                    ToolCall(
                        id=str(block.get("id") or f"toolu_{uuid.uuid4().hex[:12]}"),
                        name=str(block.get("name") or ""),
                        arguments=block.get("input") if isinstance(block.get("input"), dict) else {},
                        raw_arguments=json.dumps(block.get("input") or {}, ensure_ascii=False),
                    )
                )
        finish = _map_stop_reason(data.get("stop_reason"))
        usage_data = data.get("usage") or {}
        prompt_tokens = int(usage_data.get("input_tokens") or 0)
        completion_tokens = int(usage_data.get("output_tokens") or 0)
        if prompt_tokens + completion_tokens == 0:
            prompt_tokens = estimate_messages_tokens(request.messages) + estimate_text_tokens(json.dumps(request.tools))
            completion_tokens = estimate_text_tokens("".join(text_parts))
        usage = Usage(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens, total_tokens=prompt_tokens + completion_tokens)
        return ChatResponse(
            content="".join(text_parts),
            tool_calls=tool_calls,
            finish_reason=finish,
            usage=usage,
            reasoning_content="".join(thinking_parts) or None,
            model=data.get("model") or request.model or self.profile.model,
            raw=None,
        )

    async def _chat_stream(self, request: ChatRequest, url: str) -> ChatResponse:
        body = self._build_body(request)
        headers = {**self._headers(), "Accept": "text/event-stream"}
        content_parts: list[str] = []
        thinking_parts: list[str] = []
        tool_blocks: dict[int, dict[str, Any]] = {}
        stop_reason: str | None = None
        usage_data: dict[str, Any] = {}
        model_name = request.model or self.profile.model
        try:
            async with self._get_client().stream("POST", url, json=body, headers=headers) as response:
                if response.status_code >= 400:
                    await response.aread()
                    self._raise_http_error(response)
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    try:
                        event = json.loads(line[5:].strip())
                    except Exception:
                        continue
                    etype = event.get("type")
                    if etype == "message_start":
                        message = event.get("message") or {}
                        if message.get("model"):
                            model_name = message["model"]
                        usage_data.update(message.get("usage") or {})
                    elif etype == "content_block_start":
                        idx = int(event.get("index", 0))
                        block = event.get("content_block") or {}
                        if block.get("type") == "tool_use":
                            tool_blocks[idx] = {
                                "id": block.get("id") or f"toolu_{uuid.uuid4().hex[:12]}",
                                "name": block.get("name") or "",
                                "json": "",
                            }
                    elif etype == "content_block_delta":
                        idx = int(event.get("index", 0))
                        delta = event.get("delta") or {}
                        dtype = delta.get("type")
                        if dtype == "text_delta":
                            piece = str(delta.get("text") or "")
                            if piece:
                                content_parts.append(piece)
                                await self._emit_delta(request, "content", piece)
                        elif dtype == "thinking_delta":
                            piece = str(delta.get("thinking") or "")
                            if piece:
                                thinking_parts.append(piece)
                                await self._emit_delta(request, "reasoning", piece)
                        elif dtype == "input_json_delta":
                            slot = tool_blocks.setdefault(idx, {"id": f"toolu_{uuid.uuid4().hex[:12]}", "name": "", "json": ""})
                            slot["json"] += str(delta.get("partial_json") or "")
                    elif etype == "message_delta":
                        delta = event.get("delta") or {}
                        if delta.get("stop_reason"):
                            stop_reason = delta["stop_reason"]
                        if event.get("usage"):
                            usage_data.update(event["usage"])
                    elif etype == "error":
                        err = event.get("error") or {}
                        raise InvalidRequestError(str(err.get("message") or err))
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(f"request to provider '{self.profile.name}' timed out: {exc}") from exc
        except httpx.HTTPError as exc:
            raise NetworkError(f"network error calling provider '{self.profile.name}': {exc}") from exc

        tool_calls: list[ToolCall] = []
        for _, slot in sorted(tool_blocks.items()):
            raw = slot.get("json") or ""
            try:
                args = json.loads(raw) if raw.strip() else {}
                if not isinstance(args, dict):
                    raise ValueError("tool input must be a JSON object")
                parse_error = None
            except Exception as exc:
                args, parse_error = {}, f"invalid tool arguments JSON: {exc}"
            tool_calls.append(
                ToolCall(id=slot["id"], name=slot["name"], arguments=args, raw_arguments=raw, parse_error=parse_error)
            )
        content = "".join(content_parts)
        prompt_tokens = int(usage_data.get("input_tokens") or 0)
        completion_tokens = int(usage_data.get("output_tokens") or 0)
        if prompt_tokens + completion_tokens == 0:
            prompt_tokens = estimate_messages_tokens(request.messages) + estimate_text_tokens(json.dumps(request.tools))
            completion_tokens = estimate_text_tokens(content)
        usage = Usage(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens, total_tokens=prompt_tokens + completion_tokens)
        return ChatResponse(
            content=content,
            tool_calls=tool_calls,
            finish_reason=_map_stop_reason(stop_reason),
            usage=usage,
            reasoning_content="".join(thinking_parts) or None,
            model=model_name,
            raw=None,
        )

    @staticmethod
    async def _emit_delta(request: ChatRequest, kind: str, text: str) -> None:
        callback = request.on_delta
        if callback is None:
            return
        try:
            result = callback(kind, text)
            if hasattr(result, "__await__"):
                await result
        except Exception:
            pass

    def _raise_http_error(self, response: httpx.Response) -> None:
        message = _extract_error_message(response)
        status = response.status_code
        if _looks_like_context_overflow(message) or "prompt is too long" in message.lower():
            raise ContextOverflowError(message, status_code=status)
        if status in (401, 403):
            raise AuthError(message, status_code=status)
        if status == 429:
            raise RateLimitError(
                message, status_code=status, retry_after=_parse_retry_after(response.headers.get("retry-after"))
            )
        if status in (408, 504, 529):
            raise ProviderTimeoutError(message, status_code=status)
        if status >= 500:
            raise ServerError(message, status_code=status)
        raise InvalidRequestError(message, status_code=status)

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None


def _map_stop_reason(reason: str | None) -> str:
    return {
        "end_turn": "stop",
        "stop_sequence": "stop",
        "tool_use": "tool_calls",
        "max_tokens": "length",
    }.get(str(reason or ""), "stop")
