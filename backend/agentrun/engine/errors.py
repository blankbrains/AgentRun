from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..providers.base import ContextOverflowError, ProviderError
from ..providers.errors import RateLimitExceeded


class RunFailure(Exception):
    """Terminal, classified failure of a run."""

    def __init__(self, reason: str, message: str, *, detail: dict[str, Any] | None = None):
        super().__init__(message)
        self.reason = reason
        self.message = message
        self.detail = detail or {}


class RunCancelled(Exception):
    pass


class CircuitOpenError(Exception):
    pass


class ResourceBudgetExceeded(RunFailure):
    def __init__(self, message: str):
        super().__init__("budget_exceeded", message)


class CircuitBreaker:
    def __init__(self, failure_threshold: int = 5):
        self.failure_threshold = max(2, int(failure_threshold))
        self.consecutive_failures = 0

    def record_success(self) -> None:
        self.consecutive_failures = 0

    def record_failure(self) -> bool:
        """Return True when the circuit is now open."""
        self.consecutive_failures += 1
        return self.consecutive_failures >= self.failure_threshold


def classify_provider_error(exc: Exception) -> tuple[str, bool]:
    """Map a provider/limiter exception to (failure_reason, retryable_within_call)."""
    if isinstance(exc, ContextOverflowError):
        return "context_overflow", False
    if isinstance(exc, RateLimitExceeded):
        return "rate_limited", False
    if isinstance(exc, ProviderError):
        code = getattr(exc, "code", "provider_error")
        return code, bool(getattr(exc, "retryable", False))
    return "internal_error", False
