"""A1 上传异步化：文档租约领取 / 回收 / 释放的仓储层测试。

不依赖真实数据库：用一个能按调用顺序返回不同结果的 fake session，
只验证 SQL 构造后的行为（租约设置、回收计数、释放）。
"""

from __future__ import annotations

import pytest

from app.models.document import Document
from app.repositories.document_repo import DocumentRepository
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
    assert doc.lease_owner == "worker-1"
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
