"""DC integration: real TCP, real auth/DB, local OpenAI-compatible upstream."""

import asyncio
import gc
import logging
from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
from dc_http_support import LocalModel, http_client, open_stream, read_until, serve, wait_until
from sqlalchemy import select, text

from app.agent import tools as agent_tools
from app.core.config import settings
from app.core.redis_client import redis_manager
from app.core.security import create_access_token
from app.database.session import MySQLAsyncSessionLocal, mysql_engine, pg_engine
from app.main import app
from app.models.agent_run import AgentRun
from app.models.chat import ChatMessage, ChatSession
from app.models.user import User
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
    assert await redis_manager.get(f"agent:session-lock:{user.tenant_id}:{user.session_id}") is None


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
