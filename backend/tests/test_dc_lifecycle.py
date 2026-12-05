"""DC: ownership must end before GC, including cancellation and send failures."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import anyio
import pytest
from starlette.requests import ClientDisconnect

import app.routers.v1.agent as agent_router
from app.core import deps
from app.core.rate_limiter import RateLimitMiddleware
from app.core.streaming import ClosingStreamingResponse
from app.routers.v1.agent import agent_chat_stream
from app.routers.v1.chat import send_message_stream
from app.schemas.agent import AgentChatRequest
from app.schemas.chat import SendMessageRequest
from app.services.agent_service import AgentService
from app.services.llm_service import LLMService

pytestmark = pytest.mark.unit


@pytest.mark.asyncio
async def test_disconnect_during_timeout_cleanup_does_not_cancel_cleanup_again():
    cleaned = asyncio.Event()
    response_task = None

    async def events():
        async with asyncio.timeout(0):
            try:
                await asyncio.Future()
            finally:
                # A deadline has already cancelled the streaming task. Disconnect
                # can reach the response owner while terminal DB cleanup suspends.
                response_task.cancel()
                await anyio.lowlevel.checkpoint()
                cleaned.set()
        yield b"unreachable"

    async def send(message):
        pass

    response_task = asyncio.create_task(ClosingStreamingResponse(events()).stream_response(send))
    with pytest.raises((TimeoutError, asyncio.CancelledError)):
        await response_task
    assert cleaned.is_set(), "disconnect interrupted cleanup already started by a deadline"


@pytest.mark.asyncio
async def test_disconnect_joins_async_cleanup_without_repeated_cancellation():
    sent = asyncio.Event()
    cleaned = asyncio.Event()

    async def events():
        try:
            yield b"partial"
            await asyncio.Future()
        finally:
            # Driver invalidation and generator cleanup can themselves suspend.
            await anyio.lowlevel.checkpoint()
            cleaned.set()

    async def send(message):
        if message["type"] == "http.response.body":
            sent.set()

    async def receive():
        await sent.wait()
        return {"type": "http.disconnect"}

    response = ClosingStreamingResponse(events())
    await response({"type": "http", "asgi": {"spec_version": "2.3"}}, receive, send)
    assert cleaned.is_set()


@pytest.mark.asyncio
@pytest.mark.parametrize("dependency_name", ["mysql", "pg", "vector"])
async def test_successful_db_exit_finishes_commit_in_cancelled_scope(monkeypatch, dependency_name):
    """A response may swallow disconnect cancellation before dependencies exit normally."""
    import app.database.session as database_module

    events = []

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def commit(self):
            await anyio.lowlevel.checkpoint()
            events.append("commit")

        async def rollback(self):
            await anyio.lowlevel.checkpoint()
            events.append("rollback")

        async def close(self):
            await anyio.lowlevel.checkpoint()
            events.append("close")

    monkeypatch.setattr(database_module, "MySQLAsyncSessionLocal", Session)
    monkeypatch.setattr(database_module, "PostgreSQLAsyncSessionLocal", Session)
    monkeypatch.setattr(deps, "PostgreSQLAsyncSessionLocal", Session)
    factory = {
        "mysql": database_module.get_mysql_db,
        "pg": database_module.get_pg_db,
        "vector": deps.get_vector_db,
    }[dependency_name]
    dependency = factory()
    await anext(dependency)
    with anyio.CancelScope() as scope:
        scope.cancel()
        with pytest.raises(StopAsyncIteration):
            await anext(dependency)
    assert events == ["commit", "close"]


@pytest.mark.asyncio
async def test_rate_limiter_finishes_request_cleanup_after_last_body(monkeypatch):
    """Sending the final body must not cancel the application's remaining cleanup."""
    import app.core.rate_limiter as rate_limit_module

    limiter = SimpleNamespace(
        check_global_rate=AsyncMock(return_value=(True, 1000)),
        check_ip_rate=AsyncMock(return_value=(True, 59)),
    )
    monkeypatch.setattr(rate_limit_module, "RateLimiter", lambda: limiter)
    sent = asyncio.Event()
    cleaned = asyncio.Event()

    async def downstream(scope, receive, send):
        try:
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"done", "more_body": False})
        finally:
            await sent.wait()
            await anyio.lowlevel.checkpoint()
            cleaned.set()

    async def receive():
        await asyncio.Future()

    async def send(message):
        if message["type"] == "http.response.body" and not message.get("more_body", False):
            sent.set()

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/stream",
        "headers": [],
        "asgi": {"spec_version": "2.3"},
        "client": ("127.0.0.1", 12345),
    }
    await asyncio.wait_for(RateLimitMiddleware(downstream)(scope, receive, send), 10)
    assert cleaned.is_set(), "application cleanup was cancelled after the response body"


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["success", "error", "cancel", "close"])
async def test_db_dependency_forwards_exit_before_return(monkeypatch, outcome):
    events = []

    # Patch the factory, retaining the actual dependency forwarding behavior.
    import app.database.session as database_module

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            events.append("close")

        async def commit(self):
            events.append("commit")

        async def rollback(self):
            events.append("rollback")

        async def close(self):
            events.append("close")

    monkeypatch.setattr(database_module, "MySQLAsyncSessionLocal", Session)
    dependency = deps.get_db()
    await anext(dependency)
    if outcome == "success":
        with pytest.raises(StopAsyncIteration):
            await anext(dependency)
        assert "commit" in events
    elif outcome == "close":
        await dependency.aclose()
        assert "commit" not in events
    else:
        error = ValueError("business") if outcome == "error" else asyncio.CancelledError()
        with pytest.raises(type(error)):
            await dependency.athrow(error)
        assert "commit" not in events
        assert "rollback" in events
    assert "close" in events, "inner database dependency is still suspended"


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["chat", "agent"])
@pytest.mark.parametrize("spec", ["2.3", "2.4"])
async def test_response_closes_suspended_service_on_send_failure(route, spec):
    closed = asyncio.Event()
    disconnected = asyncio.Event()

    async def stream(**kwargs):
        try:
            yield 'data: {"token":"one"}\n\n'
            await asyncio.Future()
        finally:
            closed.set()

    service = SimpleNamespace(send_message_stream=stream, chat_stream=stream)
    user = SimpleNamespace(id=1)
    if route == "chat":
        response = await send_message_stream(1, SendMessageRequest(content="one"), user, service)
    else:
        response = await agent_chat_stream(AgentChatRequest(content="one"), user, service)

    async def send(message):
        if message["type"] == "http.response.body":
            if spec == "2.4":
                raise OSError("client closed")
            disconnected.set()
            await asyncio.Future()

    async def receive():
        await disconnected.wait()
        return {"type": "http.disconnect"}

    scope = {"type": "http", "asgi": {"spec_version": spec}}
    try:
        if spec == "2.4":
            with pytest.raises(ClientDisconnect):
                await response(scope, receive, send)
        else:
            await response(scope, receive, send)
        assert closed.is_set(), "response returned without closing service generator"
    finally:
        await response.body_iterator.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["chat_stream", "chat_with_tools_stream"])
@pytest.mark.parametrize("outcome", ["normal", "close", "error", "cancel"])
async def test_llm_stream_closes_sdk_response(method, outcome):
    class SDKStream:
        def __init__(self):
            self.closed = False
            self.entered = asyncio.Event()

        def __aiter__(self):
            return self.chunks()

        async def chunks(self):
            yield SimpleNamespace(
                choices=[SimpleNamespace(delta=SimpleNamespace(content="one", tool_calls=[]))]
            )
            self.entered.set()
            if outcome == "error":
                raise OSError("upstream lost")
            if outcome == "cancel":
                await asyncio.Future()

        async def close(self):
            self.closed = True

    sdk = SDKStream()
    service = LLMService.__new__(LLMService)
    service.model, service.max_tokens, service.temperature = "deepseek-chat", 10, 0
    service._call_with_model_fallback = AsyncMock(return_value=sdk)
    stream = getattr(service, method)([])
    await anext(stream)
    if outcome == "close":
        await stream.aclose()
    elif outcome == "cancel":
        task = asyncio.create_task(anext(stream))
        await sdk.entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    elif outcome == "error":
        with pytest.raises(Exception, match="upstream lost"):
            await anext(stream)
    else:
        with pytest.raises(StopAsyncIteration):
            await anext(stream)
    assert sdk.closed, "SDK response remained open after generator exit"


@pytest.mark.asyncio
async def test_agent_cancel_scope_does_not_interrupt_terminal_cleanup():
    service = AgentService.__new__(AgentService)
    service._active_run_id, service._lease_lost = "run", False
    persisted = SimpleNamespace(status="running")

    async def rollback():
        await anyio.sleep(0)

    service.db = SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock(side_effect=rollback))
    service.run_service = SimpleNamespace(
        runs=SimpleNamespace(get_run=AsyncMock(return_value=persisted)),
        finish_run=AsyncMock(),
    )
    with anyio.CancelScope() as scope:
        async with service._track_run():
            scope.cancel()
            await anyio.sleep(0)
    service.db.rollback.assert_awaited_once()
    service.run_service.finish_run.assert_awaited_once()
    assert service.run_service.finish_run.call_args.kwargs["status"] == "stopped"
    service.db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_approval_subscription_disconnect_only_closes_subscription(monkeypatch):
    run = SimpleNamespace(status="waiting_approval")
    approval = SimpleNamespace(approval_id="approval", run_id="run", status="waiting_approval")
    service = SimpleNamespace(
        runs=SimpleNamespace(
            get_run=AsyncMock(return_value=run), get_approval=AsyncMock(return_value=approval)
        ),
        expire_pending=AsyncMock(),
    )
    monkeypatch.setattr(agent_router, "AgentRunService", lambda _db: service)
    monkeypatch.setattr(agent_router, "_can_access_run", AsyncMock(return_value=True))
    db = SimpleNamespace(commit=AsyncMock())
    response = await agent_router.stream_approval_status(
        "run", "approval", SimpleNamespace(id=1), db
    )
    sent = asyncio.Event()

    async def send(message):
        if message["type"] == "http.response.body" and message.get("body"):
            sent.set()

    async def receive():
        await sent.wait()
        return {"type": "http.disconnect"}

    await asyncio.wait_for(
        response({"type": "http", "asgi": {"spec_version": "2.3"}}, receive, send), 10
    )
    assert approval.status == "waiting_approval"
    assert service.expire_pending.await_count == 1
    assert db.commit.await_count >= 1
