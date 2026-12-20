from __future__ import annotations

import json
import time
import uuid
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from ..context.tokens import estimate_messages_tokens, estimate_text_tokens
from .base import ChatRequest, ChatResponse, ProviderProfile, ToolCall, Usage
from .errors import (
    AuthError,
    ContextOverflowError,
    InvalidRequestError,
    NetworkError,
    ProviderConfigError,
    ProviderTimeoutError,
    RateLimitError,
    ServerError,
    _normalize_content,
)

_CONTEXT_ERROR_PATTERNS = (
    "context length",
    "context_length",
    "maximum context",
    "context window",
    "too many tokens",
    "token limit",
    "input length",
    "reduce the length",
    "prompt is too long",
    "content_length_exceeded",
    "max_input_tokens",
    "exceeds the maximum",
    "超过最大长度",
    "上下文长度",
)


def _looks_like_context_overflow(text: str) -> bool:
    lowered = (text or "").lower()
    return any(pattern in lowered for pattern in _CONTEXT_ERROR_PATTERNS)


def _parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(value)
        return max(0.0, dt.timestamp() - time.time())
    except Exception:
        return None


def _extract_error_message(response: httpx.Response) -> str:
    try:
        data = response.json()
    except Exception:
        return (response.text or "")[:800]
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            msg = err.get("message") or err.get("msg") or err.get("code")
            if msg:
                return str(msg)
        if isinstance(err, str):
            return err
        msg = data.get("message") or data.get("msg") or data.get("detail")
        if msg:
            return str(msg)
    return str(data)[:800]


class OpenAICompatibleProvider:
    """Adapter for OpenAI-style /chat/completions endpoints.

    Covers OpenAI, DeepSeek, GLM, Qwen-compatible endpoints, vLLM, Ollama,
    and any custom endpoint configured through a provider profile.
    """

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
        base = (self.profile.base_url or "").rstrip("/")
        if not base:
            raise ProviderConfigError(f"provider '{self.profile.name}' has no base_url configured")
        if not self.profile.chat_path:
            return base
        return f"{base}/{self.profile.chat_path.lstrip('/')}"

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        headers.update(self.profile.headers or {})
        has_auth = any(k.lower() == "authorization" for k in headers)
        if self.profile.api_key and not has_auth:
            headers["Authorization"] = f"Bearer {self.profile.api_key}"
        return headers

    def _build_body(self, request: ChatRequest) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": request.model or self.profile.model,
            "messages": [
                message.to_openai(pass_reasoning_content=self.profile.pass_reasoning_content)
                for message in request.messages
            ],
        }
        if request.stream:
            body["stream"] = True
            body["stream_options"] = {"include_usage": True}
        if request.temperature is not None:
            body["temperature"] = request.temperature
        elif self.profile.temperature is not None:
            body["temperature"] = self.profile.temperature
        max_tokens = request.max_tokens or self.profile.max_output_tokens
        if max_tokens:
            body["max_tokens"] = int(min(max_tokens, self.profile.max_output_tokens))
        if request.tools and self.profile.supports_tools:
            body["tools"] = request.tools
            body["tool_choice"] = self._tool_choice(request)
        reasoning = request.reasoning_effort or self.profile.reasoning_effort
        if reasoning:
            body["reasoning_effort"] = reasoning
        if request.response_format:
            body["response_format"] = request.response_format
        if self.profile.extra_body:
            body.update(self.profile.extra_body)
        return body

    @staticmethod
    def _tool_choice(request: ChatRequest) -> Any:
        choice = request.tool_choice
        if choice is None:
            return "auto"
        if isinstance(choice, dict):
            name = str(choice.get("name") or (choice.get("function") or {}).get("name") or "")
            if name:
                return {"type": "function", "function": {"name": name}}
            return "auto"
        if choice in ("auto", "required", "none"):
            return choice
        if isinstance(choice, str) and choice:
            return {"type": "function", "function": {"name": choice}}
        return "auto"

    async def chat(self, request: ChatRequest) -> ChatResponse:
        if self.profile.requires_api_key and not self.profile.api_key:
            raise ProviderConfigError(
                f"provider '{self.profile.name}' requires an API key; set the configured environment variable"
            )

        url = self._endpoint()
        if request.stream:
            return await self._chat_stream(request, url)
        body = self._build_body(request)
        started = time.perf_counter()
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

        choices = data.get("choices") or []
        if not choices:
            raise InvalidRequestError(f"provider '{self.profile.name}' returned no choices")
        choice = choices[0] or {}
        message = choice.get("message") or {}
        content = _normalize_content(message.get("content"))
        reasoning = message.get("reasoning_content") or message.get("reasoning")
        finish_reason = choice.get("finish_reason") or "stop"

        tool_calls: list[ToolCall] = []
        for item in message.get("tool_calls") or []:
            if not isinstance(item, dict):
                continue
            fn = item.get("function") or {}
            name = fn.get("name") or item.get("name") or ""
            raw_args = fn.get("arguments", item.get("arguments", {}))
            if isinstance(raw_args, dict):
                args = raw_args
                raw_text = json.dumps(raw_args, ensure_ascii=False)
                parse_error = None
            else:
                raw_text = raw_args if isinstance(raw_args, str) else str(raw_args)
                try:
                    parsed = json.loads(raw_text) if raw_text.strip() else {}
                    if not isinstance(parsed, dict):
                        raise ValueError("tool arguments must be a JSON object")
                    args = parsed
                    parse_error = None
                except Exception as exc:
                    args = {}
                    parse_error = f"invalid tool arguments JSON: {exc}"
            tool_calls.append(
                ToolCall(
                    id=item.get("id") or f"call_{uuid.uuid4().hex[:12]}",
                    name=name,
                    arguments=args,
                    raw_arguments=raw_text,
                    parse_error=parse_error,
                )
            )

        usage_data = data.get("usage") or {}
        prompt_tokens = int(usage_data.get("prompt_tokens") or usage_data.get("input_tokens") or 0)
        completion_tokens = int(usage_data.get("completion_tokens") or usage_data.get("output_tokens") or 0)
        total_tokens = int(usage_data.get("total_tokens") or prompt_tokens + completion_tokens)
        if total_tokens == 0:
            prompt_tokens = estimate_messages_tokens(request.messages) + estimate_text_tokens(json.dumps(request.tools))
            completion_tokens = estimate_text_tokens(content) + estimate_text_tokens(
                json.dumps([c.to_dict() for c in tool_calls], ensure_ascii=False)
            )
            total_tokens = prompt_tokens + completion_tokens
        usage = Usage(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens, total_tokens=total_tokens)

        return ChatResponse(
            content=content,
            tool_calls=tool_calls,
            finish_reason=finish_reason,
            usage=usage,
            reasoning_content=reasoning if isinstance(reasoning, str) else None,
            model=data.get("model") or request.model or self.profile.model,
            raw=None,
        )

    # ---------- streaming (OpenAI SSE) ----------

    async def _chat_stream(self, request: ChatRequest, url: str) -> ChatResponse:
        """Stream an OpenAI-style SSE response, invoking ``request.on_delta``.

        Delta callbacks are best-effort: a failing callback never breaks the
        model call. The assembled response has the same shape as ``chat()``.
        """
        body = self._build_body(request)
        headers = {**self._headers(), "Accept": "text/event-stream"}
        started = time.perf_counter()
        content_parts: list[str] = []
        reasoning_parts: list[str] = []
        tool_acc: dict[int, dict[str, Any]] = {}
        finish_reason = "stop"
        usage: Usage | None = None
        model_name = request.model or self.profile.model
        try:
            async with self._get_client().stream("POST", url, json=body, headers=headers) as response:
                if response.status_code >= 400:
                    await response.aread()
                    self._raise_http_error(response)
                async for line in response.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                    except Exception:
                        continue
                    if chunk.get("model"):
                        model_name = chunk["model"]
                    if chunk.get("usage"):
                        usage = self._usage_from(chunk["usage"], request, "", [])
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    choice = choices[0] or {}
                    delta = choice.get("delta") or {}
                    piece = _normalize_content(delta.get("content"))
                    if piece:
                        content_parts.append(piece)
                        await self._emit_delta(request, "content", piece)
                    reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                    if isinstance(reasoning, str) and reasoning:
                        reasoning_parts.append(reasoning)
                        await self._emit_delta(request, "reasoning", reasoning)
                    for tc in delta.get("tool_calls") or []:
                        idx = int(tc.get("index", 0))
                        slot = tool_acc.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                        if tc.get("id"):
                            slot["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            slot["name"] = fn["name"]
                        if fn.get("arguments"):
                            slot["arguments"] += fn["arguments"]
                    if choice.get("finish_reason"):
                        finish_reason = choice["finish_reason"]
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(f"request to provider '{self.profile.name}' timed out: {exc}") from exc
        except httpx.HTTPError as exc:
            raise NetworkError(f"network error calling provider '{self.profile.name}': {exc}") from exc

        tool_calls = [self._tool_call_from_stream(slot) for _, slot in sorted(tool_acc.items())]
        content = "".join(content_parts)
        reasoning_text = "".join(reasoning_parts)
        if usage is None:
            prompt_tokens = estimate_messages_tokens(request.messages) + estimate_text_tokens(
                json.dumps(request.tools, ensure_ascii=False)
            )
            completion_tokens = estimate_text_tokens(content) + estimate_text_tokens(
                json.dumps([c.to_dict() for c in tool_calls], ensure_ascii=False)
            )
            usage = Usage(prompt_tokens, completion_tokens, prompt_tokens + completion_tokens)
        return ChatResponse(
            content=content,
            tool_calls=tool_calls,
            finish_reason=finish_reason,
            usage=usage,
            reasoning_content=reasoning_text or None,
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

    @staticmethod
    def _tool_call_from_stream(slot: dict[str, Any]) -> ToolCall:
        raw_text = slot.get("arguments") or ""
        try:
            parsed = json.loads(raw_text) if raw_text.strip() else {}
            if not isinstance(parsed, dict):
                raise ValueError("tool arguments must be a JSON object")
            args, parse_error = parsed, None
        except Exception as exc:
            args, parse_error = {}, f"invalid tool arguments JSON: {exc}"
        return ToolCall(
            id=slot.get("id") or f"call_{uuid.uuid4().hex[:12]}",
            name=slot.get("name") or "",
            arguments=args,
            raw_arguments=raw_text,
            parse_error=parse_error,
        )

    @staticmethod
    def _usage_from(data: dict[str, Any], request: ChatRequest, content: str, tool_calls: list[ToolCall]) -> Usage:
        prompt_tokens = int(data.get("prompt_tokens") or data.get("input_tokens") or 0)
        completion_tokens = int(data.get("completion_tokens") or data.get("output_tokens") or 0)
        total_tokens = int(data.get("total_tokens") or prompt_tokens + completion_tokens)
        return Usage(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens, total_tokens=total_tokens)

    def _raise_http_error(self, response: httpx.Response) -> None:
        message = _extract_error_message(response)
        status = response.status_code
        if _looks_like_context_overflow(message):
            raise ContextOverflowError(message, status_code=status)
        if status in (401, 403):
            raise AuthError(message, status_code=status)
        if status == 429:
            raise RateLimitError(
                message, status_code=status, retry_after=_parse_retry_after(response.headers.get("retry-after"))
            )
        if status in (408, 504):
            raise ProviderTimeoutError(message, status_code=status)
        if status >= 500:
            raise ServerError(message, status_code=status)
        raise InvalidRequestError(message, status_code=status)

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
