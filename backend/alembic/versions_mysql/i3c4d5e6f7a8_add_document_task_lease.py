"""add document task lease fields (A1)

Revision ID: i3c4d5e6f7a8
Revises: h2b3c4d5e6f7
Create Date: 2026-12-01

上传异步化：documents 表增加租约字段，供后台 DocumentTaskWorker 领取/回收任务。
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "i3c4d5e6f7a8"
down_revision: str | None = "h2b3c4d5e6f7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("documents", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "lease_owner", sa.String(length=64), nullable=True,
                comment="当前处理该文档的 Worker 标识",
            )
        )
        batch_op.add_column(
            sa.Column(
                "lease_expires_at", sa.DateTime(), nullable=True,
                comment="租约到期时间（过期可被回收）",
            )
        )
        batch_op.add_column(
            sa.Column(
                "queued_at", sa.DateTime(), nullable=True,
                comment="进入待处理队列的时间",
            )
        )
        batch_op.add_column(
            sa.Column(
                "worker_attempts", sa.Integer(), nullable=False, server_default="0",
                comment="后台处理尝试次数（防无限重试）",
            )
        )
        batch_op.create_index(
            batch_op.f("ix_documents_lease_expires_at"), ["lease_expires_at"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("documents", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_documents_lease_expires_at"))
        batch_op.drop_column("worker_attempts")
        batch_op.drop_column("queued_at")
        batch_op.drop_column("lease_expires_at")
        batch_op.drop_column("lease_owner")
