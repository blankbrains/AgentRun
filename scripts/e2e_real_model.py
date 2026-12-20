"""End-to-end smoke test driven by a REAL OpenAI-compatible model.

Complements ``scripts/e2e_smoke.py`` (deterministic mock provider): this script
exercises the live provider path — streaming SSE tool calls, multi-step tool
loops, verification, replay, approval gating and failure handling — against a
running AgentRun deployment configured with a real model profile.

Usage (inside the API container or any host that reaches the API):
    python scripts/e2e_real_model.py --base-url http://127.0.0.1:8000/api/v1 \
        --provider custom --roles admin,approver,requester

Notes:
  * The strict-profile check auto-approves each pending gate as a *different*
    actor (``--approver``), which is required when
    ``AGENTRUN_APPROVAL_REQUIRE_SEPARATE_ACTOR=true``.
  * Real models are slower and non-deterministic: timeouts are generous and
    checks assert outcomes (verification passed, diff captured, tools used)
    rather than exact text.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8000/api/v1"
TERMINAL = ("succeeded", "failed", "cancelled")
RESULTS: list[tuple[str, bool, str]] = []
HEADERS: dict[str, str] = {}
APPROVER_HEADERS: dict[str, str] = {}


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


def wait_run(run_id: str, timeout: float = 420.0, approve: bool = False, reject: bool = False):
    """Wait for a run to settle; optionally auto-approve (or auto-reject) gates."""
    deadline = time.time() + timeout
    last = None
    approvals = 0
    while time.time() < deadline:
        status, data = call("GET", f"/runs/{run_id}")
        if status == 200:
            last = data
            state = data.get("status")
            if state in TERMINAL:
                return data, approvals
            if state == "waiting_approval" and (approve or reject):
                time.sleep(0.4)
                decision = "approved" if approve else "rejected"
                s2, resp = call(
                    "POST",
                    f"/runs/{run_id}/approve",
                    {"decision": decision, "comment": f"auto-{decision} by e2e_real_model"},
                    headers=APPROVER_HEADERS,
                )
                if s2 == 200:
                    if approve:
                        approvals += 1
                else:
                    raise AssertionError(f"auto-{decision} failed: HTTP {s2}: {resp}")
        time.sleep(1.5)
    raise AssertionError(f"run {run_id} did not finish in {timeout}s: {last and last.get('status')}")


def check(name: str, condition: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(condition), detail))
    print(f"[{'PASS' if condition else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""), flush=True)


def main() -> None:
    global BASE, HEADERS, APPROVER_HEADERS
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default=BASE)
    parser.add_argument("--provider", default="custom", help="provider profile name backed by a real model")
    parser.add_argument("--roles", default="admin,approver,requester")
    parser.add_argument("--actor", default="e2e-real")
    parser.add_argument("--approver", default="e2e-approver", help="separate actor for approval decisions")
    parser.add_argument("--timeout", type=float, default=420.0)
    parser.add_argument("--strict-max-steps", type=int, default=24, help="max_steps for the approval-gated run")
    args = parser.parse_args()
    BASE = args.base_url.rstrip("/")
    HEADERS = {"X-AgentRun-Roles": args.roles, "X-AgentRun-Actor": args.actor}
    APPROVER_HEADERS = {"X-AgentRun-Roles": "approver,admin", "X-AgentRun-Actor": args.approver}

    # 0. health + provider health
    s, health = call("GET", "/health")
    check("health ok", s == 200 and health.get("status") == "ok", json.dumps({k: health.get(k) for k in ("db", "redis", "kafka")}))
    s, ph = call("GET", "/providers/health")
    entry = next((i for i in (ph.get("items") or []) if i.get("provider") == args.provider), None)
    check("provider breaker state readable", s == 200 and entry is not None and entry.get("state") in ("closed", "open"),
          f"provider={args.provider}, state={entry and entry.get('state')}")

    # 1. real model fixes a benchmark bug end-to-end
    s, run = call("POST", "/runs", {"task_id": "py-fix-001", "provider": args.provider})
    if s != 201:
        check("real model benchmark run", False, f"HTTP {s}: {run}")
        return summary()
    rid = run["id"]
    final, _ = wait_run(rid, timeout=args.timeout)
    res = final.get("result") or {}
    diff = res.get("diff") or ""
    check(
        "real model fixes py-fix-001 (verification passed)",
        final["status"] == "succeeded" and final.get("verification_passed") is True,
        f"status={final['status']} reason={final.get('failure_reason')} steps={final['current_step']} tokens={final['total_tokens']} dur={final.get('duration_ms')}ms",
    )
    check("real model changed the code (diff captured)", "if value <= limit:" in diff, f"diff_len={len(diff)}")

    time.sleep(1.0)
    _, trace = call("GET", f"/runs/{rid}/trace")
    events = trace.get("events", [])
    types = {e["type"] for e in events}
    tools = [e["payload"].get("tool_name") for e in events if e["type"] == "tool.call"]
    check(
        "real model used tools + verification in trace",
        "llm.response" in types and "tool.call" in types and "verification.result" in types,
        f"events={len(events)} tools={tools[:10]}",
    )
    seqs = [e.get("seq") or 0 for e in events if e.get("seq")]
    check("trace seq is unique and increasing per run", len(seqs) == len(set(seqs)) and seqs == sorted(seqs),
          f"seq_range={min(seqs) if seqs else 0}..{max(seqs) if seqs else 0}")

    s, cps = call("GET", f"/runs/{rid}/checkpoints")
    items = cps.get("items", [])
    check("checkpoints saved (incremental encoding)", bool(items) and any(c.get("incremental") for c in items),
          f"checkpoints={len(items)}")

    # 2. full replay of the real run
    s, replay = call("POST", f"/runs/{rid}/replay", {"mode": "full"})
    if s == 201:
        rp, _ = wait_run(replay["id"], timeout=180)
        check("full replay of real run", rp.get("status") == "succeeded" and rp.get("verification_passed") is True,
              f"status={rp.get('status')} tokens={rp.get('total_tokens')}")
    else:
        check("full replay of real run", False, f"HTTP {s}: {replay}")

    # 3. strict approval gate with the real model (auto-approve by a different actor)
    # More steps than the default: every write/command pauses for approval and a
    # small real model tends to verify several times before its final answer.
    strict_cfg = {"harness": {"profile": "coding_strict"}, "limits": {"max_steps": int(args.strict_max_steps)}}
    s, strict = call(
        "POST", "/runs",
        {"task_id": "py-fix-002", "provider": args.provider, "config": strict_cfg},
    )
    if s == 201:
        strict_final, approvals = wait_run(strict["id"], timeout=args.timeout, approve=True)
        check(
            "real model + strict approval gate (auto-approve separate actor -> success)",
            strict_final.get("status") == "succeeded" and strict_final.get("verification_passed") is True and approvals >= 1,
            f"status={strict_final.get('status')} steps={strict_final.get('current_step')} approvals={approvals}",
        )
    else:
        check("real model + strict approval gate", False, f"HTTP {s}: {strict}")

    # 4. approval separation of duties: requester cannot approve own run
    if s == 201:
        s, own = call(
            "POST", "/runs",
            {"task_id": "py-fix-002", "provider": args.provider, "config": strict_cfg},
        )
        own_id = own.get("id") if isinstance(own, dict) else None
        if own_id:
            deadline = time.time() + 240
            state = None
            while time.time() < deadline:
                _, cur = call("GET", f"/runs/{own_id}")
                state = cur.get("status")
                if state in ("waiting_approval",) or state in TERMINAL:
                    break
                time.sleep(1.5)
            if state == "waiting_approval":
                s_self, self_resp = call("POST", f"/runs/{own_id}/approve", {"decision": "approved"})
                check(
                    "separation of duties: requester cannot approve own run (403)",
                    s_self == 403 and "different actor" in str(self_resp),
                    f"HTTP {s_self}: {str(self_resp)[:120]}",
                )
                # clean up: reject every gate as the approver so the run terminates
                wait_run(own_id, timeout=240, approve=False, reject=True)
            else:
                check("separation of duties: requester cannot approve own run (403)", False,
                      f"run reached {state} without waiting for approval")

    summary()


def summary() -> None:
    failed = [name for name, ok, _ in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} real-model checks passed", flush=True)
    if failed:
        print("FAILED:", ", ".join(failed), flush=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
