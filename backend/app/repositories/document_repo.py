"""
文档数据访问层 — Document（MySQL）+ DocumentChunk（PostgreSQL）

Document 和 DocumentChunk 分别在两个数据库中，
所以这个文件提供了两套 Repository：
  - DocumentRepository → 操作 MySQL 的 documents 表
  - DocumentChunkRepository → 操作 PostgreSQL 的 document_chunks 表
"""

import logging
import secrets
import time
from datetime import timedelta
from typing import cast

from sqlalchemy import delete, func, or_, select, text, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import metrics
from app.core.config import settings
from app.models.document import Document, DocumentChunk
from app.models.knowledge_base import KnowledgeBase
from app.models.tenant import TenantMembership
from app.repositories.base import BaseRepository

logger = logging.getLogger(__name__)


class LostDocumentLease(RuntimeError):
    """The current attempt must not publish, renew or overwrite another attempt."""


# 操作 MySQL 的 documents 表
class DocumentRepository(BaseRepository[Document]):
    """文档 Repository（MySQL）"""

    def __init__(self, db: AsyncSession):
        super().__init__(db, Document)

    # 根据知识库 ID 查询这个知识库下的文档，并支持分页
    async def get_by_knowledge_base(
        self, kb_id: int, skip: int = 0, limit: int = 20
    ) -> tuple[list[Document], int]:
        """获取某个知识库下的所有文档，按创建时间倒序"""
        # 统计这个知识库下的文档总数
        count_query = select(func.count(self.model.id)).where(
            self.model.knowledge_base_id == kb_id,
            self.model.deleted_at.is_(None),
        )
        total_result = await self.db.execute(count_query)
        total = total_result.scalar_one()

        # 分页查询这个知识库下的文档列表，按创建时间倒序排列
        query = (
            select(self.model)
            .where(
                self.model.knowledge_base_id == kb_id,
                self.model.deleted_at.is_(None),
            )
            .order_by(self.model.created_at.desc())
            .offset(skip)
            .limit(limit)
        )
        result = await self.db.execute(query)
        items = list(result.scalars().all())

        return items, total

    # 根据文档 ID 查询文档详情（文档数量，包含切片列表）
    async def count_by_knowledge_base(self, kb_id: int) -> int:
        """统计某个知识库下的文档总数"""
        query = select(func.count(self.model.id)).where(
            self.model.knowledge_base_id == kb_id,
            self.model.deleted_at.is_(None),
        )
        result = await self.db.execute(query)
        return result.scalar_one()

    async def count_by_knowledge_base_batch(self, kb_ids: list[int]) -> dict[int, int]:
        """一次 GROUP BY 统计多个知识库的文档数（避免列表接口 N+1）。

        原来 service 层对每个知识库单独 count，50 个库就是 51 次 SQL；
        这里用 `WHERE kb_id IN (...) GROUP BY kb_id` 收敛成一次查询。
        未出现在结果里的 kb_id（文档数为 0）由调用方兜底为 0。
        """
        if not kb_ids:
            return {}
        query = (
            select(self.model.knowledge_base_id, func.count(self.model.id))
            .where(
                self.model.knowledge_base_id.in_(kb_ids),
                self.model.deleted_at.is_(None),
            )
            .group_by(self.model.knowledge_base_id)
        )
        result = await self.db.execute(query)
        return {kb_id: count for kb_id, count in result.all()}

    # ─── 异步处理租约（A1）───

    async def claim_pending_document(
        self, owner: str, lease_seconds: int, *, document_id: int | None = None
    ) -> Document | None:
        """领取一条待处理文档并加租约（SELECT ... FOR UPDATE SKIP LOCKED）。

        多个 Worker 并发时互不抢同一条；租约过期（Worker 崩溃）的记录可被重新领取。
        没有可领取的返回 None。
        """
        from app.utils.datetime_utils import utc_now

        now = utc_now()
        stmt = (
            select(self.model)
            .where(
                self.model.status == "pending",
                self.model.deleted_at.is_(None),
                self.model.worker_attempts < settings.DOCUMENT_TASK_MAX_ATTEMPTS,
                or_(
                    self.model.lease_owner.is_(None),
                    self.model.lease_expires_at.is_(None),
                    self.model.lease_expires_at < now,
                ),
            )
            .order_by(self.model.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if document_id is not None:
            stmt = stmt.where(self.model.id == document_id)
        doc = (await self.db.execute(stmt)).scalar_one_or_none()
        if doc is None:
            return None
        doc.status = "processing"
        doc.worker_attempts = (doc.worker_attempts or 0) + 1
        doc.lease_owner = f"{owner[:16]}:{secrets.token_urlsafe(20)}"
        doc.lease_expires_at = now + timedelta(seconds=lease_seconds)
        if doc.queued_at is None:
            doc.queued_at = now
        await self.db.flush()
        return doc

    async def renew_lease(self, doc_id: int, owner: str, lease_seconds: int) -> bool:
        from app.utils.datetime_utils import utc_now

        now = utc_now()
        result = await self.db.execute(
            update(Document)
            .where(
                Document.id == doc_id,
                Document.status == "processing",
                Document.deleted_at.is_(None),
                Document.lease_owner == owner,
                Document.lease_expires_at > now,
            )
            .values(lease_expires_at=now + timedelta(seconds=lease_seconds))
        )
        return getattr(result, "rowcount", 0) == 1

    async def assert_lease(self, doc_id: int, owner: str) -> Document:
        from app.utils.datetime_utils import utc_now

        doc = await self.db.scalar(
            select(Document)
            .where(Document.id == doc_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if (
            doc is None
            or doc.status != "processing"
            or doc.deleted_at is not None
            or doc.lease_owner != owner
            or doc.lease_expires_at is None
            or doc.lease_expires_at <= utc_now()
        ):
            raise LostDocumentLease(f"document {doc_id} lease is no longer valid")
        kb = await self.db.get(KnowledgeBase, doc.knowledge_base_id, populate_existing=True)
        if kb is None or kb.deleted_at is not None:
            raise LostDocumentLease(f"document {doc_id} knowledge base was deleted")
        return doc

    async def release_lease(self, doc_id: int, owner: str) -> None:
        """释放租约（处理结束/失败后调用；只释放自己持有的）。"""
        await self.db.execute(
            update(self.model)
            .where(self.model.id == doc_id, self.model.lease_owner == owner)
            .values(lease_owner=None, lease_expires_at=None)
        )
        await self.db.flush()

    async def recover_stale_processing(self, now, max_attempts: int) -> tuple[int, int]:
        """回收过期 processing：超次数标 failed，其余重置 pending；次数在领取时增加。

        返回 (标记失败数, 重新排队数)。
        """
        exhausted = await self.db.execute(
            update(self.model)
            .where(
                self.model.status == "processing",
                self.model.deleted_at.is_(None),
                or_(self.model.lease_expires_at.is_(None), self.model.lease_expires_at < now),
                self.model.worker_attempts >= max_attempts,
            )
            .values(
                status="failed",
                lease_owner=None,
                lease_expires_at=None,
                error_message="后台处理超时且已达最大重试次数，请重新上传",
                parse_error_code="worker_timeout",
            )
        )
        requeued = await self.db.execute(
            update(self.model)
            .where(
                self.model.status == "processing",
                self.model.deleted_at.is_(None),
                or_(self.model.lease_expires_at.is_(None), self.model.lease_expires_at < now),
                self.model.worker_attempts < max_attempts,
            )
            .values(
                status="pending",
                lease_owner=None,
                lease_expires_at=None,
            )
        )
        await self.db.flush()
        # SQLAlchemy 2.0 的 Session.execute() 对 DML 返回 CursorResult（有 rowcount），
        # 但类型标注写的是宽泛的 Result[Any]。这里显式收窄类型，
        # 而不是用 type: ignore 掩盖——ignore 会把未来真正的类型错误一起吞掉。
        return (
            cast(CursorResult, exhausted).rowcount or 0,
            cast(CursorResult, requeued).rowcount or 0,
        )

    async def get_filenames(self, document_ids: list[int]) -> dict[int, str]:
        """
        批量取"文档 ID → 文件名"，用于给检索结果加引用来源（P2-10）。

        一次查询搞定：逐条 get() 在 top_k=5 时就是 5 次 SQL。
        """
        if not document_ids:
            return {}
        result = await self.db.execute(
            select(Document.id, Document.filename).where(
                Document.id.in_(document_ids),
                Document.deleted_at.is_(None),
            )
        )
        return {row[0]: row[1] for row in result.all()}

    async def get_accessible_documents(
        self, knowledge_base_ids: list[int], user_id: int, tenant_id: int
    ) -> list[Document]:
        """在 MySQL 侧先完成租户、成员、知识库和文档范围裁决。"""
        if not knowledge_base_ids:
            return []
        membership = (
            (TenantMembership.tenant_id == KnowledgeBase.tenant_id)
            & (TenantMembership.user_id == user_id)
            & TenantMembership.is_active.is_(True)
        )
        result = await self.db.execute(
            select(Document)
            .join(KnowledgeBase, KnowledgeBase.id == Document.knowledge_base_id)
            .outerjoin(TenantMembership, membership)
            .where(
                Document.knowledge_base_id.in_(knowledge_base_ids),
                Document.tenant_id == tenant_id,
                Document.deleted_at.is_(None),
                KnowledgeBase.tenant_id == tenant_id,
                Document.status == "completed",
                KnowledgeBase.deleted_at.is_(None),
                (
                    (KnowledgeBase.owner_id == user_id)
                    | (
                        (KnowledgeBase.access_scope == "tenant")
                        & (TenantMembership.user_id == user_id)
                    )
                ),
                (Document.access_scope == "tenant") | (KnowledgeBase.owner_id == user_id),
            )
            .order_by(Document.id)
        )
        return list(result.scalars().all())

    async def count_by_owner(self, owner_id: int) -> int:
        """
        某个用户名下所有知识库的文档总数（跨库，P2-9）。

        用 join 而不是逐库求和：后者在库多时是 N+1。
        """
        from app.models.knowledge_base import KnowledgeBase

        result = await self.db.execute(
            select(func.count(Document.id))
            .join(KnowledgeBase, KnowledgeBase.id == Document.knowledge_base_id)
            .where(
                KnowledgeBase.owner_id == owner_id,
                KnowledgeBase.deleted_at.is_(None),
                Document.deleted_at.is_(None),
            )
        )
        return result.scalar_one()

    async def count_failed_by_owner(self, owner_id: int) -> int:
        """处理失败的文档数（Dashboard 用它提示"有 N 条失败需要处理"）"""
        from app.models.knowledge_base import KnowledgeBase

        result = await self.db.execute(
            select(func.count(Document.id))
            .join(KnowledgeBase, KnowledgeBase.id == Document.knowledge_base_id)
            .where(
                KnowledgeBase.owner_id == owner_id,
                Document.status == "failed",
                KnowledgeBase.deleted_at.is_(None),
                Document.deleted_at.is_(None),
            )
        )
        return result.scalar_one()

    async def get_by_hash(self, knowledge_base_id: int, file_hash: str) -> Document | None:
        """
        查同一知识库里是否已有相同内容的文档（内容去重，P0-8）。

        只和"处理成功或正在处理"的文档比对：失败过的文档允许重新上传。
        """
        result = await self.db.execute(
            select(Document)
            .where(
                Document.knowledge_base_id == knowledge_base_id,
                Document.file_hash == file_hash,
                Document.status != "failed",
                Document.deleted_at.is_(None),
            )
            .order_by(Document.id.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    # 更新文档处理状态（pending → processing → completed / failed），以及更新切片数量
    async def update_status(
        self,
        doc_id: int,
        status: str,
        chunk_count: int | None = None,
        error_message: str | None = None,
        clear_error: bool = False,
        parse_error_code: str | None = None,
        parse_warnings: dict | None = None,
        parser_version: str | None = None,
    ) -> Document | None:
        """
        更新文档处理状态。

        参数：
            error_message: 失败原因（只在该参数**显式传入**时覆盖）
            clear_error: 成功时传 True，把上一次的失败原因清空
        """
        doc = await self.get(doc_id)
        if not doc:
            return None
        doc.status = status
        if chunk_count is not None:
            doc.chunk_count = chunk_count
        if error_message is not None:
            doc.error_message = error_message
        if clear_error:
            doc.error_message = None
            doc.parse_error_code = None
        if parse_error_code is not None:
            doc.parse_error_code = parse_error_code
        if parse_warnings is not None:
            doc.parse_warnings = parse_warnings
        if parser_version is not None:
            doc.parser_version = parser_version
        await self.db.flush()  # 把修改写入数据库，但不提交事务（还可以继续修改）
        await self.db.refresh(
            doc
        )  # 刷新对象状态，从数据库重新加载数据（获取最新的 updated_at 时间）
        return doc

    # 操作 PostgreSQL 的 document_chunks 表
    # ─── 软删除 / 恢复（P2-3）───

    async def soft_delete(self, doc_id: int) -> bool:
        """标记删除单个文档"""
        from app.utils.datetime_utils import utc_now

        doc = await self.get(doc_id)
        if doc is None or doc.deleted_at is not None:
            return False
        doc.deleted_at = utc_now()
        await self.db.flush()
        return True

    async def soft_delete_by_kb(self, kb_id: int) -> int:
        """批量标记删除某知识库下的所有文档，返回影响行数"""
        from app.utils.datetime_utils import utc_now

        result = await self.db.execute(
            select(self.model).where(
                self.model.knowledge_base_id == kb_id,
                self.model.deleted_at.is_(None),
            )
        )
        docs = list(result.scalars().all())
        now = utc_now()
        for doc in docs:
            doc.deleted_at = now
        await self.db.flush()
        return len(docs)

    async def get_deleted_document_ids_by_kb(self, kb_id: int) -> list[int]:
        """取某知识库下**已软删除**的文档 ID（恢复时用来重新激活切片）"""
        result = await self.db.execute(
            select(self.model.id).where(
                self.model.knowledge_base_id == kb_id,
                self.model.deleted_at.isnot(None),
            )
        )
        return [row[0] for row in result.all()]

    async def restore(self, doc_id: int) -> bool:
        """恢复单个文档"""
        result = await self.db.execute(
            select(self.model).where(self.model.id == doc_id, self.model.deleted_at.isnot(None))
        )
        doc = result.scalar_one_or_none()
        if doc is None:
            return False
        doc.deleted_at = None
        await self.db.flush()
        return True

    async def restore_by_kb(self, kb_id: int) -> int:
        """恢复某知识库下所有软删除的文档，返回影响行数"""
        result = await self.db.execute(
            select(self.model).where(
                self.model.knowledge_base_id == kb_id,
                self.model.deleted_at.isnot(None),
            )
        )
        docs = list(result.scalars().all())
        for doc in docs:
            doc.deleted_at = None
        await self.db.flush()
        return len(docs)


class DocumentChunkRepository:
    """文档切片 Repository（PostgreSQL）

    不继承 BaseRepository，因为 DocumentChunk 继承的是 PostgreSQLBase，
    而 BaseRepository 的泛型约束为 MySQLBase。
    """

    def __init__(self, db: AsyncSession):
        self.db = db

    async def lock_document(self, document_id: int) -> None:
        # Fixed namespace + document ID; transaction-scoped and shared by publish/delete/restore.
        await self.db.execute(
            text("SELECT pg_advisory_xact_lock(73101, :doc_id)"), {"doc_id": document_id}
        )

    async def create(self, **kwargs) -> DocumentChunk:
        """创建一条切片记录"""
        obj = DocumentChunk(**kwargs)
        self.db.add(obj)
        await self.db.flush()
        await self.db.refresh(obj)
        return obj

    # 批量创建切片
    async def bulk_create(self, chunks: list[dict]) -> list[DocumentChunk]:
        """
        批量创建切片（一次性写入多个切片，减少数据库往返）。
        返回创建的 DocumentChunk 对象列表。
        """
        # 把每个字典变成 DocumentChunk 对象
        objs = [DocumentChunk(**data) for data in chunks]
        # 一次性加入数据库会话
        self.db.add_all(objs)
        await self.db.flush()

        # flush 后 refresh 每个对象，获取数据库生成的 id 和时间
        for obj in objs:
            await self.db.refresh(obj)
        return objs

    # 根据文档 ID 查询这个文档的所有切片，并按索引正序排列
    async def get_by_document(self, document_id: int) -> list[DocumentChunk]:
        """获取某个文档的所有切片（按索引正序）"""
        query = (
            select(DocumentChunk)
            .where(DocumentChunk.document_id == document_id)
            .order_by(DocumentChunk.chunk_index.asc())
        )
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def get_by_ids(
        self,
        chunk_ids: list[int],
        tenant_id: int | None = None,
        document_ids: list[int] | None = None,
    ) -> list[DocumentChunk]:
        if not chunk_ids:
            return []
        query = select(DocumentChunk).where(
            DocumentChunk.id.in_(chunk_ids),
            DocumentChunk.is_active.is_(True),
            DocumentChunk.chunk_level == "parent",
        )
        if tenant_id is not None:
            query = query.where(DocumentChunk.tenant_id == tenant_id)
        if document_ids is not None:
            query = query.where(DocumentChunk.document_id.in_(document_ids))
        result = await self.db.execute(query)
        return list(result.scalars().all())

    # 根据文档 ID 删除这个文档的所有切片
    async def delete_by_document(self, document_id: int) -> None:
        """删除某个文档的所有切片"""
        await self.db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document_id))
        await self.db.flush()

    async def delete_by_document_ids(self, document_ids: list[int]) -> int:
        """
        批量删除多个文档的切片（删除知识库时用，避免逐文档一次 SQL）。

        返回：受影响行数（用于日志与校验）。
        """
        if not document_ids:
            return 0

        result = await self.db.execute(
            delete(DocumentChunk).where(DocumentChunk.document_id.in_(document_ids))
        )
        await self.db.flush()
        return int(getattr(result, "rowcount", 0) or 0)

    # 统计某个文档的切片数量
    async def count_by_document(self, document_id: int) -> int:
        """统计某个文档的切片数量"""
        query = select(func.count(DocumentChunk.id)).where(DocumentChunk.document_id == document_id)
        result = await self.db.execute(query)
        return result.scalar_one()

    # ─── 向量相似度搜索（pgvector） ───

    async def similarity_search(
        self,
        query_embedding: list[float],
        top_k: int = 5,
        document_ids: list[int] | None = None,
        tenant_id: int | None = None,
    ) -> list[tuple[DocumentChunk, float]]:
        """
        向量相似度搜索 — 使用余弦距离查找最相似的切片。

        参数：
            query_embedding: 查询文本的向量嵌入
            top_k: 返回前 K 条结果
            document_ids: 可选，限定搜索范围（指定文档 ID 列表）

        返回：
            [(chunk, similarity_score), ...] 按相似度降序排列
            similarity_score 范围 [0, 1]，越大越相似

        异常：
            直接向上抛出。**不再吞异常** —— 检索失败与"没有相关内容"是两件不同的事：
            吞掉之后上层会拿着空上下文让模型自由发挥，对外却显示"没找到相关内容"，
            故障因此永远不可见。
        """
        # 空范围必须等价于"什么都查不到"，而不是"查全库"。
        # 约定：None = 不限制范围；[] = 调用方明确限定了 0 个文档（多租户下的安全约束）。
        if document_ids is not None and not document_ids:
            return []

        # HNSW 的召回由 `hnsw.ef_search` 控制；不设就用数据库默认值（40）。
        # SET LOCAL 只在当前事务内生效，不会污染连接池里的其它请求。
        # 注意：这里必须是字面量（SET 语句不支持绑定参数），值来自配置且已 int() 校验。
        ef_search = int(settings.HNSW_EF_SEARCH)
        await self.db.execute(text(f"SET LOCAL hnsw.ef_search = {ef_search}"))

        # 使用 pgvector 的余弦距离算子（<=> 或 cosine_distance）
        # cosine_distance 返回范围 [0, 2]，1 - distance 转为 [0, 1] 相似度
        distance = DocumentChunk.embedding.cosine_distance(query_embedding)
        query = (
            select(DocumentChunk, (1 - distance).label("similarity"))
            .where(
                DocumentChunk.embedding.isnot(None),
                DocumentChunk.is_active.is_(True),
                DocumentChunk.chunk_level == "child",
            )
            .order_by(distance)
            .limit(top_k)
        )

        if document_ids is not None:
            query = query.where(DocumentChunk.document_id.in_(document_ids))
        if tenant_id is not None:
            # 带租户上下文时，旧的未回填切片（NULL）必须被排除。
            query = query.where(DocumentChunk.tenant_id == tenant_id)

        try:
            result = await self.db.execute(query)
        except Exception as e:
            metrics.incr("vector_search_total", status="error")
            logger.error("向量相似度搜索失败: %s", e)
            raise

        metrics.incr("vector_search_total", status="ok")
        rows = result.all()
        return [(row[0], float(row[1])) for row in rows]

    async def score_candidates(
        self,
        query_embedding: list[float],
        chunk_ids: list[int],
        *,
        document_ids: list[int] | None,
        tenant_id: int | None,
    ) -> dict[int, float]:
        if not chunk_ids or not document_ids or tenant_id is None:
            return {}
        distance = DocumentChunk.embedding.cosine_distance(query_embedding)
        rows = await self.db.execute(
            select(DocumentChunk.id, (1 - distance).label("similarity")).where(
                DocumentChunk.id.in_(chunk_ids),
                DocumentChunk.document_id.in_(document_ids),
                DocumentChunk.tenant_id == tenant_id,
                DocumentChunk.is_active.is_(True),
                DocumentChunk.chunk_level == "child",
                DocumentChunk.embedding.is_not(None),
            )
        )
        return {chunk_id: round(float(score), 4) for chunk_id, score in rows if score is not None}

    async def keyword_search(
        self,
        query_text: str,
        top_k: int = 50,
        document_ids: list[int] | None = None,
        tenant_id: int | None = None,
        search_mode: str | None = None,
        trigram_threshold: float | None = None,
    ) -> list[dict]:
        """PostgreSQL tsvector/trigram keyword candidate search."""
        if document_ids is not None and not document_ids:
            return []
        mode = (search_mode or settings.KEYWORD_SEARCH_MODE).lower()
        if mode not in {"tsvector", "trigram", "tsvector_trgm"}:
            raise ValueError(f"不支持的关键词检索模式：{mode}")

        common = [
            DocumentChunk.is_active.is_(True),
            DocumentChunk.chunk_level == "child",
        ]
        if document_ids is not None:
            common.append(DocumentChunk.document_id.in_(document_ids))
        if tenant_id is not None:
            common.append(DocumentChunk.tenant_id == tenant_id)

        ts_rows: list[tuple] = []
        trigram_rows: list[tuple] = []
        if mode in {"tsvector", "tsvector_trgm"}:
            ts_query = func.websearch_to_tsquery("simple", query_text)
            ts_rank = func.ts_rank_cd(DocumentChunk.content_tsv, ts_query)
            ts_stmt = (
                select(DocumentChunk, ts_rank.label("tsvector_score"))
                .where(*common, DocumentChunk.content_tsv.op("@@")(ts_query))
                .order_by(ts_rank.desc(), DocumentChunk.id.asc())
                .limit(top_k)
            )
            started = time.perf_counter()
            try:
                ts_rows = list((await self.db.execute(ts_stmt)).all())  # type: ignore[arg-type]
            except Exception:
                metrics.incr("keyword_search_total", source="tsvector", status="error")
                raise
            finally:
                metrics.observe_ms(
                    "keyword_tsvector_latency", (time.perf_counter() - started) * 1000
                )
            metrics.incr(
                "keyword_search_total", source="tsvector", status="ok" if ts_rows else "empty"
            )
            metrics.incr("tsvector_candidate_count", value=len(ts_rows))

        if mode in {"trigram", "tsvector_trgm"}:
            trigram_score = func.word_similarity(query_text, DocumentChunk.content)
            trigram_stmt = (
                select(DocumentChunk, trigram_score.label("trigram_score"))
                .where(
                    *common,
                    trigram_score
                    >= (
                        settings.TRGM_WORD_SIMILARITY_THRESHOLD
                        if trigram_threshold is None
                        else trigram_threshold
                    ),
                )
                .order_by(trigram_score.desc(), DocumentChunk.id.asc())
                .limit(top_k)
            )
            started = time.perf_counter()
            try:
                trigram_rows = list((await self.db.execute(trigram_stmt)).all())  # type: ignore[arg-type]
            except Exception:
                metrics.incr("keyword_search_total", source="trigram", status="error")
                if mode == "tsvector_trgm" and ts_rows:
                    metrics.incr("keyword_search_total", source="fallback", status="ok")
                    trigram_rows = []
                else:
                    raise
            finally:
                metrics.observe_ms(
                    "keyword_trigram_latency", (time.perf_counter() - started) * 1000
                )
            metrics.incr(
                "keyword_search_total", source="trigram", status="ok" if trigram_rows else "empty"
            )
            metrics.incr("trigram_candidate_count", value=len(trigram_rows))

        merged: dict[int, dict] = {}
        for chunk, score in ts_rows:
            merged[chunk.id] = {
                "chunk": chunk,
                "tsvector_score": float(score),
                "trigram_score": 0.0,
                "keyword_source": "tsvector",
            }
        for chunk, score in trigram_rows:
            current = merged.setdefault(
                chunk.id,
                {
                    "chunk": chunk,
                    "tsvector_score": 0.0,
                    "trigram_score": 0.0,
                    "keyword_source": "trigram",
                },
            )
            current["trigram_score"] = float(score)
            if current["trigram_score"] > current["tsvector_score"]:
                current["keyword_source"] = "trigram"

        result = []
        for item in merged.values():
            item["keyword_score"] = max(item["tsvector_score"], item["trigram_score"])
            result.append(item)
        result.sort(
            key=lambda item: (
                -item["keyword_score"],
                0 if item["keyword_source"] == "tsvector" else 1,
                -item["trigram_score"],
                item["chunk"].id,
            )
        )
        metrics.incr("keyword_candidate_count", value=len(result[:top_k]))
        return result[:top_k]

    async def update_embedding(self, chunk_id: int, embedding: list[float]) -> None:
        """更新单个切片的向量嵌入"""
        chunk = await self.db.get(DocumentChunk, chunk_id)
        if chunk:
            chunk.embedding = embedding  # type: ignore[assignment]
            await self.db.flush()

    async def update_embeddings_batch(
        self, chunk_ids: list[int], embeddings: list[list[float]]
    ) -> None:
        """批量更新切片向量嵌入"""
        for chunk_id, emb in zip(chunk_ids, embeddings, strict=True):
            chunk = await self.db.get(DocumentChunk, chunk_id)
            if chunk:
                chunk.embedding = emb  # type: ignore[assignment]
        await self.db.flush()

    async def get_chunks_by_document_ids(
        self, document_ids: list[int], limit: int = 100
    ) -> list[DocumentChunk]:
        """批量获取多个文档的切片"""
        query = (
            select(DocumentChunk)
            .where(DocumentChunk.document_id.in_(document_ids))
            .order_by(DocumentChunk.document_id, DocumentChunk.chunk_index)
            .limit(limit)
        )
        result = await self.db.execute(query)
        return list(result.scalars().all())

    # ─── 软删除联动：切片停用/激活（P2-3）───

    async def deactivate_by_document(self, document_id: int) -> int:
        """把某个文档的切片移出检索（软删除）"""
        return await self._set_active([document_id], False)

    async def deactivate_by_document_ids(self, document_ids: list[int]) -> int:
        """批量移出检索"""
        return await self._set_active(document_ids, False)

    async def activate_by_document(self, document_id: int) -> int:
        """恢复某个文档的切片到检索范围"""
        return await self._set_active([document_id], True)

    async def activate_by_document_ids(self, document_ids: list[int]) -> int:
        """批量恢复"""
        return await self._set_active(document_ids, True)

    async def _set_active(self, document_ids: list[int], active: bool) -> int:
        """批量更新 is_active，返回影响行数（空列表直接返回，避免全表更新）"""
        if not document_ids:
            return 0
        for document_id in sorted(set(document_ids)):
            await self.lock_document(document_id)
        from sqlalchemy import update

        result = await self.db.execute(
            update(DocumentChunk)
            .where(DocumentChunk.document_id.in_(document_ids))
            .values(is_active=active)
        )
        await self.db.flush()
        return int(getattr(result, "rowcount", 0) or 0)
