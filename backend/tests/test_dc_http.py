"""DC integration: real TCP, real auth/DB, local OpenAI-compatible upstream."""

import asyncio
import gc
import logging
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
from dc_http_support import LocalModel, http_client, open_stream, read_until, serve, wait_until
from fastapi import Depends, FastAPI
from sqlalchemy import select, text
from starlette.middleware.base import BaseHTTPMiddleware

from app.agent import tools as agent_tools
from app.core.config import settings
from app.core.rate_limiter import RateLimitMiddleware
from app.core.redis_client import redis_manager
from app.core.security import create_access_token
from app.core.streaming import ClosingStreamingResponse
from app.database.session import MySQLAsyncSessionLocal, get_mysql_db, mysql_engine, pg_engine
from app.main import app
from app.models.agent_run import AgentRun
from app.models.chat import ChatMessage, ChatSession
from app.models.user import User
from app.repositories.agent_run_repo import AgentRunRepository
from app.repositories.chat_repo import ChatSessionRepository
from app.repositories.tenant_repo import TenantRepository
from app.services.agent_service import AgentService
from app.services.chat_service import ChatService

pytestmark = pytest.mark.integration


@pytest_asyncio.fixture
async def network(monkeypatch, caplog):
    # Fail closed: these tests must never mutate a normal development/business database.
    assert settings.MYSQL_DATABASE == settings.POSTGRES_DATABASE == "stage1_test"
    assert settings.MYSQL_HOST == settings.POSTGRES_HOST == settings.REDIS_HOST == "127.0.0.1"
    assert settings.REDIS_PORT not in {6379, 51246}
    caplog.set_level(logging.ERROR)
    monkeypatch.setattr(settings, "AGENT_TASK_WORKER_ENABLED", False)
    monkeypatch.setattr(settings, "DOCUMENT_TASK_WORKER_ENABLED", False)
    local = LocalModel()
    async with serve(local.app) as upstream:
        monkeypatch.setattr(settings, "LLM_API_BASE", upstream + "/v1")
        monkeypatch.setattr(settings, "LLM_MAX_RETRIES", 0)
        monkeypatch.setattr(settings, "LLM_FALLBACK_MODELS", [])
        await redis_manager.get_client()
        users = []
        async with MySQLAsyncSessionLocal() as db:
            for _ in range(10):
                user = User(username="dc-" + uuid4().hex, hashed_password="test")
                db.add(user)
                await db.flush()
                tenant = await TenantRepository(db).ensure_for_user(user.id)
                session = ChatSession(
                    user_id=user.id, title="DC", model_name=settings.LLM_MODEL_NAME
                )
                db.add(session)
                await db.flush()
                users.append(
                    SimpleNamespace(
                        id=user.id,
                        session_id=session.id,
                        tenant_id=tenant.id,
                        headers={
                            "Authorization": "Bearer " + create_access_token({"sub": str(user.id)})
                        },
                    )
                )
            await db.commit()

        # Open a real PG transaction in both services, without depending on external embeddings.
        # Keep the original retrieval path and all real request/session dependencies.
        for cls in (ChatService, AgentService):
            original = cls._retrieve_rag_context

            async def retrieve(self, *args, _original=original, **kwargs):
                await self.pg_db.execute(text("SELECT 1"))
                return await _original(self, *args, **kwargs)

            monkeypatch.setattr(cls, "_retrieve_rag_context", retrieve)

        async with serve(app) as base:
            async with http_client(base) as client:
                try:
                    yield SimpleNamespace(local=local, users=users, client=client, base=base)
                finally:
                    for case in local.cases.values():
                        case.release.set()
                    # GC is allowed only after assertions, to make failing pre-fix tests clean up.
                    gc.collect()
        errors = [r.getMessage() for r in caplog.records]
        assert not any(
            "non-checked-in" in message or "never retrieved" in message for message in errors
        )


async def resources_returned():
    await wait_until(lambda: mysql_engine.pool.checkedout() == pg_engine.pool.checkedout() == 0)


async def check_run(user, expected):
    async with MySQLAsyncSessionLocal() as db:
        run = await db.scalar(
            select(AgentRun)
            .where(AgentRun.session_id == user.session_id)
            .order_by(AgentRun.id.desc())
        )
        assert run is not None and run.status == expected
    # The terminal SSE and DB return precede the outer session guard's finally.
    # Wait for that actual cleanup signal, well before the lock's expiry; a
    # leaked lock still fails this test instead of depending on scheduling.
    async with asyncio.timeout(10):
        while (
            await redis_manager.get(f"agent:session-lock:{user.tenant_id}:{user.session_id}")
            is not None
        ):
            await asyncio.sleep(0.01)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["chat", "agent"])
@pytest.mark.parametrize("mode", ["before", "partial", "normal"])
async def test_real_disconnect_and_done_returns_resources(network, kind, mode):
    user = network.users[0]
    key, case = network.local.case(mode)
    response = await open_stream(network.client, kind, user.session_id, key, user.headers)
    async with asyncio.timeout(10):
        await case.entered.wait()
    if mode == "partial":
        await read_until(response, "token")
    elif mode == "normal":
        await read_until(response, '"done": true' if kind == "chat" else '"status": "completed"')
    await response.aclose()
    async with asyncio.timeout(10):
        await case.closed.wait()
    await resources_returned()
    assert case.requests == 1
    if kind == "agent":
        await check_run(user, "completed" if mode == "normal" else "stopped")
    if mode == "normal":
        async with MySQLAsyncSessionLocal() as db:
            assert await db.scalar(
                select(ChatMessage.id).where(
                    ChatMessage.session_id == user.session_id, ChatMessage.role == "assistant"
                )
            )
    await resources_returned()


@pytest.mark.asyncio
async def test_agent_disconnect_during_tool_execution_cancels_tool_and_releases_lock(
    network, monkeypatch
):
    user = network.users[0]
    started, closed = asyncio.Event(), asyncio.Event()

    async def blocked_calculator(args, context):
        started.set()
        try:
            await asyncio.Future()
        finally:
            closed.set()

    monkeypatch.setitem(agent_tools._TOOL_EXECUTORS, "calculator", blocked_calculator)
    key, case = network.local.case("tool")
    response = await open_stream(network.client, "agent", user.session_id, key, user.headers)
    await read_until(response, "tool_call")
    async with asyncio.timeout(10):
        await started.wait()
    await response.aclose()
    async with asyncio.timeout(10):
        await closed.wait()
        await case.closed.wait()
    await resources_returned()
    await check_run(user, "stopped")


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["chat", "agent"])
async def test_disconnect_during_database_query_rolls_back_before_dependency_exit(
    network, monkeypatch, caplog, kind
):
    entered = asyncio.Event()
    original = ChatSessionRepository.verify_owner

    async def verify(self, *args, **kwargs):
        entered.set()
        await self.db.execute(text("SELECT SLEEP(1)"))
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(ChatSessionRepository, "verify_owner", verify)
    user = network.users[0]
    key, case = network.local.case("before")
    response = await open_stream(network.client, kind, user.session_id, key, user.headers)
    await asyncio.wait_for(entered.wait(), 10)
    await response.aclose()
    await resources_returned()
    assert case.requests == 0
    errors = [record.getMessage() for record in caplog.records if record.levelno >= logging.ERROR]
    assert not errors, errors


@pytest.mark.asyncio
async def test_disconnect_during_deadline_cleanup_preserves_stopped_run(network, monkeypatch):
    cleanup_started, disconnected, release_cleanup, response_finished = (
        asyncio.Event(),
        asyncio.Event(),
        asyncio.Event(),
        asyncio.Event(),
    )
    get_run = AgentRunRepository.get_run
    listen = ClosingStreamingResponse.listen_for_disconnect
    stream_response = ClosingStreamingResponse.stream_response
    session_guard = AgentService._session_guard
    deadlines = []

    @asynccontextmanager
    async def controlled_deadline(self, *args, **kwargs):
        async with session_guard(self, *args, **kwargs) as session:
            async with asyncio.timeout(None) as deadline:
                deadlines.append(deadline)
                yield session

    async def get_run_during_cleanup(self, run_id):
        cleanup_started.set()
        await release_cleanup.wait()
        return await get_run(self, run_id)

    async def observe_disconnect(self, receive):
        await listen(self, receive)
        disconnected.set()

    async def observe_response(self, send):
        try:
            await stream_response(self, send)
        finally:
            response_finished.set()

    monkeypatch.setattr(AgentService, "_session_guard", controlled_deadline)
    monkeypatch.setattr(AgentRunRepository, "get_run", get_run_during_cleanup)
    monkeypatch.setattr(ClosingStreamingResponse, "listen_for_disconnect", observe_disconnect)
    monkeypatch.setattr(ClosingStreamingResponse, "stream_response", observe_response)
    user = network.users[0]
    key, case = network.local.case("partial")
    response = await open_stream(network.client, "agent", user.session_id, key, user.headers)
    lines = response.aiter_lines()
    try:
        # Keep the reader alive until the controlled disconnect. Abandoning a
        # temporary aiter_lines generator can close the HTTP stream during GC.
        async with asyncio.timeout(10):
            while "event: token" not in await anext(lines):
                pass
        deadlines[0].reschedule(asyncio.get_running_loop().time())
        await asyncio.wait_for(cleanup_started.wait(), 10)
        await response.aclose()
        await asyncio.wait_for(disconnected.wait(), 10)
        # Let the response owner process disconnect while terminal DB lookup waits.
        await asyncio.sleep(0)
        release_cleanup.set()
        await asyncio.wait_for(response_finished.wait(), 10)
        await resources_returned()
        await check_run(user, "stopped")
        assert case.requests == 1
        await asyncio.wait_for(case.closed.wait(), 10)
    finally:
        release_cleanup.set()
        await response.aclose()
        await lines.aclose()


@pytest.mark.asyncio
async def test_fifty_disconnects_and_ten_concurrent_users(network):
    async def request(user, kind, mode):
        key, case = network.local.case(mode)
        response = await open_stream(network.client, kind, user.session_id, key, user.headers)
        await read_until(
            response,
            "token"
            if mode == "partial"
            else ('"done": true' if kind == "chat" else '"status": "completed"'),
        )
        await response.aclose()
        async with asyncio.timeout(10):
            await case.closed.wait()
        assert case.requests == 1

    for index in range(50):
        await request(
            network.users[index % len(network.users)],
            "chat" if index % 2 == 0 else "agent",
            "partial",
        )
        await resources_returned()
    await asyncio.gather(
        *(
            request(user, "chat" if index % 2 else "agent", "partial" if index % 3 else "normal")
            for index, user in enumerate(network.users)
        )
    )
    await resources_returned()
    for kind in ("chat", "agent"):
        await request(network.users[0], kind, "normal")
    await resources_returned()


@pytest.mark.asyncio
async def test_rate_limit_middleware_disconnect_does_not_cancel_db_cleanup(
    network, monkeypatch, caplog
):
    """The production rate limiter must not cancel a streaming DB dependency at EOF."""
    import app.core.rate_limiter as rate_limit_module

    class AllowRequests:
        async def check_global_rate(self, **kwargs):
            return True, 1000

        async def check_ip_rate(self, **kwargs):
            return True, 60

    monkeypatch.setattr(rate_limit_module, "RateLimiter", AllowRequests)
    started, closed = asyncio.Event(), asyncio.Event()
    stream_app = FastAPI()

    @stream_app.get("/stream")
    async def stream(_db=Depends(get_mysql_db)):
        await _db.execute(text("SELECT 1"))

        async def events():
            try:
                started.set()
                yield b"data: ready\n\n"
                await asyncio.Future()
            finally:
                closed.set()

        return ClosingStreamingResponse(events(), media_type="text/event-stream")

    app_with_rate_limit = RateLimitMiddleware(
        stream_app,
        user_limit=30,
        ip_limit=60,
        global_limit=1000,
        window=60,
    )
    assert not isinstance(app_with_rate_limit, BaseHTTPMiddleware)
    request_sent, body_sent = False, asyncio.Event()
    response_headers = {}

    async def receive():
        nonlocal request_sent
        if not request_sent:
            request_sent = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await body_sent.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.start":
            response_headers.update(
                {key.decode(): value.decode() for key, value in message.get("headers", [])}
            )
        if message["type"] == "http.response.body" and message.get("body"):
            body_sent.set()

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/stream",
        "raw_path": b"/stream",
        "query_string": b"",
        "headers": [(b"host", b"testserver")],
        "client": ("127.0.0.1", 54321),
        "server": ("127.0.0.1", 8000),
        "root_path": "",
    }
    await asyncio.wait_for(app_with_rate_limit(scope, receive, send), 10)
    assert started.is_set()
    assert closed.is_set()
    assert response_headers["x-ratelimit-remaining"] == "60"
    assert response_headers["x-ratelimit-limit"] == "60"

    await resources_returned()
    errors = [record.getMessage() for record in caplog.records if record.levelno >= logging.ERROR]
    assert not any(
        "Exception terminating connection" in message
        or "Exception during reset" in message
        or "Cancelled during execution" in message
        for message in errors
    ), errors
