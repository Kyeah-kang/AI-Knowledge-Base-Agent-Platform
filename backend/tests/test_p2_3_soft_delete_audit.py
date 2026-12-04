"""P2-3：软删除与操作审计"""

from __future__ import annotations

import datetime
from types import SimpleNamespace

import pytest

from app.core.exceptions import AppException
from app.core.request_context import (
    get_client_ip,
    reset_client_ip,
    reset_request_id,
    set_client_ip,
    set_request_id,
)
from app.services.audit_service import AuditService
from app.services.document_service import DocumentService
from app.services.knowledge_base_service import KnowledgeBaseService

# ─────────────────── 审计服务（假 session，不需要数据库）───────────────────


class _Savepoint:
    def __init__(self, db: FakeAuditDb) -> None:
        self.db = db

    async def __aenter__(self):
        self.db.savepoints += 1
        return self

    async def __aexit__(self, *exc_info):
        return False


class FakeAuditDb:
    """只实现审计链路用到的 session 接口"""

    def __init__(self, fail: bool = False) -> None:
        self.rows: list[object] = []
        self.savepoints = 0
        self.fail = fail

    def begin_nested(self):
        return _Savepoint(self)

    def add(self, obj) -> None:
        self.rows.append(obj)

    async def flush(self) -> None:
        if self.fail:
            raise RuntimeError("audit table is gone")


@pytest.mark.unit
@pytest.mark.asyncio
async def test_audit_record_writes_row_in_savepoint():
    db = FakeAuditDb()
    await AuditService(db).record(
        "kb.delete",
        user_id=7,
        username="sammy",
        resource_type="knowledge_base",
        resource_id=3,
        detail={"name": "制度库"},
    )

    assert len(db.rows) == 1
    row = db.rows[0]
    assert row.action == "kb.delete"
    assert row.user_id == 7
    assert row.username == "sammy"
    assert row.detail == {"name": "制度库"}
    # 关键：必须走 savepoint，否则写失败会毒化整个事务
    assert db.savepoints == 1


@pytest.mark.unit
@pytest.mark.asyncio
async def test_audit_failure_never_breaks_business():
    db = FakeAuditDb(fail=True)

    # 不抛异常就是通过：审计是旁路证据，不能拖垮业务
    await AuditService(db).record("kb.delete", user_id=1)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_audit_records_ip_and_request_id_from_context():
    db = FakeAuditDb()
    ip_token = set_client_ip("203.0.113.9")
    rid_token = set_request_id("rid-abc123")
    try:
        await AuditService(db).record("doc.upload", user_id=1)
    finally:
        reset_request_id(rid_token)
        reset_client_ip(ip_token)

    row = db.rows[0]
    assert row.ip == "203.0.113.9"
    assert row.request_id == "rid-abc123"
    # 上下文清理干净，不污染后续请求
    assert get_client_ip() is None


# ─────────────────── 删库 / 删文档：软删除 + 审计 ───────────────────


class RecordingKbRepo:
    def __init__(self, db) -> None:
        self.db = db
        self.calls: list[str] = []

    async def verify_owner(self, kb_id, user_id):
        return SimpleNamespace(id=kb_id, name="制度库")

    async def soft_delete(self, kb_id):
        self.calls.append("mysql_soft_delete_kb")


class RecordingDocRepo:
    def __init__(self, db, doc=None) -> None:
        self.db = db
        self.calls: list[str] = []
        self.doc = doc

    async def get(self, doc_id):
        return self.doc

    async def get_by_knowledge_base(self, kb_id, skip=0, limit=20):
        docs = [SimpleNamespace(id=10), SimpleNamespace(id=11)]
        return docs, len(docs)

    async def soft_delete_by_kb(self, kb_id):
        self.calls.append("mysql_soft_delete_docs")
        return 2

    async def soft_delete(self, doc_id):
        self.calls.append(f"mysql_soft_delete_doc:{doc_id}")
        return True


class RecordingChunkRepo:
    def __init__(self, db, calls: list[str]) -> None:
        self.calls = calls
        self.db = db

    async def deactivate_by_document_ids(self, document_ids):
        self.calls.append(f"pg_deactivate_chunks:{sorted(document_ids)}")
        return 4

    async def deactivate_by_document(self, doc_id):
        self.calls.append(f"pg_deactivate_chunks:[{doc_id}]")
        return 2


@pytest.mark.unit
@pytest.mark.asyncio
async def test_kb_soft_delete_order_and_audit():
    db = FakeAuditDb()
    calls: list[str] = []
    svc = KnowledgeBaseService.__new__(KnowledgeBaseService)
    svc.repo = RecordingKbRepo(db)
    svc.doc_repo = RecordingDocRepo(db)
    svc.chunk_repo = RecordingChunkRepo(db, calls)

    await svc.delete(1, user_id=7)

    # 顺序：先让切片退出检索，再软删除 MySQL 记录（反过来会留下可被检索的"已删文档"）
    assert svc.chunk_repo.calls == ["pg_deactivate_chunks:[10, 11]"]
    assert svc.repo.calls == ["mysql_soft_delete_kb"]
    assert svc.doc_repo.calls == ["mysql_soft_delete_docs"]
    # 审计：谁删的、删的是什么、删之前有多少文档
    assert len(db.rows) == 1
    row = db.rows[0]
    assert row.action == "kb.delete"
    assert row.user_id == 7
    assert row.resource_id == 1
    assert row.detail["name"] == "制度库"
    assert row.detail["document_count"] == 2
    assert row.detail["deactivated_chunks"] == 4


@pytest.mark.unit
@pytest.mark.asyncio
async def test_kb_soft_delete_refuses_without_vector_session():
    """PG 不可用时宁可失败，也不留下"能检索到的已删除文档"（沿用 P1-3 的不变量）"""
    db = FakeAuditDb()
    svc = KnowledgeBaseService.__new__(KnowledgeBaseService)
    svc.repo = RecordingKbRepo(db)
    svc.doc_repo = RecordingDocRepo(db)
    svc.chunk_repo = None

    with pytest.raises(AppException) as exc_info:
        await svc.delete(1, user_id=7)

    assert exc_info.value.http_status_code == 503
    assert svc.repo.calls == []
    assert db.rows == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_document_soft_delete_deactivates_chunks_and_audits(tmp_path):
    db = FakeAuditDb()
    file_path = tmp_path / "制度.md"
    file_path.write_text("内容", encoding="utf-8")
    doc = SimpleNamespace(
        id=5,
        filename="制度.md",
        status="completed",
        chunk_count=2,
        knowledge_base_id=1,
        file_path=str(file_path),
    )

    class FakeKbRepo:
        async def verify_owner(self, kb_id, user_id):
            return SimpleNamespace(id=kb_id)

    svc = DocumentService.__new__(DocumentService)
    svc.doc_repo = RecordingDocRepo(db, doc=doc)
    svc.kb_repo = FakeKbRepo()
    svc.chunk_repo = RecordingChunkRepo(db, [])
    svc.pg_db = object()

    await svc.delete(5, user_id=7)

    assert svc.chunk_repo.calls == ["pg_deactivate_chunks:[5]"]
    assert svc.doc_repo.calls == ["mysql_soft_delete_doc:5"]
    # 磁盘上的原始文件仍然删除（不留敏感副本），可恢复的是元数据与向量
    assert not file_path.exists()
    assert db.rows[0].action == "doc.delete"
    assert db.rows[0].detail["filename"] == "制度.md"


# ─────────────────── 接口级：管理端鉴权 ───────────────────


@pytest.mark.contract
@pytest.mark.asyncio
async def test_audit_logs_requires_admin(anon_client):
    resp = await anon_client.get("/api/v1/admin/audit-logs")
    assert resp.status_code == 401


@pytest.mark.contract
@pytest.mark.asyncio
async def test_restore_requires_admin(anon_client):
    resp = await anon_client.post("/api/v1/admin/knowledge-bases/1/restore")
    assert resp.status_code == 401


@pytest.mark.contract
@pytest.mark.asyncio
async def test_non_admin_gets_403(auth_client):
    """已登录但非管理员 → 403（不是 401：身份已知，权限不够）"""
    resp = await auth_client.get("/api/v1/admin/audit-logs")
    assert resp.status_code == 403


# ─────────────────── 真实数据库：仓储层行为 ───────────────────


@pytest.mark.integration
@pytest.mark.asyncio
async def test_soft_deleted_kb_is_invisible_but_restorable(db_available):
    """真库验证：软删除后列表查不到、恢复后又能查到"""
    if not db_available:
        pytest.skip("MySQL 不可达，跳过集成测试")

    from app.database.session import MySQLAsyncSessionLocal
    from app.models.knowledge_base import KnowledgeBase
    from app.models.user import User
    from app.repositories.knowledge_base_repo import KnowledgeBaseRepository

    async with MySQLAsyncSessionLocal() as db:
        # knowledge_bases.owner_id 有外键约束，先建一个临时用户
        stamp = int(datetime.datetime.now().timestamp() * 1000)
        user = User(username=f"sd_{stamp}", hashed_password="x")
        db.add(user)
        await db.commit()
        user_id = user.id

        kb = KnowledgeBase(name=f"软删除测试-{stamp}", owner_id=user_id)
        db.add(kb)
        await db.commit()
        kb_id = kb.id

        repo = KnowledgeBaseRepository(db)
        items, total = await repo.get_by_owner_id(user_id)
        assert total == 1

        assert await repo.soft_delete(kb_id) is True
        _, total_after_delete = await repo.get_by_owner_id(user_id)
        assert total_after_delete == 0, "软删除后不应出现在列表里"
        assert await repo.verify_owner(kb_id, user_id) is None, "软删除后不应通过归属校验"

        assert await repo.restore(kb_id) is True
        _, total_after_restore = await repo.get_by_owner_id(user_id)
        assert total_after_restore == 1, "恢复后应重新可见"

        # 清理（先删 KB 再删用户，避免外键失败）
        kb_obj = await repo.get(kb_id)
        await db.delete(kb_obj)
        await db.delete(user)
        await db.commit()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_similarity_search_skips_inactive_chunks(db_available):
    """真库验证：软删除时停用的切片不再被检索命中"""
    if not db_available:
        pytest.skip("PG 不可达，跳过集成测试")

    from app.core.config import settings
    from app.database.session import PostgreSQLAsyncSessionLocal
    from app.models.document import DocumentChunk
    from app.repositories.document_repo import DocumentChunkRepository

    vector = [0.0] * settings.EMBEDDING_DIMENSION
    vector[0] = 1.0
    doc_id = 999_002

    async with PostgreSQLAsyncSessionLocal() as pg:
        repo = DocumentChunkRepository(pg)
        active = DocumentChunk(
            document_id=doc_id,
            chunk_index=0,
            content="在检索范围内的切片",
            embedding=vector,
            is_active=True,
        )
        inactive = DocumentChunk(
            document_id=doc_id,
            chunk_index=1,
            content="已软删除的切片",
            embedding=vector,
            is_active=False,
        )
        pg.add_all([active, inactive])
        await pg.commit()

        try:
            results = await repo.similarity_search(vector, top_k=5, document_ids=[doc_id])
            contents = [chunk.content for chunk, _ in results]
            assert "在检索范围内的切片" in contents
            assert "已软删除的切片" not in contents, "停用的切片不应出现在检索结果里"

            # 恢复后应重新可见
            await repo.activate_by_document(doc_id)
            reactivated = await repo.similarity_search(vector, top_k=5, document_ids=[doc_id])
            assert len(reactivated) == 2
        finally:
            await repo.delete_by_document(doc_id)
            await pg.commit()
