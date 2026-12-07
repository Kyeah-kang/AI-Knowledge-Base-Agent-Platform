"""Exercise non-thinking mode on the real SDK wire format, without network or databases."""

import json

import httpx
import pytest
from openai import AsyncOpenAI
from pydantic import ValidationError

from app.core import metrics
from app.core import retry as retry_mod
from app.core.config import Settings, settings
from app.core.exceptions import AppException
from app.services.llm_service import LLMService

pytestmark = pytest.mark.unit

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "calculator",
            "description": "Calculate an expression.",
            "parameters": {
                "type": "object",
                "properties": {"expression": {"type": "string"}},
                "required": ["expression"],
            },
        },
    }
]
MESSAGES = [{"role": "user", "content": "Calculate 1+1."}]
TOOL_CALL = {
    "id": "call_calc",
    "type": "function",
    "function": {"name": "calculator", "arguments": '{"expression":"1+1"}'},
}


@pytest.fixture(autouse=True)
def isolated_llm_settings(monkeypatch):
    monkeypatch.delenv("LLM_THINKING_MODE", raising=False)
    monkeypatch.setattr(settings, "LLM_THINKING_MODE", None)
    monkeypatch.setattr(settings, "LLM_MODEL_NAME", "deepseek-flash")
    monkeypatch.setattr(settings, "LLM_ALLOWED_MODELS", [])
    monkeypatch.setattr(settings, "LLM_FALLBACK_MODELS", [])
    monkeypatch.setattr(settings, "LLM_MAX_RETRIES", 0)
    metrics.reset()
    yield
    metrics.reset()


def test_thinking_mode_defaults_to_no_provider_extension():
    assert Settings(_env_file=None).LLM_THINKING_MODE is None


def test_thinking_mode_loads_disabled_from_environment(monkeypatch):
    monkeypatch.setenv("LLM_THINKING_MODE", "disabled")
    assert Settings(_env_file=None).LLM_THINKING_MODE == "disabled"


@pytest.mark.parametrize("value", ["enabled", "false", "", "unknown"])
def test_thinking_mode_rejects_unsupported_values(monkeypatch, value):
    monkeypatch.setenv("LLM_THINKING_MODE", value)
    with pytest.raises(ValidationError, match="LLM_THINKING_MODE"):
        Settings(_env_file=None)


def _response(payload, message, finish_reason="stop"):
    common = {"id": "chatcmpl-unit", "created": 0, "model": payload["model"]}
    if payload.get("stream"):
        chunk = {
            **common,
            "object": "chat.completion.chunk",
            "choices": [{"index": 0, "delta": message, "finish_reason": finish_reason}],
        }
        return httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n",
        )
    return httpx.Response(
        200,
        json={
            **common,
            "object": "chat.completion",
            "choices": [{"index": 0, "message": message, "finish_reason": finish_reason}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 1, "total_tokens": 6},
        },
    )


def _client(handler):
    return AsyncOpenAI(
        api_key="unit-only-not-a-real-key",
        base_url="https://llm.invalid/v1",
        max_retries=0,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


def _service(client):
    service = LLMService.__new__(LLMService)
    service.client = client
    service.is_available = True
    service.model = "deepseek-flash"
    service.max_tokens = 96
    service.temperature = 0.2
    return service


async def _invoke(service, method, messages):
    if method == "chat":
        return await service.chat(messages, use_cache=False)
    if method == "chat_stream":
        return "".join([part async for part in service.chat_stream(messages)])
    if method == "chat_with_tools":
        return await service.chat_with_tools(messages, TOOLS)
    return [event async for event in service.chat_with_tools_stream(messages, TOOLS)]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", [None, "disabled"])
@pytest.mark.parametrize(
    "method", ["chat", "chat_stream", "chat_with_tools", "chat_with_tools_stream"]
)
async def test_all_entrypoints_serialize_explicit_mode_only(monkeypatch, mode, method):
    monkeypatch.setattr(settings, "LLM_THINKING_MODE", mode)
    requests = []

    def handler(request):
        payload = json.loads(request.content)
        requests.append(payload)
        return _response(payload, {"role": "assistant", "content": "ok"})

    async with _client(handler) as client:
        result = await _invoke(_service(client), method, MESSAGES)

    expected = (
        {"type": "content", "content": "ok"}
        if method == "chat_with_tools"
        else [("token", "ok")]
        if method == "chat_with_tools_stream"
        else "ok"
    )
    assert result == expected
    assert len(requests) == 1
    payload = requests[0]
    assert payload["model"] == "deepseek-flash"
    assert payload["messages"] == MESSAGES
    assert payload["max_tokens"] == 96
    assert payload["temperature"] == 0.2
    assert bool(payload.get("stream")) == method.endswith("stream")
    assert "extra_body" not in payload  # SDK merges it into the JSON body.
    if mode is None:
        assert "thinking" not in payload
    else:
        assert payload["thinking"] == {"type": "disabled"}
    if "tools" in method:
        assert payload["tools"] == TOOLS
        assert payload["tool_choice"] == "auto"
    else:
        assert "tools" not in payload


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", [None, "disabled"])
@pytest.mark.parametrize("streaming", [False, True])
async def test_tool_continuation_requires_explicit_non_thinking_mode(monkeypatch, mode, streaming):
    """Emulate the provider's missing-reasoning rejection on the second request."""
    monkeypatch.setattr(settings, "LLM_THINKING_MODE", mode)
    requests = []

    def handler(request):
        payload = json.loads(request.content)
        requests.append(payload)
        disabled = payload.get("thinking") == {"type": "disabled"}
        if not any(message["role"] == "tool" for message in payload["messages"]):
            call = {"index": 0, **TOOL_CALL} if streaming else TOOL_CALL
            message = {"role": "assistant", "content": None, "tool_calls": [call]}
            if not disabled:
                message["reasoning_content"] = "Private mock reasoning, not an SSE token."
            return _response(payload, message, "tool_calls")
        if not disabled:
            return httpx.Response(
                400, json={"error": {"message": "Missing reasoning_content on tool continuation"}}
            )
        return _response(payload, {"role": "assistant", "content": "2"})

    method = "chat_with_tools_stream" if streaming else "chat_with_tools"
    async with _client(handler) as client:
        service = _service(client)
        first = await _invoke(service, method, MESSAGES)
        if streaming:
            assert [kind for kind, _ in first] == ["tool_calls"]
            calls = first[0][1]
        else:
            assert first["type"] == "tool_calls"
            calls = first["tool_calls"]
        messages = [
            *MESSAGES,
            {"role": "assistant", "content": "", "tool_calls": calls},
            {"role": "tool", "tool_call_id": "call_calc", "content": "2"},
        ]
        if mode is None:
            with pytest.raises(AppException, match="reasoning_content"):
                await _invoke(service, method, messages)
        else:
            result = await _invoke(service, method, messages)
            expected = [("token", "2")] if streaming else {"type": "content", "content": "2"}
            assert result == expected
    assert len(requests) == 2
    assert requests[1]["messages"][-1]["tool_call_id"] == "call_calc"
    assert "reasoning_content" not in requests[1]["messages"][-2]
    if mode == "disabled":
        assert all(payload["thinking"] == {"type": "disabled"} for payload in requests)


@pytest.mark.asyncio
@pytest.mark.parametrize("recovery", ["retry", "fallback"])
async def test_mode_survives_retry_and_fallback(monkeypatch, recovery):
    monkeypatch.setattr(settings, "LLM_THINKING_MODE", "disabled")
    if recovery == "retry":
        monkeypatch.setattr(settings, "LLM_MAX_RETRIES", 1)
    else:
        monkeypatch.setattr(settings, "LLM_FALLBACK_MODELS", ["backup-model"])

    async def no_wait(_seconds):
        return None

    monkeypatch.setattr(retry_mod, "_sleep", no_wait)
    requests = []

    def handler(request):
        payload = json.loads(request.content)
        requests.append(payload)
        if len(requests) == 1:
            return httpx.Response(500, json={"error": {"message": "Temporary mock failure"}})
        return _response(payload, {"role": "assistant", "content": "recovered"})

    async with _client(handler) as client:
        assert await _service(client).chat(MESSAGES, use_cache=False) == "recovered"
    assert len(requests) == 2
    expected_models = [
        "deepseek-flash",
        "deepseek-flash" if recovery == "retry" else "backup-model",
    ]
    assert [payload["model"] for payload in requests] == expected_models
    assert all(payload["thinking"] == {"type": "disabled"} for payload in requests)
