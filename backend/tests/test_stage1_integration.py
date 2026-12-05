"""Stage 1 API and Agent acceptance using isolated databases and model fixtures."""

from datetime import timedelta
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from cryptography.fernet import Fernet
from sqlalchemy import func, select

from app.core.config import settings
from app.database.session import MySQLAsyncSessionLocal
from app.main import app
from app.models.agent import AgentTool
from app.models.chat import ChatMessage, ChatSession
from app.models.feedback import Feedback
from app.models.user import User
from app.repositories.agent_run_repo import AgentRunRepository
from app.repositories.tenant_repo import TenantRepository
from app.routers.v1 import get_current_user
from app.services.agent_service import AgentService
from app.services.agent_task_worker import AgentTaskWorker
from app.services.llm_service import LLMService
from app.utils.datetime_utils import utc_now

pytestmark = pytest.mark.integration


@pytest_asyncio.fixture
async def agent_context(monkeypatch):
    monkeypatch.setattr(settings, "LLM_ALLOWED_MODELS", ["model-a", "model-b"])
    monkeypatch.setattr(settings, "AGENT_CHECKPOINT_ENCRYPTION_KEY", Fernet.generate_key().decode())
    async with MySQLAsyncSessionLocal() as db:
        user = User(username=f"s1-agent-{uuid4().hex}", hashed_password="fixture")
        db.add(user)
        await db.flush()
        await TenantRepository(db).ensure_for_user(user.id)
        session = ChatSession(user_id=user.id, title="stage1", model_name="model-a")
        db.add(session)
        await db.commit()
        yield db, user, session


@pytest.mark.asyncio
async def test_request_and_session_model_precedence_for_nonstream_and_stream(
    agent_context, monkeypatch
):
    db, user, session = agent_context
    seen = []

    async def reply(self, messages, tools):
        seen.append(self.model)
        return {"type": "text", "content": self.model}

    async def stream(self, messages, tools, model=None):
        seen.append(model)
        yield "token", model

    monkeypatch.setattr(LLMService, "chat_with_tools", reply)
    monkeypatch.setattr(LLMService, "chat_with_tools_stream", stream)
    assert (
        await AgentService(db).chat("first", user.id, session.id, model_name="model-b")
    ).reply == "model-b"
    events = [event async for event in AgentService(db).chat_stream("second", user.id, session.id)]
    assert any('"token": "model-a"' in event for event in events)
    assert seen == ["model-b", "model-a"]


async def claim_run(db, run):
    run.status = "running"
    run.lease_owner = f"fixture-{uuid4().hex}"
    run.lease_version += 1
    run.lease_expires_at = utc_now() + timedelta(seconds=60)
    await db.commit()


@pytest.mark.asyncio
async def test_long_task_freezes_model_when_session_changes(agent_context, monkeypatch):
    db, user, session = agent_context

    async def reply(self, messages, tools):
        return {"type": "text", "content": self.model}

    monkeypatch.setattr(LLMService, "chat_with_tools", reply)
    run = await AgentService(db).submit_task("task", user.id, session.id)
    assert run.model_name == "model-a"
    session.model_name = "model-b"
    await claim_run(db, run)
    await AgentService(db).run_task(
        run.run_id, lease_owner=run.lease_owner, lease_version=run.lease_version
    )
    assert run.status == "completed"
    answer = await db.scalar(
        select(ChatMessage.content).where(
            ChatMessage.session_id == session.id, ChatMessage.role == "assistant"
        )
    )
    assert answer == "model-a"


@pytest.mark.asyncio
async def test_worker_fails_when_frozen_model_is_revoked(agent_context, monkeypatch):
    db, user, session = agent_context
    calls = []

    async def reply(*args):
        calls.append(True)
        return {"type": "text", "content": "unexpected"}

    monkeypatch.setattr(LLMService, "chat_with_tools", reply)
    run = await AgentService(db).submit_task("task", user.id, session.id)
    await claim_run(db, run)
    monkeypatch.setattr(settings, "LLM_ALLOWED_MODELS", ["model-b"])
    await AgentTaskWorker()._execute(run.run_id, run.lease_owner, run.lease_version)
    await db.refresh(run)
    assert run.status == "failed"
    assert calls == []


@pytest.mark.asyncio
async def test_approval_resume_keeps_primary_model(agent_context, monkeypatch):
    db, user, session = agent_context
    alias = f"stage1_calc_{uuid4().hex[:8]}"
    db.add(
        AgentTool(
            name=alias,
            display_name="fixture",
            description="fixture",
            executor_name="calculator",
            requires_confirmation=True,
            params_schema={
                "type": "object",
                "properties": {"expression": {"type": "string"}},
                "required": ["expression"],
            },
            schema_version=2,
        )
    )
    await db.commit()
    seen = []

    async def model(self, messages, definitions):
        seen.append(self.model)
        if messages[-1]["role"] == "tool":
            return {"type": "text", "content": "5"}
        return {
            "type": "tool_calls",
            "tool_calls": [
                {
                    "id": "fixture-call",
                    "function": {"name": alias, "arguments": '{"expression":"2+3"}'},
                }
            ],
        }

    monkeypatch.setattr(LLMService, "chat_with_tools", model)
    outcome = await AgentService(db).chat("calc", user.id, session.id, model_name="model-b")
    repo = AgentRunRepository(db)
    run = await repo.get_run(outcome.run_id)
    assert run.status == "waiting_approval"
    (approval,) = await repo.list_approvals(run.run_id)
    await AgentService(db).resume_approval(run, approval, user.id, "fixture approval")
    assert run.status == "completed"
    assert seen == ["model-b", "model-b"]


@pytest.mark.asyncio
async def test_feedback_api_ownership_and_mismatch_leave_no_rows(agent_context):
    db, user, first = agent_context
    second = ChatSession(user_id=user.id, title="other own session", model_name="model-a")
    foreign = User(username=f"s1-foreign-{uuid4().hex}", hashed_password="fixture")
    db.add_all([second, foreign])
    await db.flush()
    other = ChatSession(user_id=foreign.id, title="foreign session", model_name="model-a")
    db.add(other)
    await db.flush()
    message = ChatMessage(session_id=first.id, role="assistant", content="fixture")
    db.add(message)
    await db.commit()
    user.is_admin = True  # Admins do not bypass personal feedback ownership.
    await db.commit()
    overrides = dict(app.dependency_overrides)
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            invalid = await client.post(
                "/api/v1/feedbacks", json={"rating": 5, "session_id": other.id}
            )
            mismatch = await client.post(
                "/api/v1/feedbacks",
                json={"rating": 5, "session_id": second.id, "message_id": message.id},
            )
            assert invalid.status_code == 404
            assert mismatch.status_code == 422
            assert (
                await db.scalar(select(func.count(Feedback.id)).where(Feedback.user_id == user.id))
                == 0
            )
            valid = await client.post(
                "/api/v1/feedbacks", json={"rating": 5, "message_id": message.id}
            )
            assert valid.status_code == 200
            assert valid.json()["message_id"] == message.id
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(overrides)
