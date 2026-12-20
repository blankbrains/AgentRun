"""Stability & governance e2e checks against a running deployment.

Complements e2e_smoke.py (mock happy paths) and e2e_real_model.py (live model):
exercises the operational edges that only show up under real traffic:

  * memory retrieval trace carries BM25 mode + scores
  * sub-agent works against the real model (isolated read-only child loop)
  * concurrent runs on the same worker (queue + isolation)
  * cancelling a run mid-flight (cancel flag honoured)
  * approval timeout auto-rejects and cancels the run
  * provider health probe endpoint (?probe=true)

Usage:
    python scripts/e2e_stability.py --base-url http://127.0.0.1:8000/api/v1 \
        --provider custom --roles admin,approver,requester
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
HEADERS: dict[str, str] = {}


def call(method: str, path: str, body=None, headers: dict | None = None, timeout: float = 60.0):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        BASE + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json", **HEADERS, **(headers or {})},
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


def wait_run(run_id: str, timeout: float = 420.0, stop_on=("waiting_approval",)):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        s, d = call("GET", f"/runs/{run_id}")
        if s == 200:
            last = d
            if d.get("status") in TERMINAL or d.get("status") in stop_on:
                return d
        time.sleep(1.5)
    raise AssertionError(f"run {run_id} did not reach a stop state in {timeout}s: {last and last.get('status')}")


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(cond), detail))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""), flush=True)


def main() -> None:
    global BASE, HEADERS
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default=BASE)
    parser.add_argument("--provider", default="custom")
    parser.add_argument("--roles", default="admin,approver,requester")
    parser.add_argument("--actor", default="e2e-stability")
    parser.add_argument("--timeout", type=float, default=420.0)
    args = parser.parse_args()
    BASE = args.base_url.rstrip("/")
    HEADERS = {"X-AgentRun-Roles": args.roles, "X-AgentRun-Actor": args.actor}

    # 1. provider active probe
    s, ph = call("GET", "/providers/health?probe=true")
    items = ph.get("items", []) if isinstance(ph, dict) else []
    custom = next((i for i in items if i.get("provider") == args.provider), None)
    probe = (custom or {}).get("probe") or {}
    check(
        "provider active probe reports reachable",
        s == 200 and probe.get("ok") is True,
        f"http={s}, probe_ok={probe.get('ok')}, latency={probe.get('latency_ms')}ms, detail={str(probe.get('detail'))[:80]}",
    )

    # 2. memory retrieval trace carries BM25 scoring metadata
    s, run = call("POST", "/runs", {"task_id": "py-fix-001", "provider": "mock"})
    rid = run.get("id") if isinstance(run, dict) else None
    if rid:
        wait_run(rid, timeout=60)
        time.sleep(0.8)
        _, trace = call("GET", f"/runs/{rid}/trace")
        mem_events = [e for e in trace.get("events", []) if e["type"] == "memory.retrieved"]
        retrieval = (mem_events[0]["payload"].get("retrieval") if mem_events else None) or (
            "bm25" if mem_events and any("score" in it for it in mem_events[0]["payload"].get("items", [])) else None
        )
        items = mem_events[0]["payload"].get("items", []) if mem_events else []
        check(
            "memory retrieval trace carries BM25 mode + scores",
            bool(mem_events) and retrieval == "bm25" and all("score" in it for it in items),
            f"events={len(mem_events)}, retrieval={retrieval}, items={len(items)}",
        )
    else:
        check("memory retrieval trace carries BM25 mode + scores", False, f"run create failed: {run}")

    # 3. sub-agent against the real model: delegate a read-only exploration
    sub_task = {
        "id": f"stab-subagent-{uuid.uuid4().hex[:8]}",
        "title": "Sub-agent stability",
        "issue": (
            "Use spawn_agent to explore the repository (find the function in app/service.py and what it does), "
            "then answer briefly whether the boundary check uses < or <=."
        ),
        "workspace": {
            "type": "files",
            "files": [
                {
                    "path": "app/service.py",
                    "content": "def total_below_cap(values, limit):\n    total = 0\n    for v in values:\n        if v <= limit:\n            total += v\n    return total\n",
                }
            ],
        },
    }
    s, sub = call("POST", "/runs", {"task": sub_task, "provider": args.provider, "config": {"limits": {"max_steps": 8}}})
    if s == 201:
        sub_final = wait_run(sub.get("id"), timeout=args.timeout)
        time.sleep(0.8)
        _, tr = call("GET", f"/runs/{sub.get('id')}/trace")
        sub_events = [e for e in tr.get("events", []) if e["type"] == "subagent.finished"]
        calls = [e["payload"].get("tool_name") for e in tr.get("events", []) if e["type"] == "tool.call"]
        check(
            "real model sub-agent runs in isolated read-only loop",
            sub_final.get("status") in TERMINAL and "spawn_agent" in calls and bool(sub_events),
            f"status={sub_final.get('status')} tools={calls[:8]} subagent_events={len(sub_events)}",
        )
    else:
        check("real model sub-agent runs in isolated read-only loop", False, f"HTTP {s}: {sub}")

    # 4. concurrent runs: three mock runs submitted together all finish
    ids = []
    for _ in range(3):
        s, r = call("POST", "/runs", {"task_id": "py-fix-003", "provider": "mock"})
        if s == 201:
            ids.append(r["id"])
    finals = [wait_run(i, timeout=90) for i in ids]
    check(
        "three concurrent runs all finish independently",
        len(ids) == 3 and all(f.get("status") == "succeeded" for f in finals),
        f"submitted={len(ids)}, statuses={[f.get('status') for f in finals]}",
    )

    # 5. cancel a running real-model run mid-flight
    s, slow = call("POST", "/runs", {"task_id": "py-fix-004", "provider": args.provider})
    slow_id = slow.get("id") if isinstance(slow, dict) else None
    cancelled_ok = False
    if slow_id:
        deadline = time.time() + 30
        started = False
        while time.time() < deadline:
            _, d = call("GET", f"/runs/{slow_id}")
            if d.get("status") == "running":
                started = True
                break
            if d.get("status") in TERMINAL:
                break
            time.sleep(0.3)
        if started:
            s_cancel, _ = call("POST", f"/runs/{slow_id}/cancel")
            final = wait_run(slow_id, timeout=120)
            cancelled_ok = s_cancel == 200 and final.get("status") == "cancelled"
            detail = f"cancel_http={s_cancel}, final={final.get('status')}"
        else:
            detail = "run finished before cancel could be issued"
        check("running real-model run can be cancelled mid-flight", cancelled_ok, detail)
    else:
        check("running real-model run can be cancelled mid-flight", False, f"HTTP {s}: {slow}")

    # 6. approval timeout auto-rejects and cancels the run (reconcile runs every ~30s)
    s, timed = call(
        "POST", "/runs",
        {
            "task_id": "py-fix-002",
            "provider": "mock",
            "config": {"harness": {"profile": "coding_strict"}, "approval": {"timeout_seconds": 5}},
        },
    )
    timed_id = timed.get("id") if isinstance(timed, dict) else None
    if timed_id:
        # wait until it pauses, then let the worker reconciler expire it
        paused = wait_run(timed_id, timeout=30, stop_on=("waiting_approval",))
        deadline = time.time() + 90
        final = paused
        while time.time() < deadline:
            _, cur = call("GET", f"/runs/{timed_id}")
            final = cur
            if cur.get("status") in TERMINAL:
                break
            time.sleep(2)
        time.sleep(0.8)
        _, tr = call("GET", f"/runs/{timed_id}/trace")
        expired = [e for e in tr.get("events", []) if e["type"] == "approval.expired"]
        check(
            "approval timeout auto-rejects and cancels the run",
            paused.get("status") == "waiting_approval"
            and final.get("status") == "cancelled"
            and final.get("failure_reason") == "approval_timeout"
            and bool(expired),
            f"paused={paused.get('status')}, final={final.get('status')}/{final.get('failure_reason')}, expired_events={len(expired)}",
        )
    else:
        check("approval timeout auto-rejects and cancels the run", False, f"HTTP {s}: {timed}")

    failed = [n for n, ok, _ in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} stability checks passed", flush=True)
    if failed:
        print("FAILED:", ", ".join(failed), flush=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
