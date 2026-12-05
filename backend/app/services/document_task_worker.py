"""Bounded MySQL lease worker for async document processing (A1).

上传只落盘 + 建 pending 记录就返回；解析 / 切片 / embedding 由本 Worker 在后台完成。
与 ``agent_task_worker`` 同构：租约领取、独立 session、启动时回收过期任务。
关闭 ``DOCUMENT_TASK_WORKER_ENABLED`` 时回退为请求内同步处理（见 document_service.upload）。
"""

import asyncio
import logging
import secrets
from pathlib import Path

from app.core.config import settings
from app.database.session import MySQLAsyncSessionLocal, PostgreSQLAsyncSessionLocal
from app.repositories.document_repo import DocumentRepository, LostDocumentLease
from app.services.document_service import DocumentService
from app.utils.datetime_utils import utc_now

logger = logging.getLogger(__name__)
RECOVERY_INTERVAL_SECONDS = 30


async def execute_claimed_document(service, doc_id: int, path: Path, file_type: str, owner: str):
    """Renew only during preparation; final publishing holds a short MySQL fencing lock."""

    async def renew():
        while True:
            async with MySQLAsyncSessionLocal() as db:
                valid = await DocumentRepository(db).renew_lease(
                    doc_id, owner, settings.DOCUMENT_TASK_LEASE_SECONDS
                )
                await db.commit()
            if not valid:
                raise LostDocumentLease(f"document {doc_id} renewal lost ownership")
            await asyncio.sleep(settings.DOCUMENT_TASK_LEASE_RENEW_SECONDS)

    preparation = asyncio.create_task(service.prepare_document(path, file_type))
    heartbeat = asyncio.create_task(renew())
    try:
        await asyncio.wait((preparation, heartbeat), return_when=asyncio.FIRST_COMPLETED)
        if heartbeat.done():
            await heartbeat
        prepared = await preparation
    finally:
        for task in (preparation, heartbeat):
            if not task.done():
                task.cancel()
        await asyncio.gather(preparation, heartbeat, return_exceptions=True)
    try:
        async with asyncio.timeout(settings.DOCUMENT_TASK_LEASE_SECONDS):
            return await service.publish_document(doc_id, prepared, owner)
    except LostDocumentLease:
        raise
    except Exception as exc:
        await service.mysql_db.rollback()
        await service.pg_db.rollback()
        return await service.fail_claim(doc_id, owner, exc)


class DocumentTaskWorker:
    def __init__(self) -> None:
        self.stop_event = asyncio.Event()
        count = max(1, settings.DOCUMENT_TASK_WORKER_CONCURRENCY)
        self.worker_ids = [f"doc-{secrets.token_urlsafe(8)}" for _ in range(count)]

    async def run(self) -> None:
        if not settings.DOCUMENT_TASK_WORKER_ENABLED:
            return
        # 启动时先回收上次进程崩溃遗留的 processing（否则文档永远卡住）
        try:
            await self._recover_stale()
        except Exception as exc:  # noqa: BLE001 - 回收失败不应阻断 Worker 启动
            logger.warning("Document worker 启动回收失败 error=%s", type(exc).__name__)
        async with asyncio.TaskGroup() as group:
            group.create_task(self._recovery_loop())
            for worker_id in self.worker_ids:
                group.create_task(self._worker(worker_id))

    async def stop(self) -> None:
        self.stop_event.set()

    async def _recovery_loop(self) -> None:
        while not self.stop_event.is_set():
            try:
                await asyncio.wait_for(self.stop_event.wait(), timeout=RECOVERY_INTERVAL_SECONDS)
            except TimeoutError:
                try:
                    await self._recover_stale()
                except Exception as exc:
                    logger.warning("Document worker 定时回收失败 error=%s", type(exc).__name__)

    async def _recover_stale(self) -> None:
        async with MySQLAsyncSessionLocal() as db:
            failed, requeued = await DocumentRepository(db).recover_stale_processing(
                utc_now(), settings.DOCUMENT_TASK_MAX_ATTEMPTS
            )
            await db.commit()
        if failed or requeued:
            logger.info("Document worker 回收过期任务 failed=%s requeued=%s", failed, requeued)

    async def _worker(self, owner: str) -> None:
        while not self.stop_event.is_set():
            try:
                async with MySQLAsyncSessionLocal() as db:
                    doc = await DocumentRepository(db).claim_pending_document(
                        owner, settings.DOCUMENT_TASK_LEASE_SECONDS
                    )
                    await db.commit()
                    claimed = (
                        (doc.id, doc.file_path, doc.file_type, doc.lease_owner)
                        if doc is not None
                        else None
                    )
                if claimed is not None:
                    assert claimed[3] is not None
                    await self._execute(*claimed[:3], owner=claimed[3])
            except Exception as exc:  # noqa: BLE001 - 单个任务失败不应拖垮 Worker 循环
                logger.warning("Document worker 异常 error=%s", type(exc).__name__)
            try:
                await asyncio.wait_for(
                    self.stop_event.wait(), timeout=settings.DOCUMENT_TASK_POLL_SECONDS
                )
            except TimeoutError:
                pass

    async def _execute(self, doc_id: int, file_path: str, file_type: str, *, owner: str) -> None:
        async with MySQLAsyncSessionLocal() as db, PostgreSQLAsyncSessionLocal() as pg:
            try:
                await execute_claimed_document(
                    DocumentService(db, pg), doc_id, Path(file_path), file_type, owner
                )
            except LostDocumentLease:
                logger.info("Document attempt discarded after lease loss doc_id=%s", doc_id)
            # Cancellation/connection failure leaves processing for lease recovery.
            # No unconditional cleanup can release a later attempt's lease.
