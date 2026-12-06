"""Agent P1 integration tests with a disposable local MySQL database."""

import asyncio
import json
import os
import subprocess
import sys
from contextlib import aclosing
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.redis_client import redis_manager
from app.models.agent import AgentTool
from app.models.agent_run import AgentRun, AgentToolCall
from app.models.user import User
from app.repositories.tenant_repo import TenantRepository
from app.routers.v1.agent import (
    approve_agent_tool,
    cancel_agent_run,
    export_agent_trace,
    get_agent_run,
    list_agent_approvals,
    reject_agent_tool,
    replay_agent_run,
    stream_approval_status,
    update_tool_schema,
)
from app.schemas.agent import ApprovalDecision
from app.services.agent_service import AgentService
from app.services.llm_service import LLMService
from app.utils.datetime_utils import utc_now

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def p1_database():
    url = make_url(settings.ASYNC_MYSQL_URL)
    if url.host not in {"localhost", "127.0.0.1", "::1"}:
        pytest.skip("Agent 测试需要本地 MySQL")
    name = "agent_p1_test_" + uuid4().hex[:12]
    admin = create_engine(
        url.set(drivername="mysql+pymysql", database=None), isolation_level="AUTOCOMMIT"
    )
    try:
        try:
            with admin.connect() as connection:
                connection.execute(text(f"CREATE DATABASE `{name}`"))
        except OperationalError as exc:
            if exc.orig.args[0] in {1044, 1045, 2003}:
                pytest.skip("本地 MySQL 不可用或当前账号缺少创建测试库的权限")
            raise
        try:
            target = url.set(database=name)
            env = dict(
                os.environ, ALEMBIC_DATABASE_URL=target.render_as_string(hide_password=False)
            )
            subprocess.run(
                [sys.executable, "-m", "alembic", "upgrade", "head"], check=True, env=env
            )
            yield target
        finally:
            with admin.connect() as connection:
                connection.execute(text(f"DROP DATABASE `{name}`"))
    finally:
        admin.dispose()


async def seed(db, *, role="admin"):
    user = User(username=uuid4().hex, hashed_password="test", is_admin=role == "admin")
    db.add(user)
    await db.flush()
    await TenantRepository(db).ensure_for_user(user.id)
    await db.commit()
    return user


def tool_call():
    return {"id": "calc-1", "function": {"name": "calculator", "arguments": '{"expression":"2+3"}'}}


async def model(self, messages, tools):
    assert any(tool["function"]["name"] == "calculator" for tool in tools)
    if messages[-1]["role"] == "tool":
        assert "2+3 = 5" in messages[-1]["content"]
        return {"type": "text", "content": "答案是 5"}
    return {"type": "tool_calls", "tool_calls": [tool_call()]}


async def enable_approval(db):
    tool = await AgentService(db).tool_repo.get_by_name("calculator")
    if tool is None:
        db.add(
            AgentTool(
                name="calculator",
                display_name="Calculator",
                description="Calculate",
                params_schema={},
                enabled=True,
                risk_level="high",
                allowed_roles=["admin"],
            )
        )
    await db.commit()


@pytest.mark.asyncio
async def test_rest_p1_approval_and_recorded_replay(p1_database, monkeypatch):
    if await redis_manager.get_client() is None:
        pytest.skip("Agent 测试需要 Redis")
    engine = create_async_engine(p1_database)
    async_session = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(LLMService, "chat_with_tools", model)
    try:
        async with async_session() as db:
            user = await seed(db)
            other_admin = await seed(db)
            await enable_approval(db)
            service = AgentService(db)
            response = await service.chat("input marker", user.id)
            run_id = response.run_id
            assert run_id
            run = (await get_agent_run(run_id, user, db)).data
            assert run.status == "waiting_approval"
            (approval,) = (await list_agent_approvals(run_id, user, db)).data
            with pytest.raises(HTTPException) as error:
                await get_agent_run(run_id, other_admin, db)
            assert error.value.status_code == 404

            for _ in range(2):
                decision = await approve_agent_tool(
                    run_id,
                    approval.approval_id,
                    ApprovalDecision(reason="confirmed"),
                    user,
                    db,
                    AgentService(db),
                )
                assert decision.data.status == "executed"

            status_stream = await stream_approval_status(run_id, approval.approval_id, user, db)
            async with aclosing(status_stream.body_iterator) as events:
                assert "event: approved" in await anext(events)
            trace = (await export_agent_trace(run_id, user, db)).data
            assert trace["run"]["status"] == "completed"
            assert [step["status"] for step in trace["tool_calls"]] == [
                "waiting_approval",
                "completed",
            ]
            assert len(trace["llm_turns"]) == 2
            assert "input marker" not in json.dumps(trace)
            replay = (await replay_agent_run(run_id, user, db)).data
            assert replay["mode"] == "recorded"
            assert len(replay["tool_outputs"]) == 2

            rejected_run = await AgentService(db).chat("reject this", user.id)
            (pending,) = (await list_agent_approvals(rejected_run.run_id, user, db)).data
            response = await reject_agent_tool(
                rejected_run.run_id,
                pending.approval_id,
                ApprovalDecision(reason=None),
                user,
                db,
            )
            assert response.data.status == "rejected"
            assert (await get_agent_run(rejected_run.run_id, user, db)).data.status == "failed"

            expiring_run = await AgentService(db).chat("expire this", user.id)
            (pending,) = (await list_agent_approvals(expiring_run.run_id, user, db)).data
            pending.expires_at = utc_now() - timedelta(seconds=1)
            await db.commit()
            assert (
                await get_agent_run(expiring_run.run_id, user, db)
            ).data.failure_type == "timeout_error"
            assert (await list_agent_approvals(expiring_run.run_id, user, db)).data[
                0
            ].status == "expired"

            tool = await service.tool_repo.get_by_name("calculator")
            schema = {"type": "object", "properties": {"expression": {"type": "string"}}}
            updated = (await update_tool_schema(tool.id, schema, user, service)).data
            assert updated.schema_version == 2
            assert updated.schema_history[0]["schema_version"] == 1
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_sse_p1_pause_and_live_cancel(p1_database, monkeypatch):
    if await redis_manager.get_client() is None:
        pytest.skip("Agent 测试需要 Redis")
    engine = create_async_engine(p1_database)
    async_session = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with async_session() as db:
            user = await seed(db)
            await enable_approval(db)

            async def tool_stream(self, messages, tools, model=None):
                yield "tool_calls", [tool_call()]

            monkeypatch.setattr(LLMService, "chat_with_tools_stream", tool_stream)
            events = [
                event async for event in AgentService(db).chat_stream("approve this", user.id)
            ]
            approval_event = next(
                event for event in events if event.startswith("event: approval_required")
            )
            pending = json.loads(approval_event.splitlines()[1].removeprefix("data: "))
            assert pending["run_id"] and pending["approval_id"]
            tool_result = json.loads(
                next(event for event in events if event.startswith("event: tool_result"))
                .splitlines()[1]
                .removeprefix("data: ")
            )
            assert tool_result["tool_call_id"] == tool_call()["id"]
            assert tool_result["status"] == "waiting_approval"
            assert tool_result["error_type"] == "approval_required"
            recorded = await db.scalar(
                select(AgentToolCall).where(AgentToolCall.run_id == pending["run_id"])
            )
            assert recorded.status == "waiting_approval"
            assert '"status": "waiting_approval"' in events[-1]
            assert (await cancel_agent_run(pending["run_id"], user, db)).data.status == "cancelled"
            (approval,) = (await list_agent_approvals(pending["run_id"], user, db)).data
            assert approval.status == "cancelled"

            model_started = asyncio.Event()
            model_stopped = asyncio.Event()
            run_published = asyncio.Future()

            async def blocked_stream(self, messages, tools, model=None):
                try:
                    model_started.set()
                    await asyncio.Future()
                    yield "token", "unexpected"
                finally:
                    model_stopped.set()

            monkeypatch.setattr(LLMService, "chat_with_tools_stream", blocked_stream)

            async def collect():
                async with (
                    async_session() as stream_db,
                    aclosing(AgentService(stream_db).chat_stream("cancel this", user.id)) as stream,
                ):
                    collected = []
                    async for event in stream:
                        collected.append(event)
                        if event.startswith("event: run"):
                            run_published.set_result(
                                json.loads(event.splitlines()[1][6:])["run_id"]
                            )
                    return collected

            task = asyncio.create_task(collect())
            try:
                async with asyncio.timeout(10):
                    run_id = await run_published
                    await model_started.wait()
                    async with async_session() as cancel_db:
                        await cancel_agent_run(run_id, user, cancel_db)
                    events = await task
                assert model_stopped.is_set()
                assert '"status": "cancelled"' in events[-1]
                async with async_session() as read_db:
                    assert (await get_agent_run(run_id, user, read_db)).data.status == "cancelled"
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("expression,error_type", [("1/0", "invalid_arguments"), ("2+3", None)])
async def test_s0_tool_status_is_persisted_independently_of_run_status(
    p1_database, monkeypatch, expression, error_type
):
    from app.services.chat_service import ChatService

    engine = create_async_engine(p1_database)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with sessions() as db:
            user = await seed(db)
            await enable_approval(db)
            service = AgentService(db)
            await service._ensure_tools_synced()
            calculator = await service.tool_repo.get_by_name("calculator")
            previous_policy = calculator.risk_level, calculator.requires_confirmation
            try:
                calculator.risk_level = "low"
                calculator.requires_confirmation = False
                await db.commit()
                # A request snapshots its policy once; a changed policy needs a new request.
                service = AgentService(db)

                async def stream(self, messages, tools, model=None):
                    if messages[-1]["role"] == "tool":
                        yield "token", "请提供有效的表达式。" if error_type else "答案是 5。"
                    else:
                        yield (
                            "tool_calls",
                            [
                                {
                                    "id": "s0-calc",
                                    "function": {
                                        "name": "calculator",
                                        "arguments": json.dumps({"expression": expression}),
                                    },
                                }
                            ],
                        )

                monkeypatch.setattr(LLMService, "chat_with_tools_stream", stream)
                events = [event async for event in service.chat_stream("S0 status test", user.id)]
                run_event = next(event for event in events if event.startswith("event: run"))
                run_id = json.loads(run_event.splitlines()[1].removeprefix("data: "))["run_id"]
                tool = await db.scalar(select(AgentToolCall).where(AgentToolCall.run_id == run_id))
                run = await db.scalar(select(AgentRun).where(AgentRun.run_id == run_id))
                # Recoverable tool failure may still produce a completed overall answer.
                assert tool.status == ("failed" if error_type else "completed")
                assert tool.error_type == error_type and tool.tool_call_id == "s0-calc"
                assert run.status == "completed" and run.failure_type is None
                history = await ChatService(db).get_session_detail(run.session_id, user.id)
                assert history.messages[-1].extra_meta["tool_calls"][0]["status"] == tool.status
            finally:
                calculator.risk_level, calculator.requires_confirmation = previous_policy
                await db.commit()
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_p2_approval_requeues_and_completes_same_run(p1_database, monkeypatch):
    from cryptography.fernet import Fernet

    from app.database import session
    from app.repositories.agent_run_repo import AgentRunRepository

    engine = create_async_engine(p1_database)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(session, "MySQLAsyncSessionLocal", sessions)
    monkeypatch.setattr(settings, "AGENT_CHECKPOINT_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(LLMService, "chat_with_tools", model)
    try:
        async with sessions() as db:
            user = await seed(db)
            await enable_approval(db)
            submitted = await AgentService(db).submit_task("请算 2+3", user.id)
            repo = AgentRunRepository(db)
            claimed = await repo.claim_task("worker-a", 60)
            assert claimed and claimed.run_id == submitted.run_id
            await db.commit()
            await AgentService(db).run_task(
                claimed.run_id, lease_owner="worker-a", lease_version=claimed.lease_version
            )
            assert claimed.status == "waiting_approval"
            (approval,) = await repo.list_approvals(claimed.run_id)
            await AgentService(db).resume_approval(claimed, approval, user.id, "confirmed")
            assert claimed.status == "pending"
            resumed = await repo.claim_task("worker-b", 60)
            assert resumed and resumed.run_id == submitted.run_id
            await db.commit()
            await AgentService(db).run_task(
                resumed.run_id, lease_owner="worker-b", lease_version=resumed.lease_version
            )
            assert resumed.status == "completed"
            assert approval.status == "executed"
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_p2_recovery_reuses_mysql_checkpoint_after_tool(p1_database, monkeypatch):
    from cryptography.fernet import Fernet

    from app.agent import tools
    from app.database import session
    from app.repositories.agent_run_repo import AgentRunRepository

    engine = create_async_engine(p1_database)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(session, "MySQLAsyncSessionLocal", sessions)
    monkeypatch.setattr(settings, "AGENT_CHECKPOINT_ENCRYPTION_KEY", Fernet.generate_key().decode())
    calls = 0
    interrupted = False
    implementation = tools._TOOL_EXECUTORS["calculator"]

    async def count(args, context):
        nonlocal calls
        calls += 1
        return await implementation(args, context)

    async def flaky(self, messages, definitions):
        nonlocal interrupted
        if messages[-1]["role"] == "tool" and not interrupted:
            interrupted = True
            raise InterruptedError("node interrupted")
        return await model(self, messages, definitions)

    monkeypatch.setitem(tools._TOOL_EXECUTORS, "calculator", count)
    monkeypatch.setattr(LLMService, "chat_with_tools", flaky)
    try:
        async with sessions() as db:
            user = await seed(db)
            tool = await AgentService(db).tool_repo.get_by_name("calculator")
            if tool:
                tool.risk_level = "low"
                await db.commit()
            submitted = await AgentService(db).submit_task("请算 2+3", user.id)
            repo = AgentRunRepository(db)
            first = await repo.claim_task("worker-a", 60)
            assert first and first.run_id == submitted.run_id
            await db.commit()
            with pytest.raises(InterruptedError):
                await AgentService(db).run_task(
                    first.run_id, lease_owner="worker-a", lease_version=first.lease_version
                )
            first.lease_expires_at = utc_now() - timedelta(seconds=1)
            await db.commit()
            resumed = await repo.claim_task("worker-b", 60)
            assert resumed and resumed.run_id == submitted.run_id
            await db.commit()
            await AgentService(db).run_task(
                resumed.run_id, lease_owner="worker-b", lease_version=resumed.lease_version
            )
            assert resumed.status == "completed"
            assert calls == 1
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_p2_worker_renews_and_cancels_task(p1_database, monkeypatch):
    from cryptography.fernet import Fernet

    from app.database import session
    from app.routers.v1.agent import cancel_agent_task, get_agent_task
    from app.services import agent_task_worker

    engine = create_async_engine(p1_database)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(session, "MySQLAsyncSessionLocal", sessions)
    monkeypatch.setattr(agent_task_worker, "MySQLAsyncSessionLocal", sessions)
    monkeypatch.setattr(settings, "AGENT_CHECKPOINT_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(settings, "AGENT_TASK_WORKER_CONCURRENCY", 1)
    monkeypatch.setattr(settings, "AGENT_TASK_LEASE_RENEW_SECONDS", 1)
    started = asyncio.Event()

    async def delayed_model(self, messages, definitions):
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(LLMService, "chat_with_tools", delayed_model)
    worker = agent_task_worker.AgentTaskWorker()
    try:
        async with sessions() as db:
            user = await seed(db)
            run = await AgentService(db).submit_task("可取消的测试任务", user.id)
        worker_task = asyncio.create_task(worker.run())
        try:
            async with asyncio.timeout(20):
                await started.wait()
                async with sessions() as db:
                    assert (await get_agent_task(run.run_id, user, db)).data.status == "running"
                    await cancel_agent_task(run.run_id, user, db)
                await worker.stop()
                await worker_task
            async with sessions() as db:
                assert (await get_agent_task(run.run_id, user, db)).data.status == "cancelled"
        finally:
            await worker.stop()
            if not worker_task.done():
                worker_task.cancel()
            await asyncio.gather(worker_task, return_exceptions=True)
    finally:
        await engine.dispose()


def test_p2_mysql_migration_roundtrip(p1_database):
    env = dict(os.environ, ALEMBIC_DATABASE_URL=p1_database.render_as_string(hide_password=False))
    subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "g1a2b3c4d5e6"], check=True, env=env
    )
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True, env=env)


def test_p2_checkpoint_survives_process_exit(p1_database):
    from cryptography.fernet import Fernet

    program = r"""
import asyncio
import os
from datetime import timedelta
from unittest.mock import patch

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agent import tools
from app.agent.checkpoint import MySQLCheckpointSaver, checkpoint_cipher
from app.agent.graph import run_agent
from app.models.agent_run import AgentRun
from app.services.llm_service import LLMService
from app.utils.datetime_utils import utc_now


async def main():
    engine = create_async_engine(os.environ["P2_TEST_DATABASE"])
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    mode = os.environ["P2_TEST_PROCESS"]
    run_id = os.environ["P2_TEST_RUN_ID"]
    try:
        async with sessions.begin() as db:
            if mode == "original":
                db.add(AgentRun(
                    run_id=run_id, task_type="long", status="running",
                    lease_owner=mode, lease_version=1,
                    lease_expires_at=utc_now() + timedelta(minutes=5),
                ))
            else:
                from sqlalchemy import select
                run = await db.scalar(select(AgentRun).where(AgentRun.run_id == run_id))
                assert run is not None
                run.lease_owner = mode
                run.lease_version = 2
                run.lease_expires_at = utc_now() + timedelta(minutes=5)

        async def model(self, messages, definitions):
            if messages[-1]["role"] == "tool":
                if mode == "original":
                    os._exit(17)
                assert "2+3 = 5" in messages[-1]["content"]
                return {"type": "text", "content": "5"}
            assert mode == "original", "the completed planning node ran again"
            return {"type": "tool_calls", "tool_calls": [{
                "id": "calc", "function": {"name": "calculator", "arguments": '{"expression":"2+3"}'}
            }]}

        async def never_execute(arguments, context):
            raise AssertionError("the completed tool ran again")

        saver = MySQLCheckpointSaver(
            sessions, checkpoint_cipher(), run_id=run_id, lease_owner=mode,
            lease_version=1 if mode == "original" else 2,
        )
        with patch.object(LLMService, "chat_with_tools", model):
            if mode == "replacement":
                tools._TOOL_EXECUTORS["calculator"] = never_execute
            result = await run_agent(
                [{"role": "user", "content": "2+3"}], checkpointer=saver, run_id=run_id,
            )
            assert mode == "replacement" and result["status"] == "completed" and result["result"] == "5"
    finally:
        await engine.dispose()

asyncio.run(main())
"""
    env = dict(
        os.environ,
        P2_TEST_DATABASE=p1_database.render_as_string(hide_password=False),
        P2_TEST_RUN_ID=uuid4().hex,
        AGENT_CHECKPOINT_ENCRYPTION_KEY=Fernet.generate_key().decode(),
    )
    original = subprocess.run(
        [sys.executable, "-c", program],
        env=env | {"P2_TEST_PROCESS": "original"},
        timeout=120,
    )
    assert original.returncode == 17
    subprocess.run(
        [sys.executable, "-c", program],
        env=env | {"P2_TEST_PROCESS": "replacement"},
        timeout=120,
        check=True,
    )
