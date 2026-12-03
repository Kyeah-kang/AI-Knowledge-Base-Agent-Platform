from datetime import timedelta
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.checkpoint import LostTaskLease, MySQLCheckpointSaver, checkpoint_cipher
from app.core.config import settings
from app.core.redis_client import redis_manager
from app.database.session import MySQLAsyncSessionLocal
from app.models.agent_run import AgentCheckpoint
from app.models.user import User
from app.repositories.agent_run_repo import AgentRunRepository
from app.repositories.tenant_repo import TenantRepository
from app.services.agent_service import AgentService
from app.services.llm_service import LLMService
from app.utils.datetime_utils import utc_now

pytestmark = pytest.mark.integration


async def _seed(db: AsyncSession) -> User:
    user = User(
        username=f"p2-{uuid4().hex}",
        hashed_password="test",
        is_admin=True,
    )
    db.add(user)
    await db.flush()
    await TenantRepository(db).ensure_for_user(user.id)
    await db.commit()
    return user


@pytest.mark.asyncio
async def test_durable_task_claim_checkpoint_and_completion(monkeypatch):
    if await redis_manager.get_client() is None:
        pytest.skip("Redis 不可用")
    monkeypatch.setattr(settings, "AGENT_CHECKPOINT_ENCRYPTION_KEY", Fernet.generate_key().decode())

    async def text_answer(self, messages, tools):
        return {"type": "text", "content": "长任务已完成"}

    monkeypatch.setattr(LLMService, "chat_with_tools", text_answer)

    async with MySQLAsyncSessionLocal() as db:
        user = await _seed(db)
        service = AgentService(db)
        run = await service.submit_task(
            content="执行一个可恢复的长任务",
            user_id=user.id,
        )
        repository = AgentRunRepository(db)
        claimed = await repository.get_task(run.run_id, lock=True)
        claimed.status = "running"
        claimed.lease_owner = "p2-test-worker"
        claimed.lease_version += 1
        claimed.lease_expires_at = utc_now() + timedelta(seconds=settings.AGENT_TASK_LEASE_SECONDS)
        claimed.worker_attempts += 1
        await db.flush()
        assert claimed is not None
        await db.commit()
        await service.run_task(
            claimed.run_id,
            lease_owner="p2-test-worker",
            lease_version=claimed.lease_version,
        )
        await db.commit()
        result = await repository.get_task(run.run_id)
        assert result is not None
        assert result.status == "completed"
        assert result.result_summary
        checkpoints = await db.execute(
            select(AgentCheckpoint).where(AgentCheckpoint.thread_id == run.run_id)
        )
        assert checkpoints.scalars().first() is not None


@pytest.mark.asyncio
async def test_task_cancel_is_idempotent(monkeypatch):
    if await redis_manager.get_client() is None:
        pytest.skip("Redis 不可用")
    monkeypatch.setattr(settings, "AGENT_CHECKPOINT_ENCRYPTION_KEY", Fernet.generate_key().decode())
    async with MySQLAsyncSessionLocal() as db:
        user = await _seed(db)
        service = AgentService(db)
        run = await service.submit_task(content="取消任务", user_id=user.id)
        repository = AgentRunRepository(db)
        cancelled = await repository.request_task_cancel(run.run_id)
        await db.commit()
        assert cancelled is not None
        assert cancelled.status == "cancelled"
        again = await repository.request_task_cancel(run.run_id)
        assert again is not None
        assert again.status == "cancelled"


@pytest.mark.asyncio
async def test_checkpoint_update_filter_before_delete_and_lost_lease(monkeypatch):
    if await redis_manager.get_client() is None:
        pytest.skip("Redis 不可用")
    monkeypatch.setattr(settings, "AGENT_CHECKPOINT_ENCRYPTION_KEY", Fernet.generate_key().decode())
    async with MySQLAsyncSessionLocal() as db:
        user = await _seed(db)
        service = AgentService(db)
        run = await service.submit_task(content="检查点测试", user_id=user.id)
        repository = AgentRunRepository(db)
        claimed = await repository.get_task(run.run_id, lock=True)
        claimed.status = "running"
        claimed.lease_owner = "checkpoint-worker"
        claimed.lease_version += 1
        claimed.lease_expires_at = utc_now() + timedelta(seconds=60)
        claimed.worker_attempts += 1
        await db.flush()
        await db.commit()
        assert claimed is not None
        saver = MySQLCheckpointSaver(
            MySQLAsyncSessionLocal,
            checkpoint_cipher(),
            run_id=run.run_id,
            lease_owner="checkpoint-worker",
            lease_version=claimed.lease_version,
        )
        config = {"configurable": {"thread_id": run.run_id}}
        first = {
            "v": 4,
            "id": "cp-a",
            "ts": "2026-11-30T00:00:00Z",
            "channel_values": {"messages": [], "trace_callback": lambda: None},
            "channel_versions": {},
            "versions_seen": {},
            "pending_sends": [],
        }
        stored = await saver.aput(config, first, {"source": "input", "step": 0}, {})
        await saver.aput_writes(stored, [("messages", {"version": 1})], "task", "node")
        await saver.aput_writes(stored, [("messages", {"version": 2})], "task", "node")
        loaded = await saver.aget_tuple(stored)
        assert loaded is not None
        assert loaded.pending_writes == [("task", "messages", {"version": 1})]
        listed = [row async for row in saver.alist(config, filter={"source": "input"})]
        assert listed
        before = [row async for row in saver.alist(config, before=stored, limit=1)]
        assert before == []
        await saver.adelete_thread(run.run_id)
        assert await saver.aget_tuple(stored) is None

        invalid = MySQLCheckpointSaver(
            MySQLAsyncSessionLocal,
            checkpoint_cipher(),
            run_id=run.run_id,
            lease_owner="wrong",
            lease_version=999,
        )
        with pytest.raises(LostTaskLease):
            await invalid.aput(config, first, {"source": "invalid"}, {})
