"""End-to-end smoke test for a running AgentRun deployment (mock provider).

Usage:
    python scripts/e2e_smoke.py --base-url http://127.0.0.1:8000/api/v1

Checks:
  - health / benchmark catalog
  - idempotent task creation
  - full execution: trace timeline, token ledger, verification, diff
  - full replay from recorded LLM responses + tool snapshots
  - step-limit failure -> checkpoint resume
  - running cancellation -> checkpoint resume
  - SSE live streaming
  - experiment batch, mock LLM Judge, experiment comparison
  - harness profiles (strict approval), plugin hooks, read-only whitelist policy
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
import uuid

BASE = "http://127.0.0.1:8000/api/v1"
TERMINAL = ("succeeded", "failed", "cancelled")
RESULTS: list[tuple[str, bool, str]] = []


def call(method: str, path: str, body=None, headers: dict | None = None, timeout: float = 30.0):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        BASE + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            try:
                return resp.status, json.loads(raw)
            except Exception:
                return resp.status, raw
    except urllib.error.HTTPError as exc:
        payload = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(payload)
        except Exception:
            return exc.code, payload


def wait_run(run_id: str, timeout: float = 45.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        status, data = call("GET", f"/runs/{run_id}")
        if status == 200:
            last = data
            if data.get("status") in TERMINAL:
                return data
        time.sleep(0.35)
    raise AssertionError(f"run {run_id} did not finish in time: {last and last.get('status')}")


def wait_experiment(exp_id: str, need_judge: bool = False, timeout: float = 90.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        _, data = call("GET", f"/experiments/{exp_id}")
        last = data
        summary = data.get("summary", {})
        done = summary.get("completed") == summary.get("total") and summary.get("total", 0) > 0
        judged = (not need_judge) or summary.get("judged") == summary.get("total")
        if done and judged:
            return data
        time.sleep(0.4)
    raise AssertionError(f"experiment {exp_id} did not finish in time: {last and last.get('summary')}")


def check(name: str, condition: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(condition), detail))
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))


def main() -> None:
    global BASE
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default=BASE)
    args = parser.parse_args()
    BASE = args.base_url.rstrip("/")

    # 1. health + catalog
    status, health = call("GET", "/health")
    check("health & dependencies", status == 200 and health.get("status") == "ok" and health.get("db") == "ok" and health.get("redis") == "ok", json.dumps({k: health.get(k) for k in ("status", "db", "redis", "kafka")}, ensure_ascii=False))
    status, catalog = call("GET", "/benchmarks/tasks")
    check("benchmark catalog >= 50 tasks", status == 200 and catalog.get("total", 0) >= 50, f"total={catalog.get('total')}, categories={len(catalog.get('categories', {}))}")

    # 2. idempotent create + full run
    idem = f"smoke-{uuid.uuid4().hex[:10]}"
    s1, r1 = call("POST", "/runs", {"task_id": "py-fix-001", "provider": "mock"}, {"Idempotency-Key": idem})
    s2, r2 = call("POST", "/runs", {"task_id": "py-fix-001", "provider": "mock"}, {"Idempotency-Key": idem})
    check("idempotent run creation", s1 == 201 and s2 == 200 and r1.get("id") == r2.get("id"), f"first={s1}, replay={s2}, id={r1.get('id')}")
    run = wait_run(r1["id"])
    result = run.get("result") or {}
    check(
        "mock run succeeds with verification",
        run["status"] == "succeeded" and run.get("verification_passed") is True and run["total_tokens"] > 0,
        f"tokens={run['total_tokens']}, steps={run['current_step']}, duration={run['duration_ms']}ms",
    )
    check("workspace diff captured", "if value <= limit:" in (result.get("diff") or ""), f"diff_len={len(result.get('diff') or '')}")

    time.sleep(0.8)
    _, trace = call("GET", f"/runs/{r1['id']}/trace")
    types = [e["type"] for e in trace.get("events", [])]
    needed = {"run.started", "context.built", "llm.response", "tool.call", "tool.result", "checkpoint.saved", "verification.result", "run.finished"}
    check(
        "async trace + token ledger persisted via Kafka consumer",
        needed.issubset(set(types)) and len(trace.get("tokens", [])) >= 4,
        f"events={len(types)}, token_rows={len(trace.get('tokens', []))}",
    )

    # 3. full replay
    s, replay = call("POST", f"/runs/{r1['id']}/replay", {"mode": "full"})
    if s == 201:
        replayed = wait_run(replay["id"])
        time.sleep(0.7)
        _, rtr = call("GET", f"/runs/{replay['id']}/trace")
        tool_events = [e for e in rtr.get("events", []) if e["type"] == "tool.result"]
        replayed_ok = bool(tool_events) and all(e["payload"].get("replayed") for e in tool_events)
        check(
            "full replay (LLM responses + tool snapshots + verifications)",
            replayed["status"] == "succeeded" and replayed.get("verification_passed") is True and replayed_ok,
            f"status={replayed['status']}, replayed_tools={len(tool_events)}, tokens={replayed['total_tokens']}",
        )
    else:
        check("full replay", False, f"HTTP {s}: {replay}")

    # 4. step limit failure -> resume
    s, limited = call("POST", "/runs", {"task_id": "py-fix-003", "provider": "mock", "config": {"limits": {"max_steps": 2}}})
    failed = wait_run(limited["id"])
    s, resumed = call("POST", f"/runs/{limited['id']}/resume")
    after_resume = wait_run(limited["id"])
    time.sleep(0.6)
    _, rtrace = call("GET", f"/runs/{limited['id']}/trace")
    started = [e for e in rtrace.get("events", []) if e["type"] == "run.started"]
    check(
        "failure (step_limit) -> checkpoint resume -> success",
        failed["status"] == "failed"
        and failed["failure_reason"] == "step_limit"
        and s == 200
        and after_resume["status"] == "succeeded"
        and after_resume["resume_count"] >= 1
        and any(e["payload"].get("resumed") for e in started),
        f"first={failed['failure_reason']}@{failed['current_step']} then {after_resume['status']} resume_count={after_resume['resume_count']}",
    )

    # 5. running cancel -> resume
    s, slow = call(
        "POST",
        "/runs",
        {"task_id": "py-fix-005", "provider": "mock", "config": {"mock_step_delay_seconds": 1.2}},
    )
    rid = slow["id"]
    deadline = time.time() + 15
    while time.time() < deadline:
        _, d = call("GET", f"/runs/{rid}")
        if d.get("status") == "running" and d.get("current_step", 0) >= 1:
            break
        time.sleep(0.15)
    s, cancel_resp = call("POST", f"/runs/{rid}/cancel")
    cancelled = wait_run(rid)
    _, cps = call("GET", f"/runs/{rid}/checkpoints")
    resume_ok = False
    resumed_final = {}
    if cancelled["status"] == "cancelled":
        s2, _ = call("POST", f"/runs/{rid}/resume", {"config": {"mock_step_delay_seconds": 0}})
        resumed_final = wait_run(rid, timeout=45)
        resume_ok = s2 == 200 and resumed_final["status"] == "succeeded"
    check(
        "running cancellation (Redis flag) + resume from checkpoint",
        cancelled["status"] == "cancelled" and len(cps.get("items", [])) >= 1 and resume_ok,
        f"cancelled={cancelled['status']}, checkpoints={len(cps.get('items', []))}, resumed={resumed_final.get('status')}",
    )

    # 6. SSE stream (small per-step delay so the run is still alive while we connect)
    s, live = call(
        "POST",
        "/runs",
        {
            "task_id": "py-fix-004",
            "provider": "mock",
            "config": {"mock_step_delay_seconds": 0.35},
        },
    )
    rid = live["id"]
    snapshot_seen = False
    live_events: list[str] = []
    ended = False
    try:
        req = urllib.request.Request(f"{BASE}/runs/{rid}/stream", headers={"Accept": "text/event-stream"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            event_type = None
            for raw in resp:
                line = raw.decode("utf-8").rstrip("\n")
                if line.startswith("event:"):
                    event_type = line[6:].strip()
                elif line.startswith("data:"):
                    if event_type == "snapshot":
                        snapshot_seen = True
                    elif event_type == "run_event":
                        live_events.append(json.loads(line[5:].strip()).get("type"))
                    elif event_type == "end":
                        ended = True
                        break
    except Exception as exc:  # noqa: BLE001
        check("SSE live stream", False, f"stream error: {exc}")
    else:
        check(
            "SSE live stream (snapshot + live events + end)",
            snapshot_seen and ended and "run.finished" in live_events,
            f"live_events={len(live_events)}",
        )
    wait_run(rid)

    # 7. experiment + judge + compare
    s, exp = call(
        "POST",
        "/experiments",
        {"name": f"smoke-optimized-{uuid.uuid4().hex[:4]}", "provider": "mock", "limit": 3, "judge_enabled": True},
    )
    if s == 201:
        report = wait_experiment(exp["id"], need_judge=True)
        summary = report["summary"]
        check(
            "experiment batch + LLM Judge layer",
            summary["total"] == 3 and summary["completed"] == 3 and summary["passed"] == 3 and summary.get("judged") == 3 and summary.get("avg_judge_score") is not None,
            f"pass={summary['passed']}/{summary['total']}, avg_tokens={summary['avg_tokens']}, avg_judge={summary.get('avg_judge_score')}",
        )
    else:
        check("experiment batch + LLM Judge layer", False, f"HTTP {s}: {exp}")
    s, base_exp = call(
        "POST",
        "/experiments",
        {"name": f"smoke-naive-{uuid.uuid4().hex[:4]}", "provider": "mock", "limit": 3, "config": {"context": {"strategy": "naive"}}},
    )
    if s == 201 and "id" in exp:
        base_report = wait_experiment(base_exp["id"])
        s2, comparison = call("GET", f"/experiments/compare?a={base_exp['id']}&b={exp['id']}")
        check(
            "experiment comparison report",
            s2 == 200 and "delta" in comparison and len(comparison.get("items", [])) == 3,
            f"A_pass={base_report['summary']['passed']}/3, B_pass={report['summary']['passed']}/3",
        )
    else:
        check("experiment comparison report", False, f"HTTP {s}: {base_exp}")

    # 8. Harness layer: declarative profiles, plugins, whitelist
    s, profiles = call("GET", "/harness/profiles")
    prof_names = {p["name"] for p in profiles.get("profiles", [])} if isinstance(profiles, dict) else set()
    check(
        "harness profile catalog",
        s == 200 and profiles.get("default") == "coding"
        and {"coding", "coding_strict", "coding_audit", "read_only_analysis"} <= prof_names,
        f"default={profiles.get('default')}, profiles={sorted(prof_names)}",
    )

    # 8a. profile-driven approval gate (request sets only harness.profile)
    s, strict = call(
        "POST", "/runs",
        {"task_id": "py-fix-002", "provider": "mock", "config": {"harness": {"profile": "coding_strict"}}},
    )
    strict_id = strict["id"]
    paused = {}
    deadline = time.time() + 25
    while time.time() < deadline:
        _, paused = call("GET", f"/runs/{strict_id}")
        if paused.get("status") == "waiting_approval" or paused.get("status") in TERMINAL:
            break
        time.sleep(0.2)
    s, _approved = call("POST", f"/runs/{strict_id}/approve", {"decision": "approved", "comment": "smoke ok"})
    strict_final = wait_run(strict_id, timeout=45)
    check(
        "harness profile drives approval gate",
        paused.get("status") == "waiting_approval" and s == 200
        and strict_final["status"] == "succeeded" and strict_final.get("verification_passed") is True,
        f"paused={paused.get('status')} -> approved -> {strict_final['status']}",
    )

    # 8b. plugin lifecycle hooks (bundled audit_log plugin)
    s, audit = call(
        "POST", "/runs",
        {"task_id": "py-fix-006", "provider": "mock", "config": {"harness": {"profile": "coding_audit"}}},
    )
    audit_final = wait_run(audit["id"], timeout=45)
    time.sleep(0.8)
    _, atrace = call("GET", f"/runs/{audit['id']}/trace")
    plugin_hooks = sorted({e["payload"].get("hook") for e in atrace.get("events", []) if e["type"] == "harness.plugin"})
    check(
        "harness plugin hooks emit trace events",
        audit_final["status"] == "succeeded" and "run.start" in plugin_hooks and "run.finish" in plugin_hooks,
        f"hooks={plugin_hooks}",
    )

    # 8c. read-only profile: write tool blocked by whitelist policy
    s, ro = call(
        "POST", "/runs",
        {"task_id": "py-fix-007", "provider": "mock", "config": {"harness": {"profile": "read_only_analysis"}}},
    )
    ro_final = wait_run(ro["id"], timeout=45)
    time.sleep(0.8)
    _, rotrace = call("GET", f"/runs/{ro['id']}/trace")
    blocked = [e for e in rotrace.get("events", []) if e["type"] == "harness.policy_blocked"]
    check(
        "read-only harness blocks write tools (whitelist policy)",
        ro_final["status"] == "succeeded" and bool(blocked)
        and blocked[0]["payload"].get("tool_name") == "edit_file",
        f"status={ro_final['status']}, blocked={[b['payload'].get('tool_name') for b in blocked]}",
    )

    # 9. Platform capabilities: custom tasks, metrics, task catalog
    s, metrics = call("GET", "/metrics")
    check(
        "prometheus metrics endpoint",
        s == 200 and isinstance(metrics, str) and "agentrun_runs_total" in metrics,
        f"HTTP {s}, bytes={len(metrics) if isinstance(metrics, str) else 0}",
    )

    s, task_created = call(
        "POST",
        "/tasks",
        {
            "id": f"smoke-custom-{uuid.uuid4().hex[:8]}",
            "title": "Smoke custom task",
            "issue": "Fix the bug in app/main.py",
            "test_command": "",
            "workspace": {
                "type": "files",
                "files": [{"path": "app/main.py", "content": "def main():\n    return 1\n"}],
            },
        },
    )
    custom_task_id = task_created.get("id") if isinstance(task_created, dict) else None
    check(
        "custom task registration",
        s == 201 and bool(custom_task_id) and task_created.get("source") == "custom",
        f"HTTP {s}, id={custom_task_id}",
    )

    s, task_list = call("GET", "/tasks")
    check(
        "custom task catalog",
        s == 200 and any(item.get("id") == custom_task_id for item in task_list.get("items", [])),
        f"HTTP {s}, total={task_list.get('total') if isinstance(task_list, dict) else '?'}",
    )

    # 9a. run a custom task through the inline-task path
    s, custom_run = call(
        "POST",
        "/runs",
        {
            "task": {
                "id": f"smoke-inline-{uuid.uuid4().hex[:8]}",
                "title": "Inline smoke task",
                "issue": "Return the value 1 from main()",
                "workspace": {
                    "type": "files",
                    "files": [{"path": "app/main.py", "content": "def main():\n    return 1\n"}],
                },
            },
            "provider": "mock",
        },
    )
    custom_run_id = custom_run.get("id") if isinstance(custom_run, dict) else None
    custom_final = wait_run(custom_run_id, timeout=45) if custom_run_id else {}
    check(
        "inline custom task run",
        s == 201 and custom_final.get("status") == "succeeded" and custom_final.get("task_type") == "custom",
        f"HTTP {s}, status={custom_final.get('status')}, type={custom_final.get('task_type')}",
    )

    # 9b. risk/preview metadata present on approval requests
    time.sleep(0.8)
    _, strict_trace = call("GET", f"/runs/{strict_id}/trace")
    approval_events = [e for e in strict_trace.get("events", []) if e["type"] == "approval.requested"]
    gated_calls = approval_events[0]["payload"].get("tool_calls", []) if approval_events else []
    check(
        "approval request carries risk + preview",
        bool(gated_calls) and all("risk" in c and "preview" in c for c in gated_calls),
        f"gated={len(gated_calls)}",
    )

    failed = [name for name, ok, _ in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    if failed:
        print("FAILED:", ", ".join(failed))
        sys.exit(1)


if __name__ == "__main__":
    main()
