from __future__ import annotations

import copy
from typing import Any

DEFAULT_RUN_CONFIG: dict[str, Any] = {
    "context": {
        "strategy": "optimized",  # optimized | naive
        "max_context_tokens": 24000,
        "reserve_output_tokens": 2048,
        "keep_recent_rounds": 3,
        "tool_output": {
            "tier1_trigger_tokens": 1500,
            "tier1_keep_tokens": 800,
            "tier2_trigger_tokens": 6000,
            "tier2_keep_tokens": 400,
            "hard_keep_tokens": 200,
        },
        "enable_truncation": True,
        "enable_tool_result_clearing": True,
        "enable_compaction": True,
        "enable_model_compaction": False,  # optional LLM summary compaction (extra LLM call)
        "enable_state_recovery": True,
        "enable_memory_flush_prompt": True,
        "clear_reasoning_content": True,
        "summary_token_budget": 600,
    },
    "limits": {
        "max_steps": 12,
        "max_run_seconds": 900,
        "max_tokens_per_run": 120000,
        "max_tool_timeout_seconds": 120,
        "max_output_chars": 20000,
        "llm_max_retries": 2,
        "llm_backoff_base_seconds": 1.0,
        "llm_backoff_max_seconds": 20.0,
        "circuit_breaker_failures": 5,
        "rate_limit_max_wait_seconds": 30,
        "tool_timeout_seconds": 45,
        "max_output_tokens": 2048,
        "max_cost_usd": 0.0,  # 0 disables the per-run money budget check
        "llm_stream": True,  # stream model deltas (llm.delta events) when the provider supports it
        "tool_choice": "auto",  # auto | required | none | "<tool_name>"
        "reasoning_effort": "",  # low | medium | high | xhigh ("" = provider default)
    },
    "verification": {
        "enabled": True,
        "timeout_seconds": 120,
    },
    "evaluation": {
        "judge": {
            "enabled": False,
            "provider": None,
            "model": None,
        }
    },
    "replay": {
        "mode": "full",
    },
    "memory": {
        "enabled": True,
        "write_enabled": True,
        "tool": True,  # expose the model-driven `memory` tool (view/create/str_replace/insert/delete)
        "scope_mode": "category",  # category | task | global
        "max_items": 3,
        "token_budget": 350,
        "min_confidence": 0.5,
        "retrieval": "bm25",  # bm25 | lexical (legacy keyword overlap)
        "ttl_days": 0,  # >0: consolidated memories expire N days after creation
        "merge_threshold": 0.8,  # Jaccard similarity at/above which a new memory merges into an existing one (0 disables)
    },
    "planning": {
        "enabled": True,
    },
    "tools": {
        "parallel_readonly": True,
        "max_repeated_calls": 3,
    },
    "approval": {
        "enabled": False,
        "tools": ["run_command"],
        "timeout_seconds": 0,  # 0 = inherit server default, then never expires
    },
    "harness": {
        "profile": "",
        "plugins": [],
        "explicit": [],
    },
    "git_commit": {
        "enabled": False,  # commit workspace changes when a run succeeds
        "message": "",  # optional prefix; a deterministic default is generated
    },
    "progress": {
        "enabled": True,  # inject AGENTRUN_PROGRESS.md into the prompt when present
        "clean_state_check": False,  # block success while progress has blockers
    },
    "mock_step_delay_seconds": 0.0,
}


def deep_merge(base: dict[str, Any], override: dict[str, Any] | None) -> dict[str, Any]:
    result = copy.deepcopy(base)
    if not override:
        return result
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _clamp_int(value: Any, lo: int, hi: int, default: int) -> int:
    try:
        ivalue = int(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, ivalue))


def _clamp_float(value: Any, lo: float, hi: float, default: float) -> float:
    try:
        fvalue = float(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, fvalue))


# Sections whose effective value can be supplied by a harness profile. When a
# caller writes one of them in a run request it is recorded in
# ``config.harness.explicit`` so resolve_harness() knows it was an explicit
# override (not merely a normalized default) and lets it take precedence over the profile.
HARNESS_SECTIONS: tuple[str, ...] = ("approval", "planning", "memory", "tools", "verification")


def _server_git_commit_default() -> bool:
    """AGENTRUN_GIT_COMMIT=true enables git commits for every run by default."""
    try:
        from .config import get_settings

        return bool(getattr(get_settings(), "git_commit_enabled", False))
    except Exception:  # noqa: BLE001 - settings must never break config normalization
        return False


def normalize_run_config(override: dict[str, Any] | None = None) -> dict[str, Any]:
    """Merge defaults with per-run overrides and clamp unsafe values."""
    raw = override if isinstance(override, dict) else {}
    raw_harness = raw.get("harness") if isinstance(raw.get("harness"), dict) else {}
    marker_present = isinstance(raw_harness.get("explicit"), list)
    explicit: set[str] = {str(x) for x in (raw_harness.get("explicit") or []) if str(x) in HARNESS_SECTIONS} if marker_present else set()
    if marker_present:
        for section in HARNESS_SECTIONS:
            if section in raw and raw.get(section) != DEFAULT_RUN_CONFIG.get(section):
                explicit.add(section)
    else:
        explicit.update(section for section in HARNESS_SECTIONS if section in raw)
    cfg = deep_merge(DEFAULT_RUN_CONFIG, override)
    ctx = cfg["context"]
    ctx["strategy"] = "naive" if str(ctx.get("strategy", "optimized")).lower() == "naive" else "optimized"
    ctx["max_context_tokens"] = _clamp_int(ctx.get("max_context_tokens"), 1024, 1_000_000, 24000)
    ctx["reserve_output_tokens"] = _clamp_int(ctx.get("reserve_output_tokens"), 256, 32768, 2048)
    ctx["keep_recent_rounds"] = _clamp_int(ctx.get("keep_recent_rounds"), 1, 12, 3)
    ctx["summary_token_budget"] = _clamp_int(ctx.get("summary_token_budget"), 120, 4000, 600)
    tiers = ctx["tool_output"]
    tiers["tier1_trigger_tokens"] = _clamp_int(tiers.get("tier1_trigger_tokens"), 100, 100000, 1500)
    tiers["tier1_keep_tokens"] = _clamp_int(tiers.get("tier1_keep_tokens"), 50, tiers["tier1_trigger_tokens"], 800)
    tiers["tier2_trigger_tokens"] = _clamp_int(
        tiers.get("tier2_trigger_tokens"), tiers["tier1_trigger_tokens"], 200000, 6000
    )
    tiers["tier2_keep_tokens"] = _clamp_int(tiers.get("tier2_keep_tokens"), 40, tiers["tier2_trigger_tokens"], 400)
    tiers["hard_keep_tokens"] = _clamp_int(tiers.get("hard_keep_tokens"), 20, tiers["tier2_keep_tokens"], 200)
    for flag in (
        "enable_truncation",
        "enable_tool_result_clearing",
        "enable_compaction",
        "enable_model_compaction",
        "enable_state_recovery",
        "enable_memory_flush_prompt",
        "clear_reasoning_content",
    ):
        ctx[flag] = bool(ctx.get(flag, True))

    lim = cfg["limits"]
    lim["max_steps"] = _clamp_int(lim.get("max_steps"), 1, 60, 12)
    lim["max_run_seconds"] = _clamp_int(lim.get("max_run_seconds"), 10, 7200, 900)
    lim["max_tokens_per_run"] = _clamp_int(lim.get("max_tokens_per_run"), 1000, 2_000_000, 120000)
    lim["max_tool_timeout_seconds"] = _clamp_int(lim.get("max_tool_timeout_seconds"), 5, 600, 120)
    lim["max_output_chars"] = _clamp_int(lim.get("max_output_chars"), 1000, 200000, 20000)
    lim["llm_max_retries"] = _clamp_int(lim.get("llm_max_retries"), 0, 8, 2)
    lim["llm_backoff_base_seconds"] = _clamp_float(lim.get("llm_backoff_base_seconds"), 0.0, 30.0, 1.0)
    lim["llm_backoff_max_seconds"] = _clamp_float(lim.get("llm_backoff_max_seconds"), 0.0, 120.0, 20.0)
    lim["circuit_breaker_failures"] = _clamp_int(lim.get("circuit_breaker_failures"), 2, 30, 5)
    lim["rate_limit_max_wait_seconds"] = _clamp_float(lim.get("rate_limit_max_wait_seconds"), 0.0, 300.0, 30.0)
    lim["tool_timeout_seconds"] = _clamp_int(lim.get("tool_timeout_seconds"), 1, lim["max_tool_timeout_seconds"], 45)
    lim["max_output_tokens"] = _clamp_int(lim.get("max_output_tokens"), 64, 32768, 2048)
    lim["max_cost_usd"] = _clamp_float(lim.get("max_cost_usd"), 0.0, 1_000_000.0, 0.0)
    raw_choice = lim.get("tool_choice", "auto")
    if isinstance(raw_choice, dict):
        lim["tool_choice"] = raw_choice
    else:
        choice = str(raw_choice or "auto").strip()
        lim["tool_choice"] = choice if choice in ("auto", "required", "none") or len(choice) <= 64 else "auto"
    effort = str(lim.get("reasoning_effort", "") or "").strip().lower()
    lim["reasoning_effort"] = effort if effort in ("low", "medium", "high", "xhigh") else ""

    cfg["mock_step_delay_seconds"] = _clamp_float(cfg.get("mock_step_delay_seconds"), 0.0, 10.0, 0.0)
    ver = cfg["verification"]
    ver["enabled"] = bool(ver.get("enabled", True))
    ver["timeout_seconds"] = _clamp_int(ver.get("timeout_seconds"), 5, 600, 120)

    mem = cfg["memory"]
    mem["enabled"] = bool(mem.get("enabled", True))
    mem["write_enabled"] = bool(mem.get("write_enabled", True))
    mem["tool"] = bool(mem.get("tool", True))
    if str(mem.get("scope_mode", "category")) not in ("category", "task", "global"):
        mem["scope_mode"] = "category"
    mem["max_items"] = _clamp_int(mem.get("max_items"), 0, 10, 3)
    mem["token_budget"] = _clamp_int(mem.get("token_budget"), 80, 2000, 350)
    mem["min_confidence"] = _clamp_float(mem.get("min_confidence"), 0.0, 1.0, 0.5)
    if str(mem.get("retrieval", "bm25")).lower() not in ("bm25", "lexical"):
        mem["retrieval"] = "bm25"
    else:
        mem["retrieval"] = str(mem.get("retrieval", "bm25")).lower()
    mem["ttl_days"] = _clamp_int(mem.get("ttl_days"), 0, 3650, 0)
    mem["merge_threshold"] = _clamp_float(mem.get("merge_threshold"), 0.0, 1.0, 0.8)

    cfg["planning"]["enabled"] = bool((cfg.get("planning") or {}).get("enabled", True))

    tools_cfg = cfg["tools"]
    tools_cfg["parallel_readonly"] = bool(tools_cfg.get("parallel_readonly", True))
    tools_cfg["max_repeated_calls"] = _clamp_int(tools_cfg.get("max_repeated_calls"), 2, 20, 3)

    approval = cfg["approval"]
    approval["enabled"] = bool(approval.get("enabled", False))
    allowed_tools = {"search_code", "read_file", "edit_file", "run_command", "update_plan", "memory"}
    raw_tools = approval.get("tools")
    if not isinstance(raw_tools, list):
        raw_tools = ["run_command"]
    approval["tools"] = [str(t) for t in raw_tools if str(t) in allowed_tools]
    approval["timeout_seconds"] = _clamp_int(approval.get("timeout_seconds"), 0, 86400, 0)

    harness = cfg.get("harness") if isinstance(cfg.get("harness"), dict) else {}
    harness["profile"] = str(harness.get("profile") or "").strip()[:120]
    raw_plugins = harness.get("plugins")
    if not isinstance(raw_plugins, list):
        raw_plugins = []
    harness["plugins"] = [str(pl).strip() for pl in raw_plugins if str(pl).strip()][:10]
    harness["explicit"] = sorted(explicit)
    cfg["harness"] = harness

    # git integration: server env default applies only when the run did not
    # state its own preference (explicit config.git_commit.enabled wins).
    git_cfg = cfg.get("git_commit") if isinstance(cfg.get("git_commit"), dict) else {}
    raw_git = raw.get("git_commit") if isinstance(raw.get("git_commit"), dict) else {}
    if "enabled" not in raw_git and _server_git_commit_default():
        git_cfg["enabled"] = True
    git_cfg["enabled"] = bool(git_cfg.get("enabled", False))
    git_cfg["message"] = str(git_cfg.get("message") or "")[:200]
    cfg["git_commit"] = git_cfg

    progress_cfg = cfg.get("progress") if isinstance(cfg.get("progress"), dict) else {}
    progress_cfg["enabled"] = bool(progress_cfg.get("enabled", True))
    progress_cfg["clean_state_check"] = bool(progress_cfg.get("clean_state_check", False))
    cfg["progress"] = progress_cfg

    lim["llm_stream"] = bool(lim.get("llm_stream", True))
    return cfg
