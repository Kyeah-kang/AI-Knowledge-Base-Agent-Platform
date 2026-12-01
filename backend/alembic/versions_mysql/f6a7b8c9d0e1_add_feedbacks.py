"""add feedbacks table (P2-12)

Revision ID: f6a7b8c9d0e1
Revises: d4e5f6a7b8c9
Create Date: 2026-11-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f6a7b8c9d0e1"
down_revision: str | None = "d4e5f6a7b8c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "feedbacks",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False, comment="反馈者"),
        sa.Column("session_id", sa.Integer(), nullable=True, comment="关联会话（可空）"),
        sa.Column("message_id", sa.Integer(), nullable=True, comment="关联消息（可空）"),
        sa.Column("rating", sa.Integer(), nullable=False, comment="评分 1-5 星"),
        sa.Column("comment", sa.Text(), nullable=True, comment="文字反馈"),
        sa.Column("created_at", sa.DateTime(), nullable=False, comment="反馈时间（UTC）"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("feedbacks", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_feedbacks_user_id"), ["user_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_feedbacks_session_id"), ["session_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_feedbacks_created_at"), ["created_at"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("feedbacks", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_feedbacks_created_at"))
        batch_op.drop_index(batch_op.f("ix_feedbacks_session_id"))
        batch_op.drop_index(batch_op.f("ix_feedbacks_user_id"))
    op.drop_table("feedbacks")
