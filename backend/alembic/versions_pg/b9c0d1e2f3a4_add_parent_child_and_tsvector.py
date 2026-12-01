"""add parent-child chunks and PostgreSQL full-text search"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b9c0d1e2f3a4"
down_revision: str | None = "a8b9c0d1e2f3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "document_chunks",
        sa.Column("parent_id", sa.Integer(), nullable=True, comment="父块ID（NULL=历史切片或父块）"),
    )
    op.add_column(
        "document_chunks",
        sa.Column("chunk_level", sa.String(length=20), nullable=False, server_default="child", comment="切片层级：parent/child"),
    )
    op.add_column(
        "document_chunks",
        sa.Column("token_count", sa.Integer(), nullable=False, server_default="0", comment="估算 token 数"),
    )
    op.add_column(
        "document_chunks",
        sa.Column(
            "content_tsv",
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('simple', coalesce(content, ''))", persisted=True),
            nullable=True,
            comment="PostgreSQL 全文检索向量",
        ),
    )
    op.create_index("ix_document_chunks_parent_id", "document_chunks", ["parent_id"])
    op.create_index("ix_document_chunks_chunk_level", "document_chunks", ["chunk_level"])
    op.create_index("ix_document_chunks_content_tsv", "document_chunks", ["content_tsv"], postgresql_using="gin")
    op.create_foreign_key(
        "fk_document_chunks_parent_id",
        "document_chunks",
        "document_chunks",
        ["parent_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.alter_column("document_chunks", "chunk_level", server_default=None)
    op.alter_column("document_chunks", "token_count", server_default=None)
    op.execute(
        "UPDATE document_chunks SET token_count = GREATEST(1, length(content)) "
        "WHERE token_count = 0"
    )


def downgrade() -> None:
    op.drop_constraint("fk_document_chunks_parent_id", "document_chunks", type_="foreignkey")
    op.drop_index("ix_document_chunks_content_tsv", table_name="document_chunks")
    op.drop_index("ix_document_chunks_chunk_level", table_name="document_chunks")
    op.drop_index("ix_document_chunks_parent_id", table_name="document_chunks")
    op.drop_column("document_chunks", "content_tsv")
    op.drop_column("document_chunks", "token_count")
    op.drop_column("document_chunks", "chunk_level")
    op.drop_column("document_chunks", "parent_id")
