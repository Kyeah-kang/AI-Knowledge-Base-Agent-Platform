"""add is_active to document_chunks (P2-3)

为什么需要它：
  切片在 PostgreSQL、文档在 MySQL，**跨库无法 JOIN**，
  所以"这个切片属于已删除的文档吗"没法在 SQL 里查。
  用同库标记 is_active 解决：软删除时置 false，恢复时置 true，
  检索时只查 is_active = true 的切片。

Revision ID: e5f6a7b8c9d0
Revises: c2b3d4e5f6a7
Create Date: 2026-11-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e5f6a7b8c9d0"
down_revision: str | None = "c2b3d4e5f6a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "document_chunks",
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
            comment="是否参与检索（软删除时置 false）",
        ),
    )
    op.create_index(
        "ix_document_chunks_is_active", "document_chunks", ["is_active"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_document_chunks_is_active", table_name="document_chunks")
    op.drop_column("document_chunks", "is_active")
