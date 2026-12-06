"""S0 status propagation, auditing and SSE contracts without external services."""

import json
from types import SimpleNamespace

import pytest

from app.agent import graph, tools
from app.agent.state import get_default_state
from app.services.agent_run_service import AgentRunService
from app.services.agent_service import AgentService
from app.utils.datetime_utils import utc_now

pytestmark = pytest.mark.unit


def call(expression="1/0", call_id="calc-1"):
    return {
        "id": call_id,
        "function": {"name": "calculator", "arguments": json.dumps({"expression": expression})},
    }


def parse_events(events):
    return [
        (
            event.splitlines()[0].removeprefix("event: "),
            json.loads(event.splitlines()[1].removeprefix("data: ")),
        )
        for event in events
    ]


@pytest.mark.asyncio
async def test_failed_tool_remains_recoverable_and_audit_records_failure(monkeypatch):
    state = get_default_state(tool_calls=[call()], status="running")
    batch = await graph.execute_tool_node(state)
    assert batch["status"] == "running"
    assert batch["tool_results"][0]["error_type"] == "invalid_arguments"
    recorded = []

    async def record(**kwargs):
        recorded.append(kwargs)

    service = AgentRunService(SimpleNamespace())
    monkeypatch.setattr(service, "record_tool_call", record)
    await service.trace_tool(
        SimpleNamespace(run_id="run", user_id=1),
        1,
        call(),
        batch["tool_results"][0]["result"],
        utc_now(),
        {},
        None,
    )
    assert recorded[0]["status"] == "failed"
    assert recorded[0]["error_type"] == "invalid_arguments"


@pytest.mark.asyncio
async def test_duplicate_termination_preserves_its_specific_cause(monkeypatch):
    monkeypatch.setattr(graph.settings, "AGENT_MAX_DUPLICATE_CALLS", 1)
    state = get_default_state(tool_calls=[call("2+3"), call("2+3")], status="running")
    batch = await graph.execute_tool_node(state)
    assert batch["status"] == "failed" and batch["error_type"] == "duplicate_call"
    state.update(batch)
    assert graph._extract_result(state)["error_type"] == "duplicate_call"


@pytest.mark.asyncio
async def test_resumed_execution_failure_is_not_misreported_as_budget_error(monkeypatch):
    async def fail(*args):
        return tools._error_result("permission_error", "权限已撤销")

    monkeypatch.setattr(graph, "_execute_with_checkpoint", fail)
    state = get_default_state(
        status="waiting_approval",
        approved_call={
            "call": call(),
            "approval_id": "a1",
            "approval_grant": ["calc-1", "calculator", "{}"],
        },
    )
    batch = await graph.call_llm_node(state)
    assert batch["status"] == "failed" and batch["error_type"] == "permission_error"
    state.update(batch)
    assert graph._extract_result(state)["error_type"] == "permission_error"
    # Old persisted checkpoints have no error_type key.
    assert graph._extract_result(get_default_state(status="completed"))["error_type"] is None


def stream_service(llm):
    saved = []

    async def value(result=None, **kwargs):
        return result

    async def create(**kwargs):
        saved.append(kwargs)
        return SimpleNamespace(id=len(saved))

    service = AgentService.__new__(AgentService)
    service.llm = llm
    service._ensure_tools_synced = value
    service.session_repo = SimpleNamespace(
        verify_owner=lambda *args: value(SimpleNamespace(model_name="deepseek-chat")),
        touch=value,
    )
    service.message_repo = SimpleNamespace(
        create=create, get_recent_history=lambda *args, **kw: value([])
    )
    service._retrieve_rag_context = value
    service._rag_retriever = None
    service.doc_repo = None
    return service, saved


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "cause,expected", [("permission_error", "permission_error"), (None, "state_error")]
)
async def test_run_result_preserves_cause_and_uses_neutral_fallback(monkeypatch, cause, expected):
    async def failed(state):
        return {"status": "failed", "error_type": cause}

    monkeypatch.setattr(graph, "create_agent_graph", lambda: None)
    monkeypatch.setattr(graph, "_run_manual_loop", failed)
    result = await graph.run_agent([{"role": "user", "content": "test"}])
    assert result["error_type"] == expected


class ToolLLM:
    build_messages = staticmethod(lambda *args: [{"role": "user", "content": "calc"}])

    async def chat_with_tools_stream(self, messages, tools=None, model=None):
        if messages[-1]["role"] == "tool":
            yield "token", "可以重新提供有效的表达式。"
        else:
            yield "tool_calls", [call("1/0", "first"), call("2+3", "second")]


@pytest.mark.asyncio
async def test_sse_identifies_same_named_calls_and_reports_structured_errors():
    service, saved = stream_service(ToolLLM())
    events = parse_events([event async for event in service.chat_stream("calc", 1, 1)])
    starts = [data for name, data in events if name == "tool_call"]
    results = [data for name, data in events if name == "tool_result"]
    assert [item["tool_call_id"] for item in starts] == ["first", "second"]
    assert [item["tool_call_id"] for item in results] == ["first", "second"]
    assert results[0]["status"] == "failed" and results[0]["error_type"] == "invalid_arguments"
    assert results[1]["status"] == "completed" and results[1]["error_type"] is None
    assert events[-1][1]["status"] == "completed"
    assert saved[-1]["extra_meta"]["tool_calls"] == results


@pytest.mark.asyncio
async def test_sse_error_classification_does_not_depend_on_truncated_display(monkeypatch):
    async def fail(*args):
        return json.dumps({"message": "x" * 300, "error_type": "upstream_error"})

    monkeypatch.setitem(tools._TOOL_EXECUTORS, "calculator", fail)
    service, _ = stream_service(ToolLLM())
    events = parse_events([event async for event in service.chat_stream("calc", 1, 1)])
    result = next(data for name, data in events if name == "tool_result")
    assert len(result["result"]) == 200
    with pytest.raises(json.JSONDecodeError):
        json.loads(result["result"])
    assert result["error_type"] == "upstream_error" and result["status"] == "failed"


@pytest.mark.asyncio
async def test_sse_terminal_error_retains_specific_cause(monkeypatch):
    monkeypatch.setattr(graph.settings, "AGENT_MAX_DUPLICATE_CALLS", 1)

    class DuplicateLLM(ToolLLM):
        async def chat_with_tools_stream(self, *args, **kwargs):
            yield "tool_calls", [call("2+3"), call("2+3")]

    service, saved = stream_service(DuplicateLLM())
    events = parse_events([event async for event in service.chat_stream("calc", 1, 1)])
    error = next(data for name, data in events if name == "error")
    assert error["error_type"] == "duplicate_call"
    assert events[-1][1]["status"] == "failed"
    assert saved[-1]["extra_meta"]["agent_status"] == "failed"


@pytest.mark.asyncio
async def test_refusal_is_a_visible_message_and_completed_terminal_state():
    service, saved = stream_service(ToolLLM())
    service._last_retrieval_result = SimpleNamespace(
        has_evidence=False, rejection_reason="no_candidates"
    )
    events = parse_events([event async for event in service.chat_stream("q", 1, 1)])
    refusal = next(data for name, data in events if name == "refusal")
    assert refusal["message"] and refusal["reason"] == "no_candidates"
    assert events[-1][1]["status"] == "completed"
    assert saved[-1]["content"] == refusal["message"]
