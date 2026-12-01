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
from app.repositories.document_repo import DocumentRepository
from app.services.document_service import DocumentService
from app.utils.datetime_utils import utc_now

logger = logging.getLogger(__name__)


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
            for worker_id in self.worker_ids:
                group.create_task(self._worker(worker_id))

    async def stop(self) -> None:
        self.stop_event.set()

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
                        (doc.id, doc.file_path, doc.file_type) if doc is not None else None
                    )
                if claimed is not None:
                    await self._execute(*claimed, owner=owner)
            except Exception as exc:  # noqa: BLE001 - 单个任务失败不应拖垮 Worker 循环
                logger.warning("Document worker 异常 error=%s", type(exc).__name__)
            try:
                await asyncio.wait_for(
                    self.stop_event.wait(), timeout=settings.DOCUMENT_TASK_POLL_SECONDS
                )
            except TimeoutError:
                pass

    async def _execute(
        self, doc_id: int, file_path: str, file_type: str, *, owner: str
    ) -> None:
        async with MySQLAsyncSessionLocal() as db, PostgreSQLAsyncSessionLocal() as pg:
            service = DocumentService(db, pg)
            doc = await service.doc_repo.get(doc_id)
            if doc is None:
                return
            try:
                # _process_document 内部把失败转成 failed + error_message，不向上抛；
                # 完成后统一走 _commit_uploaded（先 PG 后 MySQL）。
                await service._process_document(doc, Path(file_path), file_type)
                await service._commit_uploaded()
            except Exception as exc:  # noqa: BLE001 - 兜底：未预期异常也要落 failed
                logger.warning("Document 处理异常 doc_id=%s error=%s", doc_id, type(exc).__name__)
                try:
                    await service._mark_failed(doc, f"后台处理异常：{exc}", 0)
                    await db.commit()
                except Exception:  # noqa: BLE001
                    await db.rollback()
            finally:
                try:
                    await service.doc_repo.release_lease(doc_id, owner)
                    await db.commit()
                except Exception:  # noqa: BLE001
                    await db.rollback()
