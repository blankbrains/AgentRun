from __future__ import annotations

import importlib
from pathlib import Path

import pytest


def test_telemetry_is_noop_when_disabled():
    from agentrun import telemetry

    telemetry.reset()
    assert telemetry.configure(enabled=False) is False
    assert telemetry.enabled() is False
    span = telemetry.start_span("agentrun.test")
    assert span is None
    telemetry.end_span(span)  # must not raise
    with telemetry.span("agentrun.test", attributes={"k": "v"}):
        pass
    telemetry.reset()


def test_telemetry_records_spans_when_enabled():
    pytest.importorskip("opentelemetry.sdk.trace")
    from opentelemetry import trace
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from agentrun import telemetry

    telemetry.reset()
    # replace the provider with one that records into memory
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider

    exporter = InMemorySpanExporter()
    provider = TracerProvider(resource=Resource.create({"service.name": "agentrun-test"}))
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    telemetry._tracer = trace.get_tracer("agentrun")
    telemetry._enabled = True
    telemetry._initialized = True

    with telemetry.span("agentrun.llm.call", attributes={"llm.model": "m", "llm.extra": ["x"]}):
        pass
    span = telemetry.start_span("agentrun.tool.call", attributes={"tool.name": "read_file"})
    telemetry.end_span(span, error=RuntimeError("boom"))

    names = [s.name for s in exporter.get_finished_spans()]
    assert "agentrun.llm.call" in names and "agentrun.tool.call" in names
    tool_span = next(s for s in exporter.get_finished_spans() if s.name == "agentrun.tool.call")
    assert tool_span.attributes.get("tool.name") == "read_file"
    assert tool_span.status.status_code.name == "ERROR"
    telemetry.reset()


def test_alembic_has_loadable_baseline_migration():
    pytest.importorskip("alembic")
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    backend = Path(__file__).resolve().parent.parent
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    assert heads == ["0002_memory_governance"]
    revisions = list(script.walk_revisions())
    assert revisions[0].revision == "0002_memory_governance"
    assert revisions[0].down_revision == "0001_baseline"
    assert revisions[-1].revision == "0001_baseline"
    assert revisions[-1].down_revision is None


def test_init_db_migrations_dir_is_discoverable_and_alembic_is_optional(monkeypatch):
    from agentrun import db

    assert db._migrations_dir() is not None
    # when alembic is not importable init_db falls back to create_all
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "alembic" or name.startswith("alembic."):
            raise ImportError("no alembic")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    import asyncio

    assert asyncio.run(db._try_alembic_upgrade()) is False
