"""
 管理端接口：审计日志与软删除恢复（P2-3）

为什么单独一个模块：
  管理端接口的鉴权级别、返回字段、限流策略都和业务接口不同，
  混在业务路由里迟早会有人忘记加 admin 校验。
"""

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_db, get_vector_db
from app.models.user import User
from app.repositories.document_repo import DocumentChunkRepository, DocumentRepository
from app.repositories.knowledge_base_repo import KnowledgeBaseRepository
from app.routers.v1 import get_current_admin
from app.services.audit_service import AuditService

router = APIRouter(prefix="/admin", tags=["管理端"])


class AuditLogItem(BaseModel):
    """一条审计记录"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int | None
    username: str | None
    action: str
    resource_type: str | None
    resource_id: int | None
    detail: dict | None
    ip: str | None
    request_id: str | None
    created_at: datetime


class AuditLogPage(BaseModel):
    """审计日志分页结果"""

    items: list[AuditLogItem]
    total: int


class RestoreResponse(BaseModel):
    """恢复结果"""

    restored: bool
    message: str
    affected_documents: int = 0


@router.get(
    "/audit-logs",
    response_model=AuditLogPage,
    summary="查询操作审计日志",
    description="管理员按用户/动作/资源类型过滤，倒序分页返回。",
)
async def list_audit_logs(
    user_id: int | None = Query(None, description="按操作者过滤"),
    action: str | None = Query(None, description="按动作过滤，如 kb.delete"),
    resource_type: str | None = Query(None, description="按资源类型过滤"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> AuditLogPage:
    """审计日志查询（仅管理员）"""
    service = AuditService(db)
    items, total = await service.repo.list_logs(
        user_id=user_id,
        action=action,
        resource_type=resource_type,
        skip=skip,
        limit=limit,
    )
    return AuditLogPage(items=[AuditLogItem.model_validate(item) for item in items], total=total)


@router.post(
    "/knowledge-bases/{kb_id}/restore",
    response_model=RestoreResponse,
    summary="恢复已软删除的知识库",
    description="把 deleted_at 置空，并重新激活其下文档的向量切片。",
)
async def restore_knowledge_base(
    kb_id: int,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
    pg_db: AsyncSession | None = Depends(get_vector_db),
) -> RestoreResponse:
    """恢复软删除的知识库（连带文档与向量切片）"""
    kb_repo = KnowledgeBaseRepository(db)
    doc_repo = DocumentRepository(db)
    chunk_repo = DocumentChunkRepository(pg_db) if pg_db is not None else None

    doc_ids = await doc_repo.get_deleted_document_ids_by_kb(kb_id)
    # Match document publication's PG -> MySQL lock order.
    if chunk_repo is not None:
        for document_id in sorted(doc_ids):
            await chunk_repo.lock_document(document_id)
    restored_kb = await kb_repo.restore(kb_id)
    restored_docs = await doc_repo.restore_by_kb(kb_id)
    if chunk_repo is not None and doc_ids:
        await chunk_repo.activate_by_document_ids(doc_ids)

    await AuditService(db).record(
        "kb.restore",
        user_id=admin.id,
        username=admin.username,
        resource_type="knowledge_base",
        resource_id=kb_id,
        detail={"restored_documents": restored_docs, "reactivated_chunks": len(doc_ids)},
    )
    await db.commit()

    return RestoreResponse(
        restored=restored_kb,
        message="知识库已恢复" if restored_kb else "知识库不存在或未被删除",
        affected_documents=restored_docs,
    )


@router.post(
    "/documents/{doc_id}/restore",
    response_model=RestoreResponse,
    summary="恢复已软删除的文档",
    description="把文档 deleted_at 置空，并重新激活它的向量切片。",
)
async def restore_document(
    doc_id: int,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
    pg_db: AsyncSession | None = Depends(get_vector_db),
) -> RestoreResponse:
    """恢复软删除的文档（连带向量切片）"""
    doc_repo = DocumentRepository(db)
    chunk_repo = DocumentChunkRepository(pg_db) if pg_db is not None else None

    if chunk_repo is not None:
        await chunk_repo.lock_document(doc_id)
    restored = await doc_repo.restore(doc_id)
    if restored and chunk_repo is not None:
        await chunk_repo.activate_by_document(doc_id)

    await AuditService(db).record(
        "doc.restore",
        user_id=admin.id,
        username=admin.username,
        resource_type="document",
        resource_id=doc_id,
        detail={"restored": restored},
    )
    await db.commit()

    return RestoreResponse(
        restored=restored,
        message="文档已恢复" if restored else "文档不存在或未被删除",
        affected_documents=1 if restored else 0,
    )
