"""Provider health probing and a lightweight per-provider circuit breaker.

Two small pieces used by the fallback chain and the API:

* ``ProviderHealth`` - an in-process breaker per provider name. Consecutive
  *retryable* failures trip it open for a cooldown window; during cooldown the
  ``ProviderChain`` skips that provider so requests go straight to a healthy
  fallback. A success closes the breaker again.
* ``probe_provider(profile)`` - an active health check (GET ``health_path`` or
  the OpenAI-compatible ``/models`` endpoint) with a short timeout. Used by
  ``GET /providers/health`` and the UI; failures just report ``ok: false``.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from .base import ProviderProfile

logger = logging.getLogger(__name__)


@dataclass
class _BreakerState:
    consecutive_failures: int = 0
    opened_at: float | None = None
    total_failures: int = 0
    total_successes: int = 0
    last_error: str = ""
    last_change_at: float | None = None


class ProviderHealth:
    """In-process circuit breaker registry keyed by provider name."""

    def __init__(self) -> None:
        self._states: dict[str, _BreakerState] = {}

    def reset(self) -> None:
        self._states.clear()

    def _state(self, provider: str) -> _BreakerState:
        return self._states.setdefault(provider, _BreakerState())

    def is_open(self, provider: str, cooldown_seconds: float) -> bool:
        if cooldown_seconds <= 0:
            return False
        state = self._state(provider)
        if state.opened_at is None:
            return False
        if time.monotonic() - state.opened_at >= cooldown_seconds:
            # half-open: allow a trial request; failures will re-open it
            state.opened_at = None
            return False
        return True

    def record_success(self, provider: str) -> None:
        state = self._state(provider)
        state.consecutive_failures = 0
        state.opened_at = None
        state.total_successes += 1
        state.last_change_at = time.time()

    def record_failure(self, provider: str, error: str, *, threshold: int = 3) -> bool:
        """Record a retryable failure; returns True when this trips the breaker."""
        state = self._state(provider)
        state.consecutive_failures += 1
        state.total_failures += 1
        state.last_error = (error or "")[:300]
        state.last_change_at = time.time()
        if threshold > 0 and state.consecutive_failures >= threshold:
            state.opened_at = time.monotonic()
            logger.warning(
                "provider '%s' circuit breaker opened after %s consecutive failures: %s",
                provider,
                state.consecutive_failures,
                state.last_error,
            )
            return True
        return False

    def snapshot(self, provider: str, *, cooldown_seconds: float = 0.0, threshold: int = 0) -> dict[str, Any]:
        state = self._state(provider)
        is_open = state.opened_at is not None and (
            cooldown_seconds <= 0 or (time.monotonic() - state.opened_at) < cooldown_seconds
        )
        retry_in = 0.0
        if is_open and cooldown_seconds > 0 and state.opened_at is not None:
            retry_in = max(0.0, cooldown_seconds - (time.monotonic() - state.opened_at))
        return {
            "provider": provider,
            "state": "open" if is_open else "closed",
            "consecutive_failures": state.consecutive_failures,
            "threshold": threshold,
            "retry_in_seconds": round(retry_in, 1),
            "total_failures": state.total_failures,
            "total_successes": state.total_successes,
            "last_error": state.last_error,
            "last_change_at": state.last_change_at,
        }


# Process-wide registry shared by API / worker processes (one per process).
provider_health = ProviderHealth()


def _probe_url(profile: ProviderProfile) -> str:
    base = (profile.base_url or "").rstrip("/")
    if profile.health_path:
        return f"{base}/{profile.health_path.lstrip('/')}"
    if profile.type in ("anthropic", "claude"):
        return f"{base}/models" if not base.endswith("/v1") else f"{base}/models"
    return f"{base}/models"


async def probe_provider(profile: ProviderProfile, *, timeout: float = 5.0) -> dict[str, Any]:
    """Active health check. Never raises; returns ``{ok, status, latency_ms, detail}``."""
    if profile.type == "mock":
        return {"provider": profile.name, "ok": True, "status": 200, "latency_ms": 0, "detail": "mock provider"}
    if profile.requires_api_key and not profile.api_key:
        return {
            "provider": profile.name,
            "ok": False,
            "status": None,
            "latency_ms": 0,
            "detail": "API key is not configured",
        }
    url = _probe_url(profile)
    headers = dict(profile.headers or {})
    if profile.type in ("anthropic", "claude"):
        headers.setdefault("anthropic-version", "2023-06-01")
        if profile.api_key:
            headers.setdefault("x-api-key", profile.api_key)
    elif profile.api_key:
        has_auth = any(k.lower() == "authorization" for k in headers)
        if not has_auth:
            headers["Authorization"] = f"Bearer {profile.api_key}"
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.get(url, headers=headers)
        latency_ms = int((time.perf_counter() - started) * 1000)
        ok = 200 <= response.status_code < 400
        detail = "" if ok else f"HTTP {response.status_code}: {(response.text or '')[:160]}"
        return {
            "provider": profile.name,
            "ok": ok,
            "status": response.status_code,
            "latency_ms": latency_ms,
            "detail": detail or "ok",
        }
    except Exception as exc:  # noqa: BLE001 - health probe reports, never raises
        latency_ms = int((time.perf_counter() - started) * 1000)
        return {
            "provider": profile.name,
            "ok": False,
            "status": None,
            "latency_ms": latency_ms,
            "detail": f"{type(exc).__name__}: {exc}"[:200],
        }
