from __future__ import annotations

import asyncio
import json

import httpx

from agentrun.providers.anthropic import AnthropicProvider
from agentrun.providers.base import ChatRequest, Message, ProviderProfile, ToolCall, Usage
from agentrun.providers.chain import ProviderChain
from agentrun.providers.errors import RateLimitError, ServerError
from agentrun.providers.health import ProviderHealth, probe_provider
from agentrun.providers.openai_compat import OpenAICompatibleProvider
from agentrun.runtime_config import normalize_run_config


def _anthropic_profile(**overrides) -> ProviderProfile:
    data = {
        "name": "claude",
        "type": "anthropic",
        "model": "claude-sonnet-4-5",
        "base_url": "https://api.anthropic.com/v1",
        "api_key": "sk-ant-test",
        "chat_path": "/messages",
        "context_window": 200000,
        "max_output_tokens": 4096,
    }
    data.update(overrides)
    return ProviderProfile.model_validate(data)


def _openai_profile(**overrides) -> ProviderProfile:
    data = {
        "name": "p",
        "type": "openai_compatible",
        "model": "m",
        "base_url": "https://example.test/v1",
        "api_key": "sk-test",
        "chat_path": "/chat/completions",
    }
    data.update(overrides)
    return ProviderProfile.model_validate(data)


def test_anthropic_messages_request_translation_and_response():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "id": "msg_1",
                "model": "claude-sonnet-4-5",
                "content": [
                    {"type": "thinking", "thinking": "need to read the file"},
                    {"type": "text", "text": "Let me inspect service.py."},
                    {
                        "type": "tool_use",
                        "id": "toolu_1",
                        "name": "read_file",
                        "input": {"path": "app/service.py"},
                    },
                ],
                "stop_reason": "tool_use",
                "usage": {"input_tokens": 120, "output_tokens": 30},
            },
        )

    provider = AnthropicProvider(_anthropic_profile())
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    messages = [
        Message(role="system", content="You are a coding agent."),
        Message(role="user", content="Fix the bug."),
        Message(
            role="assistant",
            content="",
            tool_calls=[ToolCall(id="toolu_0", name="read_file", arguments={"path": "a.py"})],
        ),
        Message(role="tool", tool_call_id="toolu_0", name="read_file", content="1 | x = 1"),
    ]
    request = ChatRequest(
        messages=messages,
        tools=[
            {
                "type": "function",
                "function": {
                    "name": "read_file",
                    "description": "Read a file",
                    "parameters": {"type": "object", "properties": {"path": {"type": "string"}}},
                },
            }
        ],
        max_tokens=1024,
    )
    response = asyncio.run(provider.chat(request))

    assert captured["url"] == "https://api.anthropic.com/v1/messages"
    assert captured["headers"]["x-api-key"] == "sk-ant-test"
    assert captured["headers"]["anthropic-version"] == "2023-06-01"
    body = captured["body"]
    # system messages are lifted out of messages
    assert body["system"] == "You are a coding agent."
    assert all(m["role"] != "system" for m in body["messages"])
    # assistant tool call -> tool_use block, tool result -> user tool_result block
    assistant = [m for m in body["messages"] if m["role"] == "assistant"][0]
    assert assistant["content"][0]["type"] == "tool_use"
    assert assistant["content"][0]["input"] == {"path": "a.py"}
    tool_msg = body["messages"][-1]
    assert tool_msg["role"] == "user" and tool_msg["content"][0]["type"] == "tool_result"
    assert tool_msg["content"][0]["tool_use_id"] == "toolu_0"
    # function tool schema -> Anthropic input_schema
    assert body["tools"][0]["name"] == "read_file"
    assert body["tools"][0]["input_schema"]["properties"]["path"]["type"] == "string"
    assert body["tool_choice"] == {"type": "auto"}

    assert response.content == "Let me inspect service.py."
    assert response.reasoning_content == "need to read the file"
    assert response.finish_reason == "tool_calls"
    assert len(response.tool_calls) == 1
    assert response.tool_calls[0].name == "read_file"
    assert response.tool_calls[0].arguments == {"path": "app/service.py"}
    assert response.usage.prompt_tokens == 120 and response.usage.completion_tokens == 30


def test_anthropic_parallel_tool_results_merge_into_one_user_message():
    provider = AnthropicProvider(_anthropic_profile())
    messages = [
        Message(role="user", content="go"),
        Message(
            role="assistant",
            content="",
            tool_calls=[
                ToolCall(id="t1", name="read_file", arguments={"path": "a.py"}),
                ToolCall(id="t2", name="read_file", arguments={"path": "b.py"}),
            ],
        ),
        Message(role="tool", tool_call_id="t1", name="read_file", content="a"),
        Message(role="tool", tool_call_id="t2", name="read_file", content="b"),
    ]
    converted = provider._convert_messages(messages)
    assert [m["role"] for m in converted] == ["user", "assistant", "user"]
    results = converted[-1]["content"]
    assert [b["tool_use_id"] for b in results] == ["t1", "t2"]


def test_anthropic_tool_choice_and_reasoning_effort():
    provider = AnthropicProvider(_anthropic_profile(reasoning_effort=""))
    messages = [Message(role="user", content="hi")]
    tools = [{"type": "function", "function": {"name": "search_code", "description": "", "parameters": {}}}]

    req_none = ChatRequest(messages=messages, tools=tools, tool_choice="none")
    assert provider._build_body(req_none)["tool_choice"] == {"type": "none"}
    req_required = ChatRequest(messages=messages, tools=tools, tool_choice="required")
    assert provider._build_body(req_required)["tool_choice"] == {"type": "any"}
    req_named = ChatRequest(messages=messages, tools=tools, tool_choice={"name": "search_code"})
    assert provider._build_body(req_named)["tool_choice"] == {"type": "tool", "name": "search_code"}

    req_reason = ChatRequest(messages=messages, max_tokens=512, reasoning_effort="high")
    body = provider._build_body(req_reason)
    assert body["thinking"] == {"type": "enabled", "budget_tokens": 4096}
    assert body["max_tokens"] > 4096
    assert body["temperature"] == 1.0


def test_anthropic_streaming_assembles_text_and_tool_use():
    sse_lines = [
        'event: message_start',
        'data: {"type":"message_start","message":{"model":"claude-sonnet-4-5","usage":{"input_tokens":10,"output_tokens":1}}}',
        '',
        'event: content_block_start',
        'data: {"type":"content_block_start","index":0,"content_block":{"type":"text","text":""}}',
        '',
        'event: content_block_delta',
        'data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"Hel"}}',
        '',
        'event: content_block_delta',
        'data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"lo"}}',
        '',
        'event: content_block_start',
        'data: {"type":"content_block_start","index":1,"content_block":{"type":"tool_use","id":"toolu_9","name":"read_file","input":{}}}',
        '',
        'event: content_block_delta',
        'data: {"type":"content_block_delta","index":1,"delta":{"type":"input_json_delta","partial_json":"{\\"path\\": \\"a.py\\"}"}}',
        '',
        'event: message_delta',
        'data: {"type":"message_delta","delta":{"stop_reason":"tool_use"},"usage":{"output_tokens":12}}',
        '',
        'event: message_stop',
        'data: {"type":"message_stop"}',
    ]
    raw = ("\n".join(sse_lines) + "\n").encode("utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=raw)

    provider = AnthropicProvider(_anthropic_profile())
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    deltas: list[tuple[str, str]] = []

    async def on_delta(kind: str, text: str) -> None:
        deltas.append((kind, text))

    request = ChatRequest(
        messages=[Message(role="user", content="hi")],
        stream=True,
        on_delta=on_delta,
    )
    response = asyncio.run(provider.chat(request))
    assert response.content == "Hello"
    assert deltas == [("content", "Hel"), ("content", "lo")]
    assert len(response.tool_calls) == 1
    assert response.tool_calls[0].id == "toolu_9"
    assert response.tool_calls[0].arguments == {"path": "a.py"}
    assert response.finish_reason == "tool_calls"


def test_openai_body_carries_tool_choice_reasoning_effort_and_response_format():
    provider = OpenAICompatibleProvider(_openai_profile())
    tools = [{"type": "function", "function": {"name": "read_file", "parameters": {}}}]
    req = ChatRequest(
        messages=[Message(role="user", content="hi")],
        tools=tools,
        tool_choice="required",
        reasoning_effort="medium",
        response_format={"type": "json_object"},
    )
    body = provider._build_body(req)
    assert body["tool_choice"] == "required"
    assert body["reasoning_effort"] == "medium"
    assert body["response_format"] == {"type": "json_object"}

    req_named = ChatRequest(messages=[Message(role="user", content="hi")], tools=tools, tool_choice="read_file")
    assert provider._build_body(req_named)["tool_choice"] == {"type": "function", "function": {"name": "read_file"}}


def test_provider_breaker_skips_open_provider_and_recovers_after_cooldown():
    class FlakyProvider:
        def __init__(self, profile):
            self.profile = profile
            self.calls = 0

        async def chat(self, request):
            self.calls += 1
            raise ServerError("boom", status_code=503)

        async def aclose(self):
            return None

    class GoodProvider:
        def __init__(self, profile):
            self.profile = profile
            self.calls = 0

        async def chat(self, request):
            self.calls += 1
            from agentrun.providers.base import ChatResponse

            return ChatResponse(content="ok", usage=Usage(1, 1, 2), model="good")

        async def aclose(self):
            return None

    health = ProviderHealth()
    primary_profile = _openai_profile(name="flaky", breaker_failures=2, breaker_cooldown_seconds=60.0)
    fallback_profile = _openai_profile(name="good", breaker_failures=0)
    primary = FlakyProvider(primary_profile)
    fallback = GoodProvider(fallback_profile)
    chain = ProviderChain([primary, fallback], ["flaky", "good"], health=health)
    request = ChatRequest(messages=[Message(role="user", content="hi")])

    # two failures trip the breaker; both times the fallback answers
    for _ in range(2):
        resp = asyncio.run(chain.chat(request))
        assert resp.content == "ok" and chain.last_provider_name == "good"
    assert primary.calls == 2 and fallback.calls == 2
    assert health.is_open("flaky", 60.0) is True

    # third call skips the open primary entirely
    asyncio.run(chain.chat(request))
    assert primary.calls == 2 and fallback.calls == 3

    snap = health.snapshot("flaky", cooldown_seconds=60.0, threshold=2)
    assert snap["state"] == "open" and snap["consecutive_failures"] == 2


def test_breaker_records_rate_limit_as_retryable_and_resets_on_success():
    health = ProviderHealth()
    assert health.is_open("p", 30.0) is False
    assert health.record_failure("p", "RateLimitError: slow down", threshold=3) is False
    assert health.record_failure("p", "ServerError: 503", threshold=3) is False
    assert health.record_failure("p", "NetworkError: reset", threshold=3) is True
    assert health.is_open("p", 30.0) is True
    health.record_success("p")
    assert health.is_open("p", 30.0) is False
    assert health.snapshot("p")["consecutive_failures"] == 0


def test_probe_provider_reports_ok_and_failure_without_raising(monkeypatch):
    profile = _openai_profile(name="probe")

    def ok_handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://example.test/v1/models"
        return httpx.Response(200, json={"data": []})

    real_client = httpx.AsyncClient

    def factory_ok(*args, **kwargs):
        return real_client(transport=httpx.MockTransport(ok_handler), **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", factory_ok)
    result = asyncio.run(probe_provider(profile))
    assert result["ok"] is True and result["status"] == 200

    def bad_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="bad key")

    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: real_client(transport=httpx.MockTransport(bad_handler), **k))
    failed = asyncio.run(probe_provider(profile))
    assert failed["ok"] is False and failed["status"] == 401

    no_key = asyncio.run(probe_provider(_openai_profile(name="nokey", api_key="", requires_api_key=True)))
    assert no_key["ok"] is False and "API key" in no_key["detail"]


def test_run_config_normalizes_tool_choice_and_reasoning_effort():
    cfg = normalize_run_config({})
    assert cfg["limits"]["tool_choice"] == "auto"
    assert cfg["limits"]["reasoning_effort"] == ""
    tuned = normalize_run_config({"limits": {"tool_choice": "required", "reasoning_effort": "HIGH"}})
    assert tuned["limits"]["tool_choice"] == "required"
    assert tuned["limits"]["reasoning_effort"] == "high"
    assert normalize_run_config({"limits": {"reasoning_effort": "extreme"}})["limits"]["reasoning_effort"] == ""
    assert normalize_run_config({"limits": {"tool_choice": "read_file"}})["limits"]["tool_choice"] == "read_file"


def test_registry_builds_anthropic_provider(tmp_path):
    from agentrun.providers.registry import ProviderRegistry

    cfg = tmp_path / "providers.yaml"
    cfg.write_text(
        "default_provider: claude\n"
        "profiles:\n"
        "  claude:\n"
        "    type: anthropic\n"
        "    model: claude-sonnet-4-5\n"
        "    base_url: https://api.anthropic.com/v1\n"
        "    api_key: sk-ant-x\n"
        "    chat_path: /messages\n",
        encoding="utf-8",
    )
    from agentrun.config import Settings

    registry = ProviderRegistry(Settings(_env_file=None), config_path=cfg)
    provider = registry.build("claude")
    assert isinstance(provider, AnthropicProvider)
    assert provider._endpoint() == "https://api.anthropic.com/v1/messages"
