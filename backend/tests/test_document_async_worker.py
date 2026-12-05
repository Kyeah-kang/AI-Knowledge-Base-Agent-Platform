"""A1 上传异步化：文档租约领取 / 回收 / 释放的仓储层测试。

不依赖真实数据库：用一个能按调用顺序返回不同结果的 fake session，
只验证 SQL 构造后的行为（租约设置、回收计数、释放）。
"""

from __future__ import annotations

import asyncio

import pytest

from app.core.config import settings
from app.models.document import Document
from app.repositories.document_repo import DocumentRepository
from app.services import document_task_worker
from app.utils.datetime_utils import utc_now

pytestmark = pytest.mark.unit


class _Result:
    def __init__(self, scalar=None, rowcount: int = 0):
        self._scalar = scalar
        self.rowcount = rowcount

    def scalar_one_or_none(self):
        return self._scalar


class _Session:
    """按 execute 调用顺序依次返回预设结果。"""

    def __init__(self, results):
        self._results = list(results)
        self.flushes = 0

    async def execute(self, *args, **kwargs):
        return self._results.pop(0) if self._results else _Result()

    async def flush(self):
        self.flushes += 1


def _doc(doc_id: int = 1) -> Document:
    return Document(
        id=doc_id,
        knowledge_base_id=1,
        filename="a.txt",
        file_type="txt",
        file_size=1,
        file_path="/tmp/a.txt",
        status="pending",
    )


@pytest.mark.asyncio
async def test_claim_pending_document_sets_lease():
    doc = _doc()
    session = _Session([_Result(scalar=doc)])
    repo = DocumentRepository(session)

    claimed = await repo.claim_pending_document("worker-1", lease_seconds=60)

    assert claimed is doc
    assert doc.lease_owner.startswith("worker-1:")
    assert doc.status == "processing"
    assert doc.worker_attempts == 1
    assert doc.lease_expires_at is not None
    assert doc.queued_at is not None
    assert session.flushes == 1


@pytest.mark.asyncio
async def test_claim_returns_none_when_no_pending():
    session = _Session([_Result(scalar=None)])
    repo = DocumentRepository(session)

    assert await repo.claim_pending_document("worker-1", lease_seconds=60) is None


@pytest.mark.asyncio
async def test_recover_stale_processing_returns_counts():
    # 两次 UPDATE：先标 failed（超次数），再重置 pending
    session = _Session([_Result(rowcount=2), _Result(rowcount=5)])
    repo = DocumentRepository(session)

    failed, requeued = await repo.recover_stale_processing(utc_now(), max_attempts=3)

    assert failed == 2
    assert requeued == 5


@pytest.mark.asyncio
async def test_release_lease_executes_update():
    session = _Session([_Result()])
    repo = DocumentRepository(session)

    await repo.release_lease(1, "worker-1")

    assert session.flushes == 1


@pytest.mark.asyncio
async def test_periodic_recovery_runs_while_all_workers_are_busy(monkeypatch):
    monkeypatch.setattr(settings, "DOCUMENT_TASK_WORKER_ENABLED", True)
    monkeypatch.setattr(document_task_worker, "RECOVERY_INTERVAL_SECONDS", 0.01)
    worker = document_task_worker.DocumentTaskWorker()
    busy, scanned = asyncio.Event(), asyncio.Event()
    scans = 0

    async def process(owner):
        busy.set()
        await worker.stop_event.wait()

    async def recover():
        nonlocal scans
        scans += 1
        if scans > 1:
            await busy.wait()
            scanned.set()

    monkeypatch.setattr(worker, "_worker", process)
    monkeypatch.setattr(worker, "_recover_stale", recover)
    running = asyncio.create_task(worker.run())
    try:
        async with asyncio.timeout(2):
            await scanned.wait()
            await worker.stop()
            await running
    finally:
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)
    assert scans >= 2


@pytest.mark.parametrize("renewal", [-1, 0, 300, 301])
def test_invalid_renewal_interval_fails_at_startup(monkeypatch, renewal):
    from app.main import _validate_runtime_config

    monkeypatch.setattr(settings, "DOCUMENT_TASK_LEASE_SECONDS", 300)
    monkeypatch.setattr(settings, "DOCUMENT_TASK_LEASE_RENEW_SECONDS", renewal)
    with pytest.raises(RuntimeError, match="DOCUMENT_TASK_LEASE_RENEW_SECONDS"):
        _validate_runtime_config()
