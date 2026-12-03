"""
Document + DocumentChunk — 跨数据库模型

Document 继承 MySQLBase    → 存在 MySQL（业务数据）
DocumentChunk 继承 PostgreSQLBase → 存在 PostgreSQL（向量数据）

"""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

# 同时导入两个 Base，分别用于两个数据库
from app.database.base import MySQLBase, PostgreSQLBase
from app.utils.datetime_utils import utc_now

# 可选导入 pgvector Vector 类型
# 如果未安装 pgvector 包，则回退到 Text 类型存储向量（JSON 字符串）
try:
    from pgvector.sqlalchemy import Vector

    _HAS_PGVECTOR = True
except ImportError:
    Vector = None
    _HAS_PGVECTOR = False


class Document(MySQLBase):
    """
    上传的文档（MySQL）

    只存文档的元信息（文件名、大小、状态等），
    实际文本内容存在 DocumentChunk 的切片中。
    """

    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # ondelete="CASCADE" → 数据库级别的级联删除
    # 当 knowledge_bases 表中的记录被删除时，自动删除这个文档
    knowledge_base_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("knowledge_bases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="所属知识库ID",
    )
    tenant_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("tenants.id"),
        nullable=True,
        index=True,
        comment="所属租户ID（历史直写数据可为空）",
    )
    access_scope: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="private",
        index=True,
    )
    document_version: Mapped[str] = mapped_column(String(40), nullable=False, default="1")

    filename: Mapped[str] = mapped_column(String(255), nullable=False, comment="原始文件名")
    file_type: Mapped[str] = mapped_column(
        String(20), nullable=False, comment="文件类型：pdf/docx/md/txt"
    )
    file_size: Mapped[int] = mapped_column(Integer, nullable=False, comment="文件大小（字节）")
    file_path: Mapped[str] = mapped_column(String(255), nullable=False, comment="服务器存储路径")

    # 状态字段 — 跟踪文档处理进度
    # pending → processing → completed / failed
    # index=True → 经常按状态查询（如查询所有处理失败的文档）
    status: Mapped[str] = mapped_column(
        String(20),
        default="pending",
        index=True,
        comment="状态：pending/processing/completed/failed",
    )
    chunk_count: Mapped[int] = mapped_column(Integer, default=0, comment="切片数量")

    # 最近一次处理失败的原因（成功时清空）。
    # 之前失败原因只写进响应和日志，过几天回看就只知道"failed"、不知道为什么（P0-1 遗留）。
    error_message: Mapped[str | None] = mapped_column(
        Text, nullable=True, comment="最近一次处理失败的原因（成功后清空）"
    )
    parse_error_code: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True, comment="结构化解析错误码"
    )
    parse_warnings: Mapped[dict | None] = mapped_column(
        JSON, nullable=True, comment="解析警告和来源"
    )
    parser_version: Mapped[str | None] = mapped_column(
        String(32), nullable=True, comment="解析器名称和版本"
    )

    # 文件内容 sha256，用于同一知识库内的内容去重：
    # 同一份文件反复上传会重复切片、重复消耗 embedding 费用（P0-8 遗留）。
    file_hash: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True, comment="文件内容 sha256（用于同库去重）"
    )

    # ─── 异步处理租约（A1）───
    # 上传只落盘 + 建 pending 记录就返回，解析/切片/embedding 由后台 Worker 处理。
    # 租约用于：① 防多 Worker 抢同一文档 ② Worker 崩溃后按过期时间回收。
    lease_owner: Mapped[str | None] = mapped_column(
        String(64), nullable=True, comment="当前处理该文档的 Worker 标识"
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, index=True, comment="租约到期时间（过期可被回收）"
    )
    queued_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, comment="进入待处理队列的时间"
    )
    worker_attempts: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False, comment="后台处理尝试次数（防无限重试）"
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, nullable=False, comment="创建时间（UTC）"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
        comment="更新时间（UTC）",
    )

    # 关系
    knowledge_base = relationship("KnowledgeBase", back_populates="documents")

    def __repr__(self) -> str:
        return f"<Document(id={self.id}, filename='{self.filename}')>"

    # 软删除（P2-3）：非空 = 已删除；切片通过 is_active 一起失效
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, index=True, comment="软删除时间（NULL=未删除）"
    )


class DocumentChunk(PostgreSQLBase):
    """
    文档切片 + 向量嵌入（PostgreSQL + pgvector）

    这个表继承的是 PostgreSQLBase
    它存储在 PostgreSQL 中，为了使用 pgvector 插件做向量相似度检索。

    这个表没有 ForeignKey，因为 Document 在 MySQL 中，
    跨数据库无法建立数据库级的外键约束。
    """

    __tablename__ = "document_chunks"
    __table_args__ = (
        Index(
            "ix_document_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
            postgresql_with={"m": 16, "ef_construction": 64},
        ),
        Index(
            "ix_document_chunks_content_tsv",
            "content_tsv",
            postgresql_using="gin",
        ),
        Index(
            "ix_document_chunks_content_trgm",
            "content",
            postgresql_using="gin",
            postgresql_ops={"content": "gin_trgm_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # document_id 是普通 Integer 而不是 ForeignKey
    # 原因：Document 在 MySQL，DocumentChunk 在 PostgreSQL
    # 跨数据库无法建立 FK，只能由应用层保证数据一致性
    document_id: Mapped[int] = mapped_column(
        Integer, index=True, nullable=False, comment="所属文档ID（跨库引用，无FK约束）"
    )
    parent_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("document_chunks.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
        comment="父块ID（NULL=历史切片或父块）",
    )
    chunk_level: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="child",
        index=True,
        comment="切片层级：parent/child",
    )
    token_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, comment="估算 token 数"
    )
    tenant_id: Mapped[int | None] = mapped_column(
        Integer, index=True, nullable=True, comment="所属租户ID（跨库复制，旧数据回填前可为空）"
    )
    knowledge_base_id: Mapped[int | None] = mapped_column(
        Integer, index=True, nullable=True, comment="所属知识库ID（跨库复制）"
    )
    chunk_index: Mapped[int] = mapped_column(
        Integer, default=0, comment="切片序号（文档内的第几个切片）"
    )
    page_no: Mapped[int | None] = mapped_column(
        Integer, nullable=True, index=True, comment="来源页码"
    )
    section_path: Mapped[str | None] = mapped_column(Text, nullable=True, comment="来源章节路径")
    chunk_type: Mapped[str] = mapped_column(
        String(30), nullable=False, default="text", index=True, comment="切片类型：text/table/ocr"
    )
    access_scope: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="private",
        index=True,
        comment="访问范围快照：private/tenant",
    )
    document_version: Mapped[str] = mapped_column(
        String(40), nullable=False, default="1", comment="文档版本快照"
    )

    content: Mapped[str] = mapped_column(Text, nullable=False, comment="切片文本内容")
    content_tsv: Mapped[Any | None] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('simple', coalesce(content, ''))", persisted=True),
        nullable=True,
        comment="PostgreSQL 全文检索向量",
    )

    # 是否参与检索（P2-3）：切片在 PG、文档在 MySQL，跨库无法 join，
    # 所以用同库标记表达"所属文档已软删除"，恢复时置回 true。
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
        index=True,
        comment="是否参与检索（软删除时置 false）",
    )

    # embedding — 向量嵌入字段（pgvector Vector 类型）
    # pgvector 的 Vector 类型提供了 余弦相似度/欧氏距离 等运算能力
    # 如果 pgvector 不可用，降级为 Text 类型存储 JSON 数组
    if _HAS_PGVECTOR:
        from app.core.config import settings

        embedding: Mapped[list[float] | None] = mapped_column(
            Vector(settings.EMBEDDING_DIMENSION), nullable=True, comment="向量嵌入"
        )
    else:  # pragma: no cover - 只有未装 pgvector 的环境才会走这里
        embedding = mapped_column(  # type: ignore[assignment]
            Text, nullable=True, comment="向量嵌入（未安装 pgvector，使用 Text 降级存储）"
        )

    # JSON 字段 — 灵活存储扩展信息
    # JSON 字段的好处：不需要为每种文档类型建不同的表
    # 注意：字段名用 extra_meta 而非 metadata，
    # 因为 metadata 是 SQLAlchemy DeclarativeBase 的保留属性
    extra_meta: Mapped[dict | None] = mapped_column(
        JSON, nullable=True, comment="额外元数据（如页码、章节标题等）"
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, nullable=False, comment="创建时间（UTC）"
    )

    def __repr__(self) -> str:
        return f"<DocumentChunk(id={self.id}, doc_id={self.document_id}, idx={self.chunk_index})>"
