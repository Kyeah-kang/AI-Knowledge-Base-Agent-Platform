"""Bounded MySQL lease worker for durable Agent tasks."""

import asyncio
import logging
import secrets
import time
from datetime import timedelta

from sqlalchemy import select

from app.agent.checkpoint import LostTaskLease
from app.core.config import settings
from app.database.session import MySQLAsyncSessionLocal, PostgreSQLAsyncSessionLocal
from app.models.agent_run import AgentRun
from app.repositories.agent_run_repo import AgentRunRepository
from app.services.agent_run_service import AgentRunService
from app.services.agent_service import AgentService
from app.utils.datetime_utils import utc_now

logger = logging.getLogger(__name__)


class AgentTaskWorker:
    def __init__(self) -> None:
        self.stop_event = asyncio.Event()
        count = max(1, settings.AGENT_TASK_WORKER_CONCURRENCY)
        self.worker_ids = [secrets.token_urlsafe(12) for _ in range(count)]

    async def run(self) -> None:
        if not settings.AGENT_TASK_WORKER_ENABLED or not settings.AGENT_CHECKPOINT_ENCRYPTION_KEY:
            return
        async with asyncio.TaskGroup() as group:
            for worker_id in self.worker_ids:
                group.create_task(self._worker(worker_id))

    async def stop(self) -> None:
        self.stop_event.set()

    async def _worker(self, owner: str) -> None:
        next_cleanup = 0.0
        while not self.stop_event.is_set():
            try:
                async with MySQLAsyncSessionLocal() as db:
                    repository = AgentRunRepository(db)
                    if time.monotonic() >= next_cleanup:
                        await repository.expire_tasks(utc_now())
                        await repository.prune_checkpoints(
                            utc_now() - timedelta(days=settings.AGENT_TASK_RETENTION_DAYS)
                        )
                        next_cleanup = time.monotonic() + 60
                    run = await repository.claim_task(owner, settings.AGENT_TASK_LEASE_SECONDS)
                    await db.commit()
                if run is not None:
                    await self._execute(run.run_id, owner, run.lease_version)
            except Exception as exc:
                logger.warning("Agent worker unavailable error=%s", type(exc).__name__)
            try:
                await asyncio.wait_for(self.stop_event.wait(), timeout=0.5)
            except TimeoutError:
                pass

    async def _execute(self, run_id: str, owner: str, version: int) -> None:
        async def work() -> None:
            async with MySQLAsyncSessionLocal() as db, PostgreSQLAsyncSessionLocal() as pg:
                await AgentService(db, pg).run_task(
                    run_id, lease_owner=owner, lease_version=version
                )

        execution = asyncio.create_task(work())
        heartbeat = asyncio.create_task(self._renew(run_id, owner, version))
        try:
            await asyncio.wait((execution, heartbeat), return_when=asyncio.FIRST_COMPLETED)
            if heartbeat.done() and not execution.done():
                execution.cancel()
                await asyncio.gather(execution, return_exceptions=True)
                await self._finish_interrupted(run_id, owner, version, None)
            else:
                await execution
        except Exception as exc:
            logger.warning("Agent task interrupted run_id=%s error=%s", run_id, type(exc).__name__)
            await self._finish_interrupted(run_id, owner, version, exc)
        finally:
            for task in (heartbeat, execution):
                if not task.done():
                    task.cancel()
            await asyncio.gather(heartbeat, execution, return_exceptions=True)
            async with MySQLAsyncSessionLocal() as db:
                await AgentRunRepository(db).release_task_lease(run_id, owner, version)
                await db.commit()

    @staticmethod
    async def _finish_interrupted(
        run_id: str, owner: str, version: int, error: Exception | None
    ) -> None:
        async with MySQLAsyncSessionLocal() as db:
            run = await db.scalar(
                select(AgentRun).where(AgentRun.run_id == run_id).with_for_update()
            )
            if (
                run is None
                or run.lease_owner != owner
                or run.lease_version != version
                or run.status != "running"
            ):
                return
            if run.cancel_requested_at is not None:
                status, failure = "cancelled", "cancelled"
            elif run.expires_at is not None and run.expires_at <= utc_now():
                status, failure = "failed", "task_expired"
            elif (
                error is None
                or isinstance(error, LostTaskLease)
                or getattr(error, "code", None) in {409, 503}
            ):
                run.status = "pending"
                await db.commit()
                return
            else:
                status, failure = "failed", "state_error"
            await AgentRunService(db).finish_run(
                run,
                status=status,
                failure_type=failure,
                budget={
                    "prompt_tokens": run.prompt_tokens,
                    "completion_tokens": run.completion_tokens,
                    "tool_result_chars": run.tool_result_chars,
                    "estimated_cost": run.estimated_cost,
                },
            )
            await db.commit()

    async def _renew(self, run_id: str, owner: str, version: int) -> None:
        last_renewal = time.monotonic()
        while True:
            await asyncio.sleep(0.5)
            async with MySQLAsyncSessionLocal() as db:
                repository = AgentRunRepository(db)
                run = await repository.get_task(run_id)
                if run is None or run.cancel_requested_at or run.status != "running":
                    return
                if time.monotonic() - last_renewal >= settings.AGENT_TASK_LEASE_RENEW_SECONDS:
                    renewed = await repository.renew_task_lease(
                        run_id, owner, version, settings.AGENT_TASK_LEASE_SECONDS
                    )
                    await db.commit()
                    if not renewed:
                        return
                    last_renewal = time.monotonic()
