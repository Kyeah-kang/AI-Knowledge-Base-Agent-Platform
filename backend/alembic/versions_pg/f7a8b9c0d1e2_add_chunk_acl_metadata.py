"""add tenant and source metadata to document chunks (P0-1)"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f7a8b9c0d1e2"
down_revision: str | None = "e5f6a7b8c9d0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("document_chunks", sa.Column("tenant_id", sa.Integer(), nullable=True, comment="所属租户ID（跨库复制，旧数据回填前可为空）"))
    op.add_column("document_chunks", sa.Column("knowledge_base_id", sa.Integer(), nullable=True, comment="所属知识库ID（跨库复制）"))
    op.add_column("document_chunks", sa.Column("page_no", sa.Integer(), nullable=True, comment="来源页码"))
    op.add_column("document_chunks", sa.Column("section_path", sa.Text(), nullable=True, comment="来源章节路径"))
    op.add_column(
        "document_chunks",
        sa.Column("chunk_type", sa.String(length=30), nullable=False, server_default="text", comment="切片类型：text/table/ocr"),
    )
    op.add_column(
        "document_chunks",
        sa.Column("access_scope", sa.String(length=20), nullable=False, server_default="private", comment="访问范围快照：private/tenant"),
    )
    op.add_column(
        "document_chunks",
        sa.Column("document_version", sa.String(length=40), nullable=False, server_default="1", comment="文档版本快照"),
    )
    for name, column in (
        ("tenant_id", "tenant_id"),
        ("knowledge_base_id", "knowledge_base_id"),
        ("page_no", "page_no"),
        ("chunk_type", "chunk_type"),
        ("access_scope", "access_scope"),
    ):
        op.create_index(f"ix_document_chunks_{name}", "document_chunks", [column])
    op.alter_column("document_chunks", "chunk_type", server_default=None)
    op.alter_column("document_chunks", "access_scope", server_default=None)
    op.alter_column("document_chunks", "document_version", server_default=None)


def downgrade() -> None:
    for name in ("access_scope", "chunk_type", "page_no", "knowledge_base_id", "tenant_id"):
        op.drop_index(f"ix_document_chunks_{name}", table_name="document_chunks")
    op.drop_column("document_chunks", "document_version")
    op.drop_column("document_chunks", "access_scope")
    op.drop_column("document_chunks", "chunk_type")
    op.drop_column("document_chunks", "section_path")
    op.drop_column("document_chunks", "page_no")
    op.drop_column("document_chunks", "knowledge_base_id")
    op.drop_column("document_chunks", "tenant_id")
