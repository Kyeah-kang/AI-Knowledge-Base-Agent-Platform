"""add soft delete columns and audit_logs table (P2-3)

Revision ID: d4e5f6a7b8c9
Revises: b1a2c3d4e5f6
Create Date: 2026-11-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d4e5f6a7b8c9"
down_revision: str | None = "b1a2c3d4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. 软删除列（NULL = 未删除）
    with op.batch_alter_table("knowledge_bases", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "deleted_at",
                sa.DateTime(),
                nullable=True,
                comment="软删除时间（NULL=未删除）",
            )
        )
        batch_op.create_index(
            batch_op.f("ix_knowledge_bases_deleted_at"), ["deleted_at"], unique=False
        )

    with op.batch_alter_table("documents", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "deleted_at",
                sa.DateTime(),
                nullable=True,
                comment="软删除时间（NULL=未删除）",
            )
        )
        batch_op.create_index(
            batch_op.f("ix_documents_deleted_at"), ["deleted_at"], unique=False
        )

    # 2. 审计日志表
    op.create_table(
        "audit_logs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True, comment="操作者用户ID（不加外键）"),
        sa.Column("username", sa.String(length=64), nullable=True, comment="操作者用户名（冗余快照）"),
        sa.Column("action", sa.String(length=64), nullable=False, comment="动作标识"),
        sa.Column("resource_type", sa.String(length=32), nullable=True, comment="资源类型"),
        sa.Column("resource_id", sa.Integer(), nullable=True, comment="资源ID"),
        sa.Column("detail", sa.JSON(), nullable=True, comment="动作详情（含删除前快照）"),
        sa.Column("ip", sa.String(length=64), nullable=True, comment="来源 IP"),
        sa.Column("request_id", sa.String(length=64), nullable=True, comment="请求ID"),
        sa.Column("created_at", sa.DateTime(), nullable=False, comment="发生时间（UTC）"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("audit_logs", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_audit_logs_user_id"), ["user_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_audit_logs_action"), ["action"], unique=False)
        batch_op.create_index(
            batch_op.f("ix_audit_logs_resource_type"), ["resource_type"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_audit_logs_created_at"), ["created_at"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("audit_logs", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_audit_logs_created_at"))
        batch_op.drop_index(batch_op.f("ix_audit_logs_resource_type"))
        batch_op.drop_index(batch_op.f("ix_audit_logs_action"))
        batch_op.drop_index(batch_op.f("ix_audit_logs_user_id"))
    op.drop_table("audit_logs")

    with op.batch_alter_table("documents", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_documents_deleted_at"))
        batch_op.drop_column("deleted_at")

    with op.batch_alter_table("knowledge_bases", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_knowledge_bases_deleted_at"))
        batch_op.drop_column("deleted_at")
