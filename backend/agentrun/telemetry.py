"""OpenTelemetry tracing for the agent runtime (optional, env-gated).

When ``AGENTRUN_OTEL_ENABLED=true`` (or ``otlp_endpoint`` is configured), a
tracer provider is installed with an OTLP/HTTP exporter and the engine emits
spans for a run, each agent step, LLM calls and tool executions. Without the
config the module degrades to **no-ops** so tracing adds no dependency and no
latency to local runs and tests.

Usage in the engine::

    span = telemetry.start_span("llm.call", run_id=..., step=...)
    try:
        ...
    finally:
        telemetry.end_span(span, error=None)
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Any, Iterator

logger = logging.getLogger(__name__)

_tracer: Any = None
_enabled: bool = False
_initialized: bool = False


def configure(*, enabled: bool = False, endpoint: str = "", service_name: str = "agentrun", sample_ratio: float = 1.0) -> bool:
    """Install the global tracer provider once; returns whether tracing is active.

    ``endpoint`` empty -> console-free no-op exporter (still useful for tests
    that inspect spans via the SDK's in-memory exporter).
    """
    global _tracer, _enabled, _initialized
    if _initialized:
        return _enabled
    _initialized = True
    if not enabled:
        _enabled = False
        return False
    try:
        from opentelemetry import trace
        from opentelemetry.sdk.resources import SERVICE_NAME, Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except Exception as exc:  # noqa: BLE001 - tracing is optional
        logger.warning("opentelemetry sdk not available (%s); tracing disabled", exc)
        _enabled = False
        return False
    try:
        provider = TracerProvider(resource=Resource.create({SERVICE_NAME: service_name}))
        if endpoint:
            try:
                from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

                provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
            except Exception as exc:  # noqa: BLE001
                logger.warning("OTLP exporter unavailable (%s); spans go to the default recorder", exc)
        trace.set_tracer_provider(provider)
        _tracer = trace.get_tracer("agentrun")
        _enabled = True
        logger.info("OpenTelemetry tracing enabled (endpoint=%s, sample_ratio=%s)", endpoint or "none", sample_ratio)
    except Exception as exc:  # noqa: BLE001
        logger.warning("failed to configure OpenTelemetry (%s); tracing disabled", exc)
        _tracer = None
        _enabled = False
    return _enabled


def enabled() -> bool:
    return _enabled


def is_configured() -> bool:
    return _initialized


def _attrs(attrs: dict[str, Any] | None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in (attrs or {}).items():
        if value is None:
            continue
        if isinstance(value, (str, bool, int, float)):
            out[key] = value
        else:
            out[key] = str(value)[:500]
    return out


def start_span(name: str, *, attributes: dict[str, Any] | None = None, parent: Any = None) -> Any:
    """Start a span, or return None when tracing is disabled."""
    if not _enabled or _tracer is None:
        return None
    try:
        from opentelemetry import trace

        ctx = trace.set_span_in_context(parent) if parent is not None else None
        return _tracer.start_span(name, context=ctx, attributes=_attrs(attributes))
    except Exception:  # noqa: BLE001 - tracing must never break a run
        return None


def end_span(span: Any, *, error: BaseException | None = None, attributes: dict[str, Any] | None = None) -> None:
    if span is None:
        return
    try:
        if attributes:
            span.set_attributes(_attrs(attributes))
        if error is not None:
            span.record_exception(error)
            span.set_status(_status_error(error))
        span.end()
    except Exception:  # noqa: BLE001
        pass


def _status_error(error: BaseException) -> Any:
    from opentelemetry.trace import Status, StatusCode

    return Status(StatusCode.ERROR, f"{type(error).__name__}: {error}"[:200])


@contextmanager
def span(name: str, *, attributes: dict[str, Any] | None = None) -> Iterator[Any]:
    """Context-manager form: records exceptions and ends the span automatically."""
    current = start_span(name, attributes=attributes)
    try:
        yield current
    except BaseException as exc:
        end_span(current, error=exc)
        raise
    else:
        end_span(current)


def reset() -> None:
    """Testing hook: forget the configured state."""
    global _tracer, _enabled, _initialized
    _tracer = None
    _enabled = False
    _initialized = False
