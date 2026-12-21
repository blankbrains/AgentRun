"""End-to-end smoke test for a running AgentRun deployment (mock provider).

Usage:
    python scripts/e2e_smoke.py --base-url http://127.0.0.1:8000/api/v1
    # against a deployment with AGENTRUN_AUTH_REQUIRE_ROLES=true:
    python scripts/e2e_smoke.py --roles admin,approver,requester

Checks:
  - health / benchmark catalog
  - idempotent task creation
  - full execution: trace timeline, token ledger, verification, diff
  - full replay from recorded LLM responses + tool snapshots
  - step-limit failure -> checkpoint resume
  - running cancellation -> checkpoint resume
  - SSE live streaming (+ coalesced llm.delta events)
  - experiment batch, mock LLM Judge, experiment comparison
  - harness profiles (strict approval), plugin hooks, read-only whitelist policy
  - sub-agent tool, git integration, long-horizon progress clean-state gate,
    operator roles, approvals inbox, project quotas, metrics
  - run list search (q), status/provider filters, pagination, project scope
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
# Extra headers sent on every call (operator identity / roles / project).
# Populated from --roles / --actor / --project.
DEFAULT_HEADERS: dict[str, str] = {}


def call(method: str, path: str, body=None, headers: dict | None = None, timeout: float = 30.0):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        BASE + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json", **DEFAULT_HEADERS, **(headers or {})},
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
    parser.add_argument("--roles", default="", help="X-AgentRun-Roles value for strict-role deployments")
    parser.add_argument("--actor", default="", help="X-AgentRun-Actor value for audit records")
    parser.add_argument("--project", default="", help="X-AgentRun-Project value")
    args = parser.parse_args()
    BASE = args.base_url.rstrip("/")
    if args.roles:
        DEFAULT_HEADERS["X-AgentRun-Roles"] = args.roles
    if args.actor:
        DEFAULT_HEADERS["X-AgentRun-Actor"] = args.actor
    if args.project:
        DEFAULT_HEADERS["X-AgentRun-Project"] = args.project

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

    # 6. SSE stream (short per-step delay so the run is still running when we connect)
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
    delta_chunks = 0
    delta_text = ""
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
                        ev = json.loads(line[5:].strip())
                        live_events.append(ev.get("type"))
                        if ev.get("type") == "llm.delta":
                            delta_chunks += 1
                            delta_text += str((ev.get("payload") or {}).get("text") or "")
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
    check(
        "streaming emits coalesced llm.delta events over SSE",
        delta_chunks >= 1 and bool(delta_text.strip()),
        f"delta_chunks={delta_chunks}, chars={len(delta_text)}",
    )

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
    # Approvals may require a separate actor from the requester
    # (AGENTRUN_APPROVAL_REQUIRE_SEPARATE_ACTOR=true), so the e2e approves with
    # an explicit approver identity instead of the default caller.
    s, _approved = call(
        "POST",
        f"/runs/{strict_id}/approve",
        {"decision": "approved", "comment": "smoke ok"},
        headers={"X-AgentRun-Actor": "e2e-approver", "X-AgentRun-Roles": "approver,admin"},
    )
    strict_final = wait_run(strict_id, timeout=45)
    check(
        "harness profile drives approval gate",
        paused.get("status") == "waiting_approval" and s == 200
        and strict_final["status"] == "succeeded" and strict_final.get("verification_passed") is True,
        f"paused={paused.get('status')} -> approved -> {strict_final['status']}",
    )

    # 8a2. separation of duties: the requester cannot approve their own run
    requester_actor = f"req-{uuid.uuid4().hex[:6]}"
    requester_headers = {"X-AgentRun-Actor": requester_actor, "X-AgentRun-Roles": "requester"}
    s, own = call(
        "POST",
        "/runs",
        {"task_id": "py-fix-002", "provider": "mock", "config": {"harness": {"profile": "coding_strict"}}},
        headers=requester_headers,
    )
    own_id = own.get("id") if isinstance(own, dict) else None
    own_state = None
    if own_id:
        deadline = time.time() + 25
        while time.time() < deadline:
            _, cur = call("GET", f"/runs/{own_id}")
            own_state = cur.get("status")
            if own_state in ("waiting_approval",) or own_state in TERMINAL:
                break
            time.sleep(0.2)
    # 1) a requester has no approval role at all -> 403 (role check)
    s_self, self_resp = (
        call("POST", f"/runs/{own_id}/approve", {"decision": "approved"}, headers=requester_headers)
        if own_id
        else (0, {})
    )
    check(
        "approvals require approver role (requester cannot approve)",
        own_id is not None and own_state == "waiting_approval" and s_self == 403,
        f"state={own_state}, self_approve_http={s_self}, detail={str(self_resp)[:100]}",
    )
    # 2) same actor holding the approver role is refused when the server
    #    enforces separation of duties (approval_require_separate_actor)
    _, meta = call("GET", "/meta")
    separate = bool(isinstance(meta, dict) and meta.get("approval_require_separate_actor"))
    if own_id and own_state == "waiting_approval" and separate:
        s_same, same_resp = call(
            "POST",
            f"/runs/{own_id}/approve",
            {"decision": "approved"},
            headers={"X-AgentRun-Actor": requester_actor, "X-AgentRun-Roles": "approver,admin"},
        )
        check(
            "separation of duties: requester actor cannot approve own run even with approver role",
            s_same == 403 and "different actor" in str(same_resp),
            f"http={s_same}, detail={str(same_resp)[:100]}",
        )
    # 3) a separate approver actor can decide (reject -> run terminates)
    if own_id and own_state == "waiting_approval":
        s_other, _other = call(
            "POST",
            f"/runs/{own_id}/approve",
            {"decision": "rejected", "comment": "e2e cleanup"},
            headers={"X-AgentRun-Actor": "e2e-approver", "X-AgentRun-Roles": "approver,admin"},
        )
        final_own = wait_run(own_id, timeout=45)
        check(
            "a separate approver can decide the gated run",
            s_other == 200 and final_own.get("status") in TERMINAL,
            f"approve_http={s_other}, final={final_own.get('status')}",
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

    # 10. Round-3 capabilities on a live deployment
    # 10a. sub-agent tool: custom task whose scripted plan calls spawn_agent
    subagent_plan = [
        {
            "tool": "spawn_agent",
            "arguments": {
                "task": "Find where the greeting is built",
                "context": "app/main.py",
                "max_steps": 3,
            },
        },
        {"final": "Greeting located in app/main.py."},
    ]
    s, sub_run = call(
        "POST",
        "/runs",
        {
            "task": {
                "id": f"smoke-subagent-{uuid.uuid4().hex[:8]}",
                "title": "Sub-agent smoke",
                "issue": "Use a sub-agent to locate the greeting",
                "workspace": {
                    "type": "files",
                    "files": [{"path": "app/main.py", "content": "def greet():\n    return 'hi'\n"}],
                },
            },
            "provider": "mock",
            "config": {"mock_plan": subagent_plan},
        },
    )
    sub_final = wait_run(sub_run.get("id"), timeout=45) if isinstance(sub_run, dict) and sub_run.get("id") else {}
    time.sleep(0.8)
    _, sub_trace = call("GET", f"/runs/{sub_run.get('id')}/trace") if sub_run.get("id") else (0, {})
    sub_events = [e for e in sub_trace.get("events", []) if e["type"] == "subagent.finished"]
    check(
        "sub-agent spawns with isolated read-only loop",
        s == 201 and sub_final.get("status") == "succeeded" and bool(sub_events)
        and sub_events[0]["payload"].get("ok") is True,
        f"HTTP {s}, status={sub_final.get('status')}, steps={sub_events[0]['payload'].get('steps') if sub_events else None}",
    )

    # 10b. git integration: baseline + commit on success
    s, git_run = call(
        "POST",
        "/runs",
        {
            "task_id": "py-fix-001",
            "provider": "mock",
            "config": {"git_commit": {"enabled": True, "message": "smoke:"}},
        },
    )
    git_final = wait_run(git_run.get("id"), timeout=45) if isinstance(git_run, dict) and git_run.get("id") else {}
    git_info = (git_final.get("result") or {}).get("git") or {}
    time.sleep(0.8)
    _, git_trace = call("GET", f"/runs/{git_run.get('id')}/trace") if git_run.get("id") else (0, {})
    git_events = [e for e in git_trace.get("events", []) if e["type"] == "git.committed"]
    check(
        "git baseline + commit on success",
        s == 201 and git_final.get("status") == "succeeded"
        and git_info.get("ok") is True and git_info.get("committed") is True
        and bool(git_info.get("commit")) and bool(git_events),
        f"HTTP {s}, status={git_final.get('status')}, git={git_info.get('ok')}/{git_info.get('committed')}",
    )

    # 10c. long-horizon progress clean-state gate: a scripted plan that writes a
    # progress file with a blocker cannot finish until the blocker is cleared.
    blocker_plan = [
        {
            "tool": "edit_file",
            "arguments": {
                "path": "AGENTRUN_PROGRESS.md",
                "mode": "create",
                "new_str": (
                    "# AgentRun progress\n\n"
                    "<!-- AGENTRUN_PROGRESS "
                    + json.dumps({"completed": ["read repo"], "next": ["fix"], "blockers": ["needs decision"]})
                    + " -->\n"
                ),
            },
        },
        {"final": "Tried to finish while blocked."},
    ]
    s, prog_run = call(
        "POST",
        "/runs",
        {
            "task": {
                "id": f"smoke-progress-{uuid.uuid4().hex[:8]}",
                "title": "Progress gate smoke",
                "issue": "Finish only when progress is clean",
                "workspace": {"type": "files", "files": [{"path": "app/main.py", "content": "x = 1\n"}]},
            },
            "provider": "mock",
            "config": {"mock_plan": blocker_plan, "progress": {"clean_state_check": True}},
        },
    )
    prog_final = wait_run(prog_run.get("id"), timeout=45) if isinstance(prog_run, dict) and prog_run.get("id") else {}
    time.sleep(0.8)
    _, prog_trace = call("GET", f"/runs/{prog_run.get('id')}/trace") if prog_run.get("id") else (0, {})
    prog_events = [e for e in prog_trace.get("events", []) if e["type"] == "progress.clean_state_failed"]
    check(
        "progress clean-state gate blocks completion on blockers",
        s == 201 and bool(prog_events) and prog_final.get("status") in ("succeeded", "failed", "cancelled"),
        f"HTTP {s}, status={prog_final.get('status')}, blocked_events={len(prog_events)}",
    )

    # 10d. operator roles: viewer can read but cannot mutate
    s_view, _ = call("GET", "/runs", headers={"X-AgentRun-Roles": "viewer"})
    s_view_post, _ = call(
        "POST",
        "/runs",
        {"task_id": "py-fix-001", "provider": "mock"},
        headers={"X-AgentRun-Roles": "viewer"},
    )
    s_req_post, req_run = call(
        "POST",
        "/runs",
        {"task_id": "py-fix-001", "provider": "mock"},
        headers={"X-AgentRun-Roles": "requester"},
    )
    if s_req_post == 201 and isinstance(req_run, dict) and req_run.get("id"):
        wait_run(req_run["id"], timeout=45)
    check(
        "role policy: viewer is read-only, requester can submit",
        s_view == 200 and s_view_post == 403 and s_req_post == 201,
        f"view GET={s_view}, view POST={s_view_post}, requester POST={s_req_post}",
    )

    # 10e. approvals inbox aggregates pending runs across the deployment
    s, inbox = call("GET", "/approvals/pending")
    inbox_items = inbox.get("items", []) if isinstance(inbox, dict) else []
    check(
        "approvals inbox endpoint",
        s == 200 and isinstance(inbox_items, list),
        f"HTTP {s}, pending={len(inbox_items)}",
    )

    # 10f. project quota endpoint + enforcement (per-project hourly quota = 1)
    quota_project = f"smoke-quota-{uuid.uuid4().hex[:6]}"
    s_put, quota_info = call(
        "PUT",
        f"/projects/{quota_project}/quota",
        {"max_runs_per_hour": 1, "max_concurrent_runs": None, "monthly_cost_usd": None},
        headers={"X-AgentRun-Roles": "admin"},
    )
    s_q1, q_run1 = call(
        "POST", "/runs", {"task_id": "py-fix-001", "provider": "mock", "project_id": quota_project}
    )
    s_q2, q_resp2 = call(
        "POST", "/runs", {"task_id": "py-fix-001", "provider": "mock", "project_id": quota_project}
    )
    if s_q1 == 201 and isinstance(q_run1, dict) and q_run1.get("id"):
        wait_run(q_run1["id"], timeout=45)
    check(
        "project quota override enforced with 429",
        s_put == 200 and s_q1 == 201 and s_q2 == 429,
        f"PUT={s_put}, first={s_q1}, second={s_q2}, detail={str(q_resp2)[:120] if s_q2 != 429 else 'quota'}",
    )

    # 10g. metrics expose new dimensions (tool errors / failure reasons / judge score)
    s, metrics = call("GET", "/metrics")
    body = metrics if isinstance(metrics, str) else ""
    check(
        "metrics expose tool / failure / judge dimensions",
        s == 200 and "agentrun_tool_results_total" in body and "agentrun_runs_failed_total" in body,
        f"HTTP {s}, bytes={len(body)}",
    )

    # 11. Round-4 capabilities
    # 11a. Skills progressive disclosure: index in prompt, body via `skill` tool
    skill_md = (
        "---\nname: smoke-skill\ndescription: Smoke test skill for e2e\n---\n\n"
        "# Smoke Skill\nAlways reply with the marker SKILL_BODY_LOADED.\n"
    )
    skill_plan = [
        {"tool": "skill", "arguments": {"name": "smoke-skill"}},
        {"final": "Loaded the smoke skill."},
    ]
    s, skill_run = call(
        "POST",
        "/runs",
        {
            "task": {
                "id": f"smoke-skill-{uuid.uuid4().hex[:8]}",
                "title": "Skill smoke",
                "issue": "Use the smoke skill",
                "workspace": {
                    "type": "files",
                    "files": [
                        {"path": ".agentrun/skills/smoke-skill/SKILL.md", "content": skill_md},
                        {"path": "app/main.py", "content": "x = 1\n"},
                    ],
                },
            },
            "provider": "mock",
            "config": {"mock_plan": skill_plan},
        },
    )
    skill_final = wait_run(skill_run.get("id"), timeout=45) if isinstance(skill_run, dict) and skill_run.get("id") else {}
    time.sleep(0.8)
    _, skill_trace = call("GET", f"/runs/{skill_run.get('id')}/trace") if skill_run.get("id") else (0, {})
    skill_results = [
        e for e in skill_trace.get("events", [])
        if e["type"] == "tool.result" and e["payload"].get("tool_name") == "skill"
    ]
    check(
        "skills load body on demand via `skill` tool",
        s == 201 and skill_final.get("status") == "succeeded"
        and bool(skill_results) and "SKILL_BODY_LOADED" in str(skill_results[0]["payload"].get("content") or ""),
        f"HTTP {s}, status={skill_final.get('status')}, skill_calls={len(skill_results)}",
    )

    # 11b. Memory audit endpoint + BM25 retrieval config accepted
    s, audit = call("GET", "/memories/audit?limit=5")
    check(
        "memory audit endpoint",
        s == 200 and isinstance(audit.get("items"), list),
        f"HTTP {s}, rows={len(audit.get('items', [])) if isinstance(audit, dict) else '?'}",
    )

    # 11c. Provider health endpoint (breaker snapshot + optional probe)
    s, health_info = call("GET", "/providers/health")
    items = health_info.get("items", []) if isinstance(health_info, dict) else []
    check(
        "provider health endpoint exposes breaker state",
        s == 200 and any(i.get("provider") == "mock" and i.get("state") == "closed" for i in items),
        f"HTTP {s}, providers={len(items)}",
    )

    # 11d. Incremental checkpoints: a multi-step run stores messages_delta
    s, cp_run = call("POST", "/runs", {"task_id": "py-fix-001", "provider": "mock"})
    cp_final = wait_run(cp_run.get("id"), timeout=45) if isinstance(cp_run, dict) and cp_run.get("id") else {}
    s_cps, cps = call("GET", f"/runs/{cp_run.get('id')}/checkpoints") if cp_run.get("id") else (0, {})
    cp_items = cps.get("items", []) if isinstance(cps, dict) else []
    incremental = [c for c in cp_items if c.get("incremental")]
    # checkpoint detail must decode to a full message list
    last_step = cp_items[-1]["step_index"] if cp_items else 0
    s_detail, detail = call("GET", f"/runs/{cp_run.get('id')}/checkpoints/{last_step}") if cp_run.get("id") else (0, {})
    detail_msgs = len(((detail.get("state") or {}).get("messages") or [])) if isinstance(detail, dict) else 0
    check(
        "incremental checkpoints stored and decoded transparently",
        s == 201 and cp_final.get("status") == "succeeded" and bool(incremental)
        and s_detail == 200 and detail_msgs >= 3,
        f"checkpoints={len(cp_items)}, incremental={len(incremental)}, decoded_messages={detail_msgs}",
    )

    # 12. Run list: search / filters / pagination / project scope
    # 12a. q matches the task_id, task_title and run id of a just-created run
    s, by_task = call("GET", "/runs?q=py-fix-001&limit=5")
    by_task_items = by_task.get("items", []) if isinstance(by_task, dict) else []
    run_id_prefix = (cp_run.get("id") or "")[:8]
    s_id, by_id = call("GET", f"/runs?q={run_id_prefix}&limit=5")
    by_id_items = by_id.get("items", []) if isinstance(by_id, dict) else []
    check(
        "run list q search matches task_id and run id",
        s == 200 and s_id == 200
        and by_task.get("total", 0) >= 1
        and all("py-fix-001" in (i.get("task_id") or "") for i in by_task_items)
        and any(i.get("id") == cp_run.get("id") for i in by_id_items),
        f"q=py-fix-001 total={by_task.get('total')}, q={run_id_prefix} hits={len(by_id_items)}",
    )

    # 12b. combined status + provider + q filter returns only matching rows
    s, filtered = call("GET", "/runs?status=failed&provider=mock&q=py-fix&limit=5")
    filtered_items = filtered.get("items", []) if isinstance(filtered, dict) else []
    check(
        "run list combined status/provider/q filter",
        s == 200
        and all(i.get("status") == "failed" and i.get("provider") == "mock" for i in filtered_items),
        f"HTTP {s}, total={filtered.get('total') if isinstance(filtered, dict) else '?'}, rows={len(filtered_items)}",
    )

    # 12c. pagination: two adjacent pages are disjoint
    s1, page1 = call("GET", "/runs?limit=2&offset=0")
    s2, page2 = call("GET", "/runs?limit=2&offset=2")
    ids1 = [i.get("id") for i in page1.get("items", [])] if isinstance(page1, dict) else []
    ids2 = [i.get("id") for i in page2.get("items", [])] if isinstance(page2, dict) else []
    check(
        "run list pagination returns disjoint pages",
        s1 == 200 and s2 == 200 and len(ids1) == 2 and len(ids2) == 2 and not (set(ids1) & set(ids2)),
        f"page1={len(ids1)}, page2={len(ids2)}, overlap={len(set(ids1) & set(ids2))}",
    )

    # 12d. project scope: runs + stats/overview honour project_id / header.
    # quota_project already owns one mock run from 10f.
    s, proj_runs = call("GET", f"/runs?project_id={quota_project}&limit=20")
    proj_items = proj_runs.get("items", []) if isinstance(proj_runs, dict) else []
    s_hdr, proj_hdr = call("GET", "/runs?limit=20", headers={"X-AgentRun-Project": quota_project})
    hdr_items = proj_hdr.get("items", []) if isinstance(proj_hdr, dict) else []
    s_ov, proj_overview = call(
        "GET", "/stats/overview", headers={"X-AgentRun-Project": quota_project}
    )
    check(
        "run list and overview filter by project",
        s == 200 and s_hdr == 200 and s_ov == 200
        and len(proj_items) >= 1
        and all(i.get("project_id") == quota_project for i in proj_items)
        and all(i.get("project_id") == quota_project for i in hdr_items)
        and isinstance(proj_overview, dict)
        and proj_overview.get("total_runs") == len(proj_items),
        f"project={quota_project}, runs={len(proj_items)}, header_runs={len(hdr_items)}, "
        f"overview_total={proj_overview.get('total_runs') if isinstance(proj_overview, dict) else '?'}",
    )

    failed = [name for name, ok, _ in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    if failed:
        print("FAILED:", ", ".join(failed))
        sys.exit(1)


if __name__ == "__main__":
    main()
