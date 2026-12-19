from __future__ import annotations

from typing import Any


class ProviderError(Exception):
    """Base class for normalized LLM provider errors."""

    code = "provider_error"
    retryable = False

    def __init__(self, message: str, *, status_code: int | None = None, retry_after: float | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.retry_after = retry_after


class ProviderConfigError(ProviderError):
    code = "provider_config"


class RateLimitError(ProviderError):
    code = "rate_limit"
    retryable = True


class ProviderTimeoutError(ProviderError):
    code = "timeout"
    retryable = True


class NetworkError(ProviderError):
    code = "network"
    retryable = True


class ServerError(ProviderError):
    code = "server_error"
    retryable = True


class AuthError(ProviderError):
    code = "auth"


class ContextOverflowError(ProviderError):
    code = "context_overflow"


class InvalidRequestError(ProviderError):
    code = "invalid_request"


class RateLimitExceeded(ProviderError):
    """Raised when a local sliding-window budget cannot be acquired in time."""

    code = "rate_limited"
    retryable = True


class ProviderProfileOverrides(dict):
    pass


def _normalize_content(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict):
                text = item.get("text")
                if isinstance(text, str):
                    parts.append(text)
                elif item.get("type") == "output_text" and isinstance(item.get("content"), str):
                    parts.append(item["content"])
            elif isinstance(item, str):
                parts.append(item)
        return "".join(parts)
    return str(content)
