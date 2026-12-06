import json
from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.agent.tools import _check_tool_permission, execute_tool, execute_tools_parallel
from app.services.agent_lock_service import AgentSessionBusy, AgentSessionLock
from app.services.agent_run_service import AgentPermissionError, AgentRunService
from app.utils.datetime_utils import utc_now

pytestmark = pytest.mark.unit


def test_sensitive_arguments_are_redacted_and_hash_is_stable():
    service = AgentRunService.__new__(AgentRunService)
    value = {"api_token": "secret", "query": "hello"}
    assert "secret" not in service.redact(value)
    assert service.hash_arguments(
        {"query": "hello", "api_token": "secret"}
    ) == service.hash_arguments(value)


def test_tool_permission_rejects_role_and_scope():
    context = {
        "tool_policies": {
            "write_tool": {
                "allowed_roles": ["admin"],
                "allowed_scopes": ["billing:write"],
            }
        },
        "user_role": "user",
        "user_scopes": [],
    }
    result = _check_tool_permission("write_tool", context)
    assert json.loads(result)["error_type"] == "permission_error"


@pytest.mark.asyncio
async def test_requires_confirmation_stops_before_executor(monkeypatch):
    from app.agent import tools

    called = False

    async def executor(args, context):
        nonlocal called
        called = True
        return "executed"

    monkeypatch.setitem(tools._TOOL_EXECUTORS, "calculator", executor)
    result = await execute_tool(
        {"function": {"name": "calculator", "arguments": '{"expression":"1+1"}'}},
        {
            "tool_policies": {"calculator": {"requires_confirmation": True}},
        },
    )
    assert json.loads(result)["error_type"] == "approval_required"
    assert called is False


@pytest.mark.asyncio
async def test_session_lock_uses_owner_token(monkeypatch):
    class FakeRedis:
        is_available = True

        async def get_client(self):
            return object()

        async def acquire_lock(self, key, ttl):
            assert "agent:session-lock" in key
            assert ttl == 10
            return "owner-token"

        async def release_lock(self, key, token):
            assert token == "owner-token"
            return True

    fake = FakeRedis()
    monkeypatch.setattr("app.services.agent_lock_service.redis_manager", fake)
    lock = AgentSessionLock(2, 3, ttl=10)
    await lock.acquire()
    assert lock.token == "owner-token"
    await lock.release()
    assert lock.token is None


@pytest.mark.asyncio
async def test_session_lock_rejects_when_redis_unavailable(monkeypatch):
    class FakeRedis:
        is_available = False

        async def get_client(self):
            return None

    monkeypatch.setattr("app.services.agent_lock_service.redis_manager", FakeRedis())
    with pytest.raises(AgentSessionBusy):
        await AgentSessionLock(2, 3).acquire()


@pytest.mark.asyncio
async def test_run_service_creates_and_finishes_run(monkeypatch):
    class FakeRuns:
        async def create_run(self, **kwargs):
            return SimpleNamespace(**kwargs)

        async def update_run(self, run, **values):
            for key, value in values.items():
                setattr(run, key, value)
            return run

    service = AgentRunService(SimpleNamespace())
    service.runs = FakeRuns()
    run = await service.start_run(
        user_id=1, tenant_id=2, session_id=3, content="hello", model_name="test"
    )
    assert run.status == "running"
    run.started_at = utc_now() - timedelta(seconds=1)
    finished = await service.finish_run(
        run,
        status="completed",
        budget={"prompt_tokens": 3, "completion_tokens": 4, "estimated_cost": 0.1},
    )
    assert finished.status == "completed"
    assert finished.prompt_tokens == 3
    assert finished.duration_ms >= 0


@pytest.mark.asyncio
async def test_approval_decision_expires_and_is_idempotent():
    class FakeDB:
        async def flush(self):
            return None

    service = AgentRunService(FakeDB())
    approval = SimpleNamespace(
        status="waiting_approval",
        expires_at=utc_now() - timedelta(seconds=1),
        approver_id=None,
        reason=None,
        decided_at=None,
    )
    expired = await service.decide_approval(approval, approver_id=9, approved=True, reason="late")
    assert expired.status == "expired"
    again = await service.decide_approval(approval, approver_id=10, approved=True, reason="again")
    assert again.approver_id == 9


@pytest.mark.asyncio
async def test_approval_callback_creates_pending_record():
    class FakeRuns:
        async def create_approval(self, **kwargs):
            kwargs["approval_id"] = "approval-1"
            return SimpleNamespace(**kwargs)

    service = AgentRunService(SimpleNamespace())
    service.runs = FakeRuns()
    callback = await service.approval_callback(run_id="run-1", user_id=2, tenant_id=3)
    approval_id = await callback(
        {"id": "call-1", "function": {"name": "write_tool"}},
        {"value": "x"},
        {"risk_level": "high"},
    )
    assert approval_id == "approval-1"


@pytest.mark.asyncio
async def test_redis_manager_lock_methods_use_token(monkeypatch):
    from app.core.redis_client import RedisManager

    class FakeClient:
        async def set(self, key, value, ex, nx):
            assert nx is True
            self.value = value
            return True

        async def eval(self, script, count, key, token):
            assert token == self.value
            return 1

    manager = RedisManager()
    client = FakeClient()
    monkeypatch.setattr(manager, "get_client", lambda: _return_client(client))
    token = await manager.acquire_lock("key", 5)
    assert token
    assert await manager.release_lock("key", token) is True


@pytest.mark.asyncio
async def test_record_tool_call_writes_audit(monkeypatch):
    class FakeRuns:
        async def create_tool_call(self, **kwargs):
            return SimpleNamespace(**kwargs)

    class FakeAudit:
        async def record(self, *args, **kwargs):
            assert args == ("agent.tool_call",)
            assert kwargs["detail"]["tool_name"] == "calculator"

    monkeypatch.setattr("app.services.agent_run_service.AuditService", lambda db: FakeAudit())
    service = AgentRunService(SimpleNamespace())
    service.runs = FakeRuns()
    call = await service.record_tool_call(
        run_id="run-1",
        sequence_no=1,
        tool_call_id="call-1",
        tool_name="calculator",
        arguments_hash="hash",
        status="completed",
    )
    assert call.tool_name == "calculator"


@pytest.mark.asyncio
async def test_agent_run_authorize_checks_role_and_scope():
    service = AgentRunService(SimpleNamespace())
    tool = SimpleNamespace(
        enabled=True,
        disabled_at=None,
        allowed_roles=["admin"],
        allowed_scopes=["write"],
    )
    with pytest.raises(AgentPermissionError):
        await service.authorize(tool, user_id=1, role="user", scopes=set())
    with pytest.raises(AgentPermissionError):
        await service.authorize(tool, user_id=1, role="admin", scopes=set())
    await service.authorize(tool, user_id=1, role="admin", scopes={"write"})
    tool.enabled = False
    with pytest.raises(AgentPermissionError):
        await service.authorize(tool, user_id=1, role="admin", scopes={"write"})


@pytest.mark.asyncio
async def test_readonly_tools_can_execute_in_parallel(monkeypatch):
    from app.agent import tools

    async def executor(args, context):
        return args["expression"]

    monkeypatch.setitem(tools._TOOL_EXECUTORS, "calculator", executor)
    calls = [
        {"function": {"name": "calculator", "arguments": '{"expression":"1"}'}},
        {"function": {"name": "calculator", "arguments": '{"expression":"2"}'}},
    ]
    result = await execute_tools_parallel(
        calls,
        {"tool_policies": {"calculator": {"risk_level": "low", "idempotent": True}}},
    )
    assert result == ["1", "2"]


async def _return_client(client):
    return client


@pytest.mark.asyncio
async def test_batch_deduplicates_before_parallel_execution(monkeypatch):
    from app.agent import tools
    from app.agent.graph import execute_tool_node
    from app.agent.state import get_default_state

    seen = []

    async def executor(args, context):
        seen.append(args["expression"])
        return args["expression"]

    monkeypatch.setitem(tools._TOOL_EXECUTORS, "calculator", executor)
    calls = [
        {
            "id": str(i),
            "function": {"name": "calculator", "arguments": json.dumps({"expression": value})},
        }
        for i, value in enumerate(("1", "1", "2"))
    ]
    state = get_default_state(
        tool_calls=calls, tool_policies={"calculator": {"risk_level": "low", "idempotent": True}}
    )
    result = await execute_tool_node(state)
    assert sorted(seen) == ["1", "2"]
    assert [item["error_type"] for item in result["tool_results"]] == [None, "duplicate_call", None]


@pytest.mark.asyncio
async def test_high_risk_calls_require_approval_and_permission_first(monkeypatch):
    from app.agent import tools

    async def execute(args, context):
        pytest.fail("executor must stay blocked")

    requests = []

    async def request_approval(call, arguments, policy):
        requests.append((call, arguments))
        return "approval-123"

    monkeypatch.setitem(tools._TOOL_EXECUTORS, "calculator", execute)
    call = {"id": "one", "function": {"name": "calculator", "arguments": '{"expression":"2+3"}'}}
    context = {
        "tool_policies": {"calculator": {"risk_level": "high", "allowed_roles": ["admin"]}},
        "user_role": "user",
        "approval_callback": request_approval,
    }
    assert json.loads(await tools.execute_tool(call, context))["error_type"] == "permission_error"
    assert not requests
    context["user_role"] = "admin"
    assert json.loads(await tools.execute_tool(call, context))["approval_id"] == "approval-123"
    assert requests == [(call, {"expression": "2+3"})]
