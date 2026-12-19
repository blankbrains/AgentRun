"""Tiny fake OpenAI-compatible server for integration testing without API keys.

It speaks POST /v1/chat/completions and scripts a deterministic DeepSeek-style
reasoning + tool-call flow for benchmark task py-fix-001
(`sum_within_limit` boundary off-by-one).

Run locally:
    python scripts/fake_openai_server.py 18001
Point a provider profile (e.g. deepseek) at http://<host>:18001/v1 with any
API key, then submit benchmark task `py-fix-001`.
"""

from __future__ import annotations

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BUGGY = '''def sum_within_limit(values, limit):
    """Return the sum of all values that are at most limit."""
    total = 0
    for value in values:
        if value < limit:
            total += value
    return total
'''
FIXED = BUGGY.replace("if value < limit:", "if value <= limit:")


MODE = os.environ.get("FAKE_LLM_MODE", "plan")


def _scripted_response(step: int, has_reasoning_passthrough: bool) -> dict:
    base = {
        "id": f"chatcmpl-fake-{step}",
        "object": "chat.completion",
        "model": "deepseek-chat",
        "usage": {
            "prompt_tokens": 180 + step * 140,
            "completion_tokens": 40 + step * 8,
            "total_tokens": 220 + step * 148,
        },
    }

    def tool_response(step_no: int, reasoning: str, calls: list[dict]) -> dict:
        base["choices"] = [
            {
                "index": 0,
                "finish_reason": "tool_calls",
                "message": {
                    "role": "assistant",
                    "content": "",
                    "reasoning_content": f"{reasoning} [reasoning-check]",
                    "tool_calls": calls,
                },
            }
        ]
        return base

    def call(call_id: str, name: str, args: dict) -> dict:
        return {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}

    if MODE == "loop":
        # Every turn repeats the exact same read_file call to exercise the loop guard.
        return tool_response(
            step,
            "I will read app/service.py again.",
            [call("call_fake_loop", "read_file", {"path": "app/service.py"})],
        )

    plan_steps = [
        {"title": "Locate sum_within_limit and read the code", "status": "in_progress"},
        {"title": "Fix the boundary condition", "status": "pending"},
        {"title": "Run checks and summarize", "status": "pending"},
    ]
    if MODE == "plan":
        # 0: create plan, 1: search, 2: read, 3: edit, 4: finish plan, 5: final
        if step == 0:
            return tool_response(
                step,
                "This is a multi-step fix; let me write a plan first.",
                [call("call_fake_plan_1", "update_plan", {"steps": plan_steps})],
            )
        if step == 1:
            return tool_response(
                step,
                "Now I need to locate sum_within_limit first.",
                [call("call_fake_search_1", "search_code", {"pattern": "def sum_within_limit", "path": "app"})],
            )
        if step == 2:
            return tool_response(
                step,
                "Now I will read app/service.py. [reasoning-check]",
                [call("call_fake_read_2", "read_file", {"path": "app/service.py"})],
            )
        if step == 3:
            return tool_response(
                step,
                "The condition `value < limit` drops the boundary value; change it to `<=`.",
                [
                    call(
                        "call_fake_edit_3",
                        "edit_file",
                        {"path": "app/service.py", "mode": "replace", "old_str": BUGGY, "new_str": FIXED},
                    )
                ],
            )
        if step == 4:
            done_steps = [{"title": s["title"], "status": "done"} for s in plan_steps]
            return tool_response(
                step,
                "The edit is applied; let me mark the plan complete.",
                [call("call_fake_plan_5", "update_plan", {"steps": done_steps})],
            )
        base["choices"] = [
            {
                "index": 0,
                "finish_reason": "stop",
                "message": {
                    "role": "assistant",
                    "content": "Fixed the boundary check in `sum_within_limit` so values equal to `limit` are included.",
                },
            }
        ]
        return base

    # default mode (no plan tool): 0: search, 1: read, 2: edit, 3: final
    if step == 0:
        return tool_response(
            step,
            "I need to locate sum_within_limit first.",
            [call("call_fake_search_1", "search_code", {"pattern": "def sum_within_limit", "path": "app"})],
        )
    if step == 1:
        return tool_response(
            step,
            "Now I will read app/service.py. [reasoning-check]",
            [call("call_fake_read_2", "read_file", {"path": "app/service.py"})],
        )
    if step == 2:
        return tool_response(
            step,
            "The condition `value < limit` drops the boundary value; change it to `<=`. [reasoning-check]",
            [
                call(
                    "call_fake_edit_3",
                    "edit_file",
                    {"path": "app/service.py", "mode": "replace", "old_str": BUGGY, "new_str": FIXED},
                )
            ],
        )
    base["choices"] = [
        {
            "index": 0,
            "finish_reason": "stop",
            "message": {
                "role": "assistant",
                "content": "Fixed the boundary check in `sum_within_limit` so values equal to `limit` are included.",
            },
        }
    ]
    return base


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        return

    def _send(self, status: int, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        if self.path in ("/health", "/v1/health"):
            self._send(200, {"status": "ok"})
        else:
            self._send(404, {"error": {"message": "not found"}})

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        if not self.path.rstrip("/").endswith("/chat/completions"):
            self._send(404, {"error": {"message": f"unknown path {self.path}"}})
            return
        messages = body.get("messages") or []
        tool_steps = sum(1 for m in messages if m.get("role") == "assistant" and m.get("tool_calls"))
        reasoning_passthrough = any(
            m.get("role") == "assistant" and "[reasoning-check]" in str(m.get("reasoning_content") or "")
            for m in messages
        )
        has_tools = bool(body.get("tools"))
        auth = self.headers.get("Authorization", "")
        print(
            f"[fake-llm:{MODE}] step={tool_steps} messages={len(messages)} tools={has_tools} "
            f"auth={'yes' if auth.startswith('Bearer ') else 'no'} reasoning_passthrough={reasoning_passthrough}",
            flush=True,
        )
        if not auth.startswith("Bearer "):
            self._send(401, {"error": {"message": "missing bearer token"}})
            return
        if not has_tools:
            self._send(400, {"error": {"message": "tools are required for this scripted agent"}})
            return
        self._send(200, _scripted_response(tool_steps, reasoning_passthrough))


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 18001
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"[fake-llm] listening on 0.0.0.0:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
