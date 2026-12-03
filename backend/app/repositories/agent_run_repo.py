from datetime import datetime, timedelta

from sqlalchemy import and_, case, delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.agent_run import (
    AgentApproval,
    AgentCheckpoint,
    AgentCheckpointWrite,
    AgentRun,
    AgentToolCall,
)
from app.utils.datetime_utils import utc_now


class AgentRunRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_run(self, **kwargs) -> AgentRun:
        run = AgentRun(**kwargs)
        self.db.add(run)
        await self.db.flush()
        return run

    async def get_run(self, run_id: str) -> AgentRun | None:
        return await self.db.scalar(
            select(AgentRun)
            .where(AgentRun.run_id == run_id)
            .execution_options(populate_existing=True)
        )

    async def get_task(self, run_id: str, *, lock: bool = False) -> AgentRun | None:
        query = (
            select(AgentRun)
            .where(AgentRun.run_id == run_id, AgentRun.task_type == "long")
            .execution_options(populate_existing=True)
        )
        if lock:
            query = query.with_for_update()
        return await self.db.scalar(query)

    async def claim_task(self, owner: str, lease_seconds: int) -> AgentRun | None:
        now = utc_now()
        async with self.db.begin_nested():
            run = await self.db.scalar(
                select(AgentRun)
                .where(
                    AgentRun.task_type == "long",
                    AgentRun.expires_at > now,
                    or_(
                        AgentRun.status == "pending",
                        and_(AgentRun.status == "running", AgentRun.lease_expires_at <= now),
                    ),
                )
                .order_by(AgentRun.started_at.asc(), AgentRun.id.asc())
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if run is None:
                return None
            run.status = "running"
            run.lease_owner = owner
            run.lease_expires_at = now + timedelta(seconds=lease_seconds)
            run.lease_version += 1
            run.worker_attempts += 1
            await self.db.flush()
            return run

    async def renew_task_lease(
        self, run_id: str, owner: str, version: int, lease_seconds: int
    ) -> bool:
        now = utc_now()
        result = await self.db.execute(
            update(AgentRun)
            .where(
                AgentRun.run_id == run_id,
                AgentRun.lease_owner == owner,
                AgentRun.lease_version == version,
                AgentRun.status == "running",
                AgentRun.cancel_requested_at.is_(None),
                AgentRun.lease_expires_at > now,
                AgentRun.expires_at > now,
            )
            .values(lease_expires_at=now + timedelta(seconds=lease_seconds))
        )
        await self.db.flush()
        return getattr(result, "rowcount", 0) == 1

    async def release_task_lease(self, run_id: str, owner: str, version: int) -> None:
        await self.db.execute(
            update(AgentRun)
            .where(
                AgentRun.run_id == run_id,
                AgentRun.lease_owner == owner,
                AgentRun.lease_version == version,
            )
            .values(
                lease_owner=None,
                lease_expires_at=case(
                    (AgentRun.status == "running", utc_now()),
                    else_=None,
                ),
            )
        )
        await self.db.flush()

    async def request_task_cancel(self, run_id: str) -> AgentRun | None:
        now = utc_now()
        run = await self.get_task(run_id, lock=True)
        if run is None:
            return None
        if run.status in {"pending", "waiting_approval"}:
            run.status = "cancelled"
            run.finished_at = now
            run.cancel_requested_at = now
            run.task_payload = None
            run.resume_payload = None
        elif run.status == "running":
            run.cancel_requested_at = now
        await self.db.flush()
        return run

    async def expire_tasks(self, now: datetime) -> list[str]:
        runs = await self.db.scalars(
            select(AgentRun)
            .where(
                AgentRun.task_type == "long",
                AgentRun.status.in_(["pending", "running", "waiting_approval"]),
                AgentRun.expires_at <= now,
            )
            .order_by(AgentRun.expires_at.asc())
            .limit(100)
            .with_for_update(skip_locked=True)
        )
        expired = []
        for run in runs:
            run.status = "failed"
            run.failure_type = "timeout_error"
            run.finished_at = now
            run.task_payload = None
            run.resume_payload = None
            run.lease_owner = None
            run.lease_expires_at = None
            expired.append(run.run_id)
        await self.db.flush()
        return expired

    async def prune_checkpoints(self, finished_before: datetime, limit: int = 500) -> int:
        run_ids = list(
            await self.db.scalars(
                select(AgentRun.run_id)
                .where(AgentRun.task_type == "long", AgentRun.finished_at <= finished_before)
                .limit(limit)
            )
        )
        if not run_ids:
            return 0
        await self.db.execute(
            delete(AgentCheckpointWrite).where(AgentCheckpointWrite.thread_id.in_(run_ids))
        )
        result = await self.db.execute(
            delete(AgentCheckpoint).where(AgentCheckpoint.thread_id.in_(run_ids))
        )
        await self.db.flush()
        return getattr(result, "rowcount", 0) or 0

    async def update_run(self, run: AgentRun, **values) -> AgentRun:
        for key, value in values.items():
            setattr(run, key, value)
        await self.db.flush()
        return run

    async def has_execution(self, execution_id: str) -> bool:
        return (
            await self.db.scalar(
                select(AgentToolCall.id).where(AgentToolCall.idempotency_key == execution_id)
            )
        ) is not None

    async def create_tool_call(self, **kwargs) -> AgentToolCall:
        call = AgentToolCall(**kwargs)
        self.db.add(call)
        await self.db.flush()
        return call

    async def list_tool_calls(self, run_id: str) -> list[AgentToolCall]:
        result = await self.db.execute(
            select(AgentToolCall)
            .where(AgentToolCall.run_id == run_id)
            .order_by(AgentToolCall.sequence_no.asc(), AgentToolCall.id.asc())
        )
        return list(result.scalars().all())

    async def create_approval(self, **kwargs) -> AgentApproval:
        approval = AgentApproval(**kwargs)
        self.db.add(approval)
        await self.db.flush()
        return approval

    async def get_approval(self, approval_id: str, *, lock: bool = False) -> AgentApproval | None:
        query = (
            select(AgentApproval)
            .where(AgentApproval.approval_id == approval_id)
            .execution_options(populate_existing=True)
        )
        if lock:
            query = query.with_for_update()
        return await self.db.scalar(query)

    async def list_approvals(self, run_id: str) -> list[AgentApproval]:
        result = await self.db.execute(
            select(AgentApproval)
            .where(AgentApproval.run_id == run_id)
            .order_by(AgentApproval.id.asc())
        )
        return list(result.scalars().all())
