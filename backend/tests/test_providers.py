from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from agentrun.providers.base import ChatRequest, Message, ProviderProfile, ToolCall
from agentrun.providers.errors import (
    AuthError,
    ContextOverflowError,
    InvalidRequestError,
    ProviderConfigError,
    ProviderTimeoutError,
    RateLimitError,
    ServerError,
)
from agentrun.providers.mock import MockProvider
from agentrun.providers.openai_compat import OpenAICompatibleProvider
from agentrun.providers.registry import ProviderRegistry


def _profile(**overrides) -> ProviderProfile:
    data = {
        "name": "deepseek",
        "type": "openai_compatible",
        "model": "deepseek-chat",
        "base_url": "https://api.deepseek.com/v1",
        "api_key": "sk-test-secret",
        "chat_path": "/chat/completions",
        "context_window": 65536,
        "max_output_tokens": 1024,
        "pass_reasoning_content": True,
        "rate_limit": {"rpm": 60, "tpm": 200000, "window_seconds": 60},
    }
    data.update(overrides)
    return ProviderProfile.model_validate(data)


def test_openai_compatible_request_and_response(monkeypatch):
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "model": "deepseek-chat",
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "Let me inspect the file.",
                            "reasoning_content": "I should read service.py first.",
                            "tool_calls": [
                                {
                                    "id": "call_abc",
                                    "type": "function",
                                    "function": {
                                        "name": "read_file",
                                        "arguments": json.dumps({"path": "app/service.py"}),
                                    },
                                }
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {"prompt_tokens": 111, "completion_tokens": 22, "total_tokens": 133},
            },
        )

    provider = OpenAICompatibleProvider(_profile())
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    messages = [
        Message(role="system", content="You are a coding agent."),
        Message(role="user", content="Fix the bug."),
        Message(
            role="assistant",
            content="",
            reasoning_content="previous thought",
            tool_calls=[ToolCall(id="call_prev", name="search_code", arguments={"pattern": "def"})],
        ),
        Message(role="tool", tool_call_id="call_prev", name="search_code", content="app/service.py:1: def foo"),
    ]
    tools = [{"type": "function", "function": {"name": "read_file", "parameters": {"type": "object"}}}]
    response = asyncio.run(
        provider.chat(ChatRequest(messages=messages, tools=tools, model="deepseek-chat", max_tokens=512))
    )
    assert captured["url"] == "https://api.deepseek.com/v1/chat/completions"
    assert captured["headers"]["authorization"] == "Bearer sk-test-secret"
    body = captured["body"]
    assert body["model"] == "deepseek-chat"
    assert body["max_tokens"] == 512
    assert body["tools"][0]["function"]["name"] == "read_file"
    assert body["tool_choice"] == "auto"
    # assistant message keeps reasoning_content + tool_calls
    assistant_wire = body["messages"][2]
    assert assistant_wire["reasoning_content"] == "previous thought"
    assert assistant_wire["tool_calls"][0]["function"]["name"] == "search_code"
    assert body["messages"][3]["tool_call_id"] == "call_prev"

    assert response.content == "Let me inspect the file."
    assert response.reasoning_content == "I should read service.py first."
    assert response.tool_calls[0].id == "call_abc"
    assert response.tool_calls[0].name == "read_file"
    assert response.tool_calls[0].arguments == {"path": "app/service.py"}
    assert response.usage.prompt_tokens == 111
    assert response.usage.completion_tokens == 22
    assert response.usage.total_tokens == 133
    assert response.finish_reason == "tool_calls"


def test_openai_compatible_openai_style_tool_calls():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {"name": "edit_file", "arguments": "{\"path\": \"a.py\", \"new_str\": \"x\"}"},
                                }
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            },
        )

    provider = OpenAICompatibleProvider(_profile(name="glm", base_url="https://open.bigmodel.cn/api/paas/v4", pass_reasoning_content=False))
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    response = asyncio.run(provider.chat(ChatRequest(messages=[Message(role="user", content="hi")])))
    assert response.content == ""
    assert response.tool_calls[0].arguments["path"] == "a.py"


def test_openai_compatible_malformed_tool_arguments_are_captured():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "tool_calls": [
                                {"id": "c1", "function": {"name": "read_file", "arguments": "{not-json"}}
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ]
            },
        )

    provider = OpenAICompatibleProvider(_profile())
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    response = asyncio.run(provider.chat(ChatRequest(messages=[Message(role="user", content="x")])))
    call = response.tool_calls[0]
    assert call.arguments == {}
    assert call.parse_error and "invalid tool arguments" in call.parse_error
    assert response.usage.total_tokens > 0  # falls back to local estimate when usage missing


@pytest.mark.parametrize(
    "status,body,exc_type",
    [
        (429, {"error": {"message": "Rate limit reached"}}, RateLimitError),
        (401, {"error": {"message": "Invalid API key"}}, AuthError),
        (500, {"error": {"message": "server boom"}}, ServerError),
        (400, {"error": {"message": "This model's maximum context length is 65536 tokens"}}, ContextOverflowError),
        (400, {"error": {"message": "bad parameter foo"}}, InvalidRequestError),
        (503, {"error": {"message": "overloaded"}}, ServerError),
    ],
)
def test_error_mapping(status, body, exc_type):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=body, headers={"retry-after": "2"})

    provider = OpenAICompatibleProvider(_profile())
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    with pytest.raises(exc_type) as exc_info:
        asyncio.run(provider.chat(ChatRequest(messages=[Message(role="user", content="x")])))
    if exc_type is RateLimitError:
        assert exc_info.value.retry_after == 2.0
        assert exc_info.value.retryable is True


def test_timeout_maps_to_provider_timeout():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow upstream", request=request)

    provider = OpenAICompatibleProvider(_profile())
    provider._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderTimeoutError):
        asyncio.run(provider.chat(ChatRequest(messages=[Message(role="user", content="x")])))


def test_missing_api_key_raises_config_error():
    provider = OpenAICompatibleProvider(_profile(api_key=""))
    with pytest.raises(ProviderConfigError):
        asyncio.run(provider.chat(ChatRequest(messages=[Message(role="user", content="x")])))


def test_mock_provider_scripted_plan_and_context_window():
    profile = ProviderProfile(name="mock", type="mock", model="mock", context_window=500, max_output_tokens=256)
    provider = MockProvider(profile)
    plan = [{"tool": "read_file", "arguments": {"path": "a.py"}}, {"final": "done"}]
    resp = asyncio.run(
        provider.chat(
            ChatRequest(
                messages=[Message(role="system", content="sys"), Message(role="user", content="fix bug")],
                tools=[],
                metadata={"mock_plan": plan, "step_index": 0},
            )
        )
    )
    assert resp.tool_calls[0].name == "read_file"
    resp2 = asyncio.run(
        provider.chat(
            ChatRequest(
                messages=[Message(role="user", content="x")],
                tools=[],
                metadata={"mock_plan": plan, "step_index": 1},
            )
        )
    )
    assert resp2.content == "done" and not resp2.tool_calls
    with pytest.raises(ContextOverflowError):
        asyncio.run(
            provider.chat(
                ChatRequest(
                    messages=[Message(role="user", content="x " * 2000)],
                    tools=[],
                    metadata={"mock_plan": plan, "step_index": 0},
                )
            )
        )


def test_registry_env_expansion_and_public_listing(tmp_path, monkeypatch):
    monkeypatch.setenv("TEST_DEEPSEEK_KEY", "sk-from-env")
    providers_file = tmp_path / "providers.yaml"
    providers_file.write_text(
        """
default_provider: deepseek
judge_provider: mock
profiles:
  deepseek:
    type: openai_compatible
    model: deepseek-chat
    base_url: https://api.deepseek.com/v1
    api_key: ${TEST_DEEPSEEK_KEY}
  mock:
    type: mock
    model: mock
    requires_api_key: false
""",
        encoding="utf-8",
    )
    registry = ProviderRegistry(config_path=providers_file)
    profile = registry.get_profile("deepseek")
    assert profile.api_key == "sk-from-env"
    public = {p["name"]: p for p in registry.list_public()}
    assert public["deepseek"]["api_key_configured"] is True
    assert "api_key" not in public["deepseek"]
    assert public["deepseek"]["is_default"] is True
    assert public["mock"]["is_judge_default"] is True
