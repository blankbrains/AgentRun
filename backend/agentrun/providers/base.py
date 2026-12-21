from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import BaseModel, Field

from .errors import (
    AuthError,
    ContextOverflowError,
    InvalidRequestError,
    NetworkError,
    ProviderConfigError,
    ProviderError,
    ProviderTimeoutError,
    RateLimitError,
    RateLimitExceeded,
    ServerError,
)


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    raw_arguments: str = ""
    parse_error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "arguments": self.arguments,
            "raw_arguments": self.raw_arguments,
            "parse_error": self.parse_error,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ToolCall":
        return cls(
            id=data.get("id") or f"call_{uuid.uuid4().hex[:12]}",
            name=data.get("name", ""),
            arguments=data.get("arguments") or {},
            raw_arguments=data.get("raw_arguments", ""),
            parse_error=data.get("parse_error"),
        )

    def openai_dict(self) -> dict[str, Any]:
        args = self.raw_arguments
        if not args:
            args = json.dumps(self.arguments, ensure_ascii=False)
        return {
            "id": self.id or f"call_{uuid.uuid4().hex[:12]}",
            "type": "function",
            "function": {"name": self.name, "arguments": args},
        }


@dataclass
class Message:
    role: str  # system | user | assistant | tool
    content: str | None = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str | None = None
    name: str | None = None
    reasoning_content: str | None = None

    def to_openai(self, pass_reasoning_content: bool = False) -> dict[str, Any]:
        data: dict[str, Any] = {"role": self.role}
        if self.role == "assistant":
            data["content"] = self.content if self.content is not None else ""
            if self.tool_calls:
                data["tool_calls"] = [call.openai_dict() for call in self.tool_calls]
            if pass_reasoning_content and self.reasoning_content:
                data["reasoning_content"] = self.reasoning_content
        elif self.role == "tool":
            data["content"] = self.content if self.content is not None else ""
            if self.tool_call_id:
                data["tool_call_id"] = self.tool_call_id
            if self.name:
                data["name"] = self.name
        else:
            data["content"] = self.content if self.content is not None else ""
        if self.role not in ("assistant", "tool") and self.name:
            data["name"] = self.name
        return data

    def to_dict(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "content": self.content,
            "tool_calls": [call.to_dict() for call in self.tool_calls],
            "tool_call_id": self.tool_call_id,
            "name": self.name,
            "reasoning_content": self.reasoning_content,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Message":
        return cls(
            role=data.get("role", "user"),
            content=data.get("content", ""),
            tool_calls=[ToolCall.from_dict(c) for c in data.get("tool_calls") or []],
            tool_call_id=data.get("tool_call_id"),
            name=data.get("name"),
            reasoning_content=data.get("reasoning_content"),
        )


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "Usage":
        data = data or {}
        prompt = int(data.get("prompt_tokens") or 0)
        completion = int(data.get("completion_tokens") or 0)
        total = int(data.get("total_tokens") or prompt + completion)
        return cls(prompt_tokens=prompt, completion_tokens=completion, total_tokens=total)


@dataclass
class ChatRequest:
    messages: list[Message]
    tools: list[dict[str, Any]] = field(default_factory=list)
    model: str | None = None
    temperature: float | None = None
    max_tokens: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    # Streaming: when ``stream`` is true the provider may call ``on_delta``
    # with incremental content/reasoning deltas and still return the assembled
    # ChatResponse. Providers without streaming support ignore these fields.
    stream: bool = False
    on_delta: Any = None  # Callable[[str, str], Awaitable[None]] | None
    # Tool choice: "auto" | "required" | "none" | {"type": "function", "name": "..."}.
    # When None the provider uses its profile default (typically "auto").
    tool_choice: str | dict[str, Any] | None = None
    # Reasoning effort hint for models that support it (low/medium/high/xhigh);
    # providers that do not support it ignore the field.
    reasoning_effort: str | None = None
    # Optional structured output request (OpenAI style response_format).
    response_format: dict[str, Any] | None = None


@dataclass
class ChatResponse:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    finish_reason: str = "stop"
    usage: Usage = field(default_factory=Usage)
    reasoning_content: str | None = None
    model: str | None = None
    raw: dict[str, Any] | None = None


class RateLimitConfig(BaseModel):
    rpm: int = 60
    tpm: int = 200_000
    window_seconds: int = 60


class ProviderProfile(BaseModel):
    name: str
    type: str = "openai_compatible"  # openai_compatible | anthropic | mock
    display_name: str = ""
    model: str = ""
    base_url: str = ""
    api_key: str = ""
    requires_api_key: bool = True
    chat_path: str = "/chat/completions"
    headers: dict[str, str] = Field(default_factory=dict)
    extra_body: dict[str, Any] = Field(default_factory=dict)
    context_window: int = 32768
    max_output_tokens: int = 2048
    temperature: float = 0.0
    timeout_seconds: float = 120.0
    pass_reasoning_content: bool = False
    supports_tools: bool = True
    rate_limit: RateLimitConfig = Field(default_factory=RateLimitConfig)
    price_input_per_m: float = 0.0
    price_output_per_m: float = 0.0
    mock: dict[str, Any] = Field(default_factory=dict)
    # Ordered fallback provider names tried when the primary fails with a
    # retryable error (rate limit / timeout / network / server error).
    fallbacks: list[str] = Field(default_factory=list)
    # Provider-level health / circuit breaker: after this many consecutive
    # retryable failures the provider is skipped for cooldown seconds by the
    # fallback chain (0 disables). Probe path overrides the default GET /models.
    breaker_failures: int = 3
    breaker_cooldown_seconds: float = 30.0
    health_path: str = ""
    # Default reasoning effort hint (low / medium / high / xhigh; "" = off).
    reasoning_effort: str = ""

    def public_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "type": self.type,
            "display_name": self.display_name or self.name,
            "model": self.model,
            "base_url": self.base_url,
            "chat_path": self.chat_path,
            "context_window": self.context_window,
            "max_output_tokens": self.max_output_tokens,
            "supports_tools": self.supports_tools,
            "pass_reasoning_content": self.pass_reasoning_content,
            "reasoning_effort": self.reasoning_effort,
            "requires_api_key": self.requires_api_key,
            "api_key_configured": bool(self.api_key) or not self.requires_api_key,
            "rate_limit": self.rate_limit.model_dump(),
            "pricing": {
                "input_per_million": self.price_input_per_m,
                "output_per_million": self.price_output_per_m,
            },
            "timeout_seconds": self.timeout_seconds,
            "fallbacks": list(self.fallbacks),
            "breaker": {
                "failures": self.breaker_failures,
                "cooldown_seconds": self.breaker_cooldown_seconds,
            },
        }


class LLMProvider(Protocol):
    profile: ProviderProfile

    async def chat(self, request: ChatRequest) -> ChatResponse: ...

    async def aclose(self) -> None: ...
