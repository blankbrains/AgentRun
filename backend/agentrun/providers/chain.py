"""Fallback provider chain: primary → fallback1 → ... on retryable errors.

``profile.fallbacks`` lists other provider names (config order). The chain is
transparent to the engine: it exposes the same ``chat()`` / ``aclose()``
contract as any provider and reports which provider answered via
``last_provider_name`` so the engine can attribute cost and usage correctly.

Only retryable failures (rate limit, timeout, network, 5xx) advance to the
next provider; auth / config / malformed-request errors fail fast because the
next endpoint would fail for the same reason.

Each provider has a small circuit breaker (``ProviderProfile.breaker_failures``
consecutive retryable failures open it for ``breaker_cooldown_seconds``): while
open, the chain skips that provider and goes straight to the next one. If every
provider in the chain is open, the chain still tries the primary once (better
than failing without attempting anything).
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
from .health import provider_health

logger = logging.getLogger(__name__)

_RETRYABLE = (RateLimitError, ProviderTimeoutError, NetworkError, ServerError)


class ProviderChain:
    def __init__(self, providers: list[Any], names: list[str], *, health: Any | None = None):
        if not providers:
            raise ValueError("ProviderChain requires at least one provider")
        self.providers = providers
        self.names = names
        self.health = health or provider_health
        self.profile: ProviderProfile = providers[0].profile
        self.last_provider_name: str = names[0]

    @staticmethod
    def _breaker_enabled(profile: ProviderProfile) -> bool:
        return int(getattr(profile, "breaker_failures", 0) or 0) > 0

    async def chat(self, request: ChatRequest) -> ChatResponse:
        last_error: Exception | None = None
        candidates: list[int] = []
        for idx, provider in enumerate(self.providers):
            profile = provider.profile
            if self._breaker_enabled(profile) and self.health.is_open(
                self.names[idx], float(getattr(profile, "breaker_cooldown_seconds", 0.0) or 0.0)
            ):
                logger.info("provider '%s' circuit is open; skipping", self.names[idx])
                continue
            candidates.append(idx)
        if not candidates:
            candidates = [0]
        for pos, idx in enumerate(candidates):
            provider = self.providers[idx]
            profile = provider.profile
            try:
                response = await provider.chat(request)
                self.health.record_success(self.names[idx])
                self.last_provider_name = self.names[idx]
                return response
            except _RETRYABLE as exc:
                last_error = exc
                if self._breaker_enabled(profile):
                    self.health.record_failure(
                        self.names[idx],
                        f"{type(exc).__name__}: {getattr(exc, 'message', str(exc))}",
                        threshold=int(getattr(profile, "breaker_failures", 3) or 3),
                    )
                if pos + 1 < len(candidates):
                    logger.warning(
                        "provider '%s' failed (%s); falling back to '%s'",
                        self.names[idx],
                        type(exc).__name__,
                        self.names[candidates[pos + 1]],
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
