from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


def _candidate_dirs(env_value: str, *names: str) -> Path:
    if env_value:
        return Path(env_value).expanduser().resolve()
    here = Path(__file__).resolve()
    candidates: list[Path] = []
    for base in (Path.cwd(), here.parent, here.parent.parent, here.parent.parent.parent):
        for name in names:
            candidates.append(base / name)
            candidates.append(base / "config" / name)
    for candidate in candidates:
        if candidate.exists():
            return candidate.resolve()
    return candidates[0].resolve()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AGENTRUN_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "AgentRun"
    version: str = "0.1.0"

    database_url: str = "postgresql+asyncpg://agentrun:agentrun@localhost:15432/agentrun"
    redis_url: str = "redis://localhost:16379/0"
    kafka_bootstrap_servers: str = "localhost:29092"
    kafka_runs_topic: str = "agentrun.runs"
    kafka_trace_topic: str = "agentrun.trace"
    kafka_trace_dlq_topic: str = "agentrun.trace.dlq"
    kafka_runs_dlq_topic: str = "agentrun.runs.dlq"
    kafka_worker_group: str = "agentrun-workers"
    kafka_trace_group: str = "agentrun-trace-writer"

    default_provider: str = ""
    judge_provider: str = ""
    providers_file: str = ""
    harness_file: str = ""
    benchmarks_dir: str = ""
    data_dir: str = "./data"

    mcp_server_url: str = "http://localhost:8765/mcp"
    mcp_host: str = "0.0.0.0"
    mcp_port: int = 8765

    sandbox_image: str = "agentrun-sandbox:latest"
    sandbox_cpu_limit: float = 1.0
    sandbox_memory_mb: int = 512
    sandbox_pids_limit: int = 64
    sandbox_ttl_seconds: int = 1800
    sandbox_max_output_chars: int = 30000

    worker_max_concurrency: int = 2
    worker_stale_seconds: int = 90
    worker_poll_timeout_ms: int = 500

    api_token: str = ""
    cors_origins: str = "*"

    # Governance defaults (can be tightened per profile / run config).
    approval_timeout_seconds: int = 0  # 0 = waiting_approval never expires
    approval_require_separate_actor: bool = False
    # Role enforcement: when true, callers must present X-AgentRun-Roles and
    # satisfy the endpoint's required role; false keeps the open default.
    auth_require_roles: bool = False
    privacy_redact_traces: bool = True

    # Retention (days; 0 disables the corresponding cleanup).
    retention_trace_days: int = 30
    retention_run_days: int = 90
    retention_memory_days: int = 0

    # Git integration default for runs: initialize a git baseline in the run
    # workspace and commit changes when the run succeeds (per-run
    # config.git_commit.enabled can still override).
    git_commit_enabled: bool = False

    # OpenTelemetry tracing (disabled unless enabled; OTLP/HTTP endpoint).
    otel_enabled: bool = False
    otel_endpoint: str = ""
    otel_service_name: str = "agentrun"

    # Sandbox capacity guard.
    sandbox_max_containers: int = 8
    sandbox_user: str = ""  # optional non-root user inside sandbox (e.g. "1000:1000")

    # Project-level quotas (0 / 0.0 = unlimited). Checked when runs or
    # experiments are created; a per-project override row (project_quotas)
    # takes precedence over these server defaults.
    project_max_concurrent_runs: int = 0
    project_max_runs_per_hour: int = 0
    project_monthly_cost_usd: float = 0.0

    # Allow custom-task workspaces to clone ``file://`` URLs. Disabled by
    # default: a requester could otherwise clone arbitrary host directories
    # (other projects' workspaces, data dir) into a sandbox workspace.
    allow_local_git_clone: bool = False

    # First call latches real ids; tests may override the attribute.
    worker_id: str = f"worker-{os.getpid()}"

    @property
    def providers_path(self) -> Path:
        return _candidate_dirs(self.providers_file, "providers.yaml")

    @property
    def harness_path(self) -> Path:
        return _candidate_dirs(self.harness_file, "harness.yaml")

    @property
    def config_dir(self) -> Path:
        return self.providers_path.parent

    @property
    def benchmarks_path(self) -> Path:
        return _candidate_dirs(self.benchmarks_dir, "benchmarks")

    @property
    def data_path(self) -> Path:
        return Path(self.data_dir).expanduser().resolve()


@lru_cache
def get_settings() -> Settings:
    return Settings()
