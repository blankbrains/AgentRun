"""Fallback provider chain: primary → fallback1 → ... on retryable errors.

``profile.fallbacks`` lists other provider names (config order). The chain is
transparent to the engine: it exposes the same ``chat()`` / ``aclose()``
contract as any provider and reports which provider answered via
``last_provider_name`` so the engine can attribute cost and usage correctly.

Only retryable failures (rate limit, timeout, network, 5xx) advance to the
next provider; auth / config / malformed-request errors fail fast because the
next endpoint would fail for the same reason.
"""

from __future__ import annotations

import logging
from typing import Any

from .base import ChatRequest, ChatResponse, ProviderProfile
from .errors import (
    NetworkError,
    ProviderTimeoutError,
    RateLimitError,
    ServerError,
)

logger = logging.getLogger(__name__)

_RETRYABLE = (RateLimitError, ProviderTimeoutError, NetworkError, ServerError)


class ProviderChain:
    def __init__(self, providers: list[Any], names: list[str]):
        if not providers:
            raise ValueError("ProviderChain requires at least one provider")
        self.providers = providers
        self.names = names
        self.profile: ProviderProfile = providers[0].profile
        self.last_provider_name: str = names[0]

    async def chat(self, request: ChatRequest) -> ChatResponse:
        last_error: Exception | None = None
        for idx, provider in enumerate(self.providers):
            try:
                response = await provider.chat(request)
                self.last_provider_name = self.names[idx]
                return response
            except _RETRYABLE as exc:
                last_error = exc
                if idx + 1 < len(self.providers):
                    logger.warning(
                        "provider '%s' failed (%s); falling back to '%s'",
                        self.names[idx],
                        type(exc).__name__,
                        self.names[idx + 1],
                    )
                    continue
                raise
        assert last_error is not None
        raise last_error

    async def aclose(self) -> None:
        for provider in self.providers:
            try:
                await provider.aclose()
            except Exception:  # noqa: BLE001 - best-effort shutdown
                logger.debug("error closing provider in chain", exc_info=True)
