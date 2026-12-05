import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from app.agent import graph, tools
from app.agent.state import get_default_state
from app.core.config import settings
from app.services.agent_service import AgentService
from app.services.llm_service import LLMService

pytestmark = pytest.mark.unit
CALL = {"id": "calc", "function": {"name": "calculator", "arguments": '{"expression":"2+3"}'}}


async def noop(*args, **kwargs):
    return None


def streaming_service(llm):
    service = AgentService.__new__(AgentService)
    service.llm = llm
    service._ensure_tools_synced = noop
    service.session_repo = SimpleNamespace(
        verify_owner=lambda *a: _value(SimpleNamespace(model_name="deepseek-chat")), touch=noop
    )
    service.message_repo = SimpleNamespace(
        create=lambda **kw: _value(SimpleNamespace(id=101)),
        get_recent_history=lambda *a, **kw: _value([]),
    )
    service._retrieve_rag_context = noop
    service._rag_retriever = None
    service.doc_repo = None
    return service


async def _value(value):
    return value


@pytest.mark.asyncio
async def test_stream_tool_has_real_execution_time(monkeypatch):
    class LLM:
        build_messages = staticmethod(lambda *args: [{"role": "user", "content": "calc"}])

        async def chat_with_tools_stream(self, messages, definitions, model=None):
            if messages[-1]["role"] == "tool":
                yield "token", "5"
            else:
                yield "tool_calls", [CALL]

    async def slow_tool(args, context):
        await asyncio.sleep(0.02)
        return "2+3 = 5"

    monkeypatch.setitem(tools._TOOL_EXECUTORS, "calculator", slow_tool)
    events = [event async for event in streaming_service(LLM()).chat_stream("calc", 1, 1)]
    result = next(event for event in events if "event: tool_result" in event)
    assert "2+3 = 5" in result
    assert "timeout" not in result


@pytest.mark.asyncio
async def test_zero_remaining_budget_never_starts_executor(monkeypatch):
    executions = []

    async def executor(*args):
        executions.append(True)
        return "5"

    monkeypatch.setitem(tools._TOOL_EXECUTORS, "calculator", executor)
    result = await tools.execute_tool(CALL, {"remaining_seconds": 0})
    assert json.loads(result)["error_type"] == "budget_exceeded"
    assert executions == []


@pytest.mark.asyncio
@pytest.mark.parametrize("run_limited", [False, True])
async def test_tool_timeout_distinguishes_run_budget_exhaustion(monkeypatch, run_limited):
    started, cancelled = asyncio.Event(), asyncio.Event()

    async def executor(*args):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    monkeypatch.setitem(tools._TOOL_EXECUTORS, "calculator", executor)
    context = {"tool_timeout_seconds": 1 if run_limited else 0.02, "tool_max_retries": 0}
    if run_limited:
        context["deadline"] = time.monotonic() + 0.02
    result = await tools.execute_tool(CALL, context)
    assert started.is_set() and cancelled.is_set()
    assert json.loads(result)["error_type"] == ("budget_exceeded" if run_limited else "timeout")


@pytest.mark.asyncio
async def test_retries_share_one_tool_deadline(monkeypatch):
    clock = [100.0]
    executions = []

    async def executor(*args):
        executions.append(True)
        clock[0] += 1.1
        return tools._error_result("upstream_error", "retry", retryable=True)

    monkeypatch.setattr(tools, "time", SimpleNamespace(monotonic=lambda: clock[0]), raising=False)
    monkeypatch.setitem(tools._TOOL_EXECUTORS, "calculator", executor)
    result = await tools.execute_tool(CALL, {"tool_timeout_seconds": 1, "tool_max_retries": 3})
    assert len(executions) == 1
    assert json.loads(result)["error_type"] == "timeout"


@pytest.mark.asyncio
async def test_context_deadlines_are_request_local():
    first = get_default_state(started_at=time.monotonic() - 10)
    second = get_default_state(started_at=time.monotonic())
    a, b = await asyncio.gather(graph._build_tool_context(first), graph._build_tool_context(second))
    assert b["remaining_seconds"] - a["remaining_seconds"] > 9


@pytest.mark.asyncio
@pytest.mark.parametrize("manual", [False, True])
async def test_model_is_local_to_each_graph_or_manual_run(monkeypatch, manual):
    monkeypatch.setattr(settings, "LLM_ALLOWED_MODELS", ["model-a", "model-b"])

    async def model(self, messages, definitions):
        await asyncio.sleep(0)
        return {"type": "text", "content": self.model}

    monkeypatch.setattr(LLMService, "chat_with_tools", model)
    if manual:
        monkeypatch.setattr(graph, "create_agent_graph", lambda: None)
    results = await asyncio.gather(
        *(
            graph.run_agent([{"role": "user", "content": "hello"}], model_name=name)
            for name in ["model-a", "model-b"]
        )
    )
    assert [result["result"] for result in results] == ["model-a", "model-b"]


@pytest.mark.asyncio
async def test_stream_uses_session_model_without_request_override(monkeypatch):
    monkeypatch.setattr(settings, "LLM_ALLOWED_MODELS", ["deepseek-chat"])
    seen = []

    class LLM:
        build_messages = staticmethod(lambda *args: [])

        async def chat_with_tools_stream(self, messages, definitions, model=None):
            seen.append(model)
            yield "token", "ok"

    events = [event async for event in streaming_service(LLM()).chat_stream("hello", 1, 1)]
    assert events
    assert seen == ["deepseek-chat"]


@pytest.mark.asyncio
async def test_legacy_checkpoint_without_model_uses_run_primary(monkeypatch):
    from langgraph.checkpoint.memory import InMemorySaver

    monkeypatch.setattr(settings, "LLM_ALLOWED_MODELS", ["model-a"])

    async def model(self, messages, definitions):
        return {"type": "text", "content": self.model}

    monkeypatch.setattr(LLMService, "chat_with_tools", model)
    saver = InMemorySaver()
    run_id = "stage1-legacy"
    first = await graph.run_agent([], checkpointer=saver, run_id=run_id, model_name="model-a")
    assert first["result"] == "model-a"
    compiled = graph.create_agent_graph(checkpointer=saver)
    await compiled.aupdate_state({"configurable": {"thread_id": run_id}}, {"model_name": None})
    restored = await graph.run_agent([], checkpointer=saver, run_id=run_id, model_name="model-a")
    assert restored["result"] == "model-a"


@pytest.mark.asyncio
async def test_summary_uses_primary_model(monkeypatch):
    monkeypatch.setattr(settings, "LLM_ALLOWED_MODELS", ["model-b"])

    async def chat(self, messages, use_cache=True, model=None):
        assert not use_cache
        return self.model

    monkeypatch.setattr(LLMService, "chat", chat)
    assert await graph.summarize_without_tools([], 2, model_name="model-b") == "model-b"
