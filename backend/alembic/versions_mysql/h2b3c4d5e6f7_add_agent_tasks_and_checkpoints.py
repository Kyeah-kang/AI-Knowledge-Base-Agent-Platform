"""add durable Agent tasks and LangGraph checkpoints"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import MEDIUMBLOB, MEDIUMTEXT

revision: str = "h2b3c4d5e6f7"
down_revision: str | None = "g1a2b3c4d5e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("agent_runs") as batch:
        batch.add_column(sa.Column("task_type", sa.String(24), nullable=False, server_default="interactive"))
        batch.add_column(sa.Column("task_payload", MEDIUMTEXT(), nullable=True))
        batch.add_column(sa.Column("resume_payload", MEDIUMTEXT(), nullable=True))
        batch.add_column(sa.Column("result_summary", sa.Text(), nullable=True))
        batch.add_column(sa.Column("lease_owner", sa.String(64), nullable=True))
        batch.add_column(sa.Column("lease_expires_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("lease_version", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("worker_attempts", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("cancel_requested_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("expires_at", sa.DateTime(), nullable=True))
        batch.create_index("ix_agent_runs_task_type", ["task_type"])
        batch.create_index("ix_agent_runs_lease_expires_at", ["lease_expires_at"])
        batch.create_index("ix_agent_runs_expires_at", ["expires_at"])

    op.create_table(
        "agent_checkpoints",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("thread_id", sa.String(64), nullable=False),
        sa.Column("checkpoint_ns", sa.String(255), nullable=False, server_default=""),
        sa.Column("checkpoint_id", sa.String(128), nullable=False),
        sa.Column("parent_checkpoint_id", sa.String(128), nullable=True),
        sa.Column("checkpoint_type", sa.String(64), nullable=False),
        sa.Column("checkpoint_data", MEDIUMBLOB(), nullable=False),
        sa.Column("metadata_data", MEDIUMBLOB(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("thread_id", "checkpoint_ns", "checkpoint_id", name="uq_agent_checkpoint_identity"),
    )
    op.create_index("ix_agent_checkpoints_thread_created", "agent_checkpoints", ["thread_id", "created_at"])
    op.create_table(
        "agent_checkpoint_writes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("thread_id", sa.String(64), nullable=False),
        sa.Column("checkpoint_ns", sa.String(255), nullable=False, server_default=""),
        sa.Column("checkpoint_id", sa.String(128), nullable=False),
        sa.Column("task_id", sa.String(128), nullable=False),
        sa.Column("task_path", sa.String(512), nullable=False, server_default=""),
        sa.Column("write_index", sa.Integer(), nullable=False),
        sa.Column("channel", sa.String(255), nullable=False),
        sa.Column("value_type", sa.String(64), nullable=False),
        sa.Column("value_data", MEDIUMBLOB(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "thread_id", "checkpoint_ns", "checkpoint_id", "task_id", "write_index",
            name="uq_agent_checkpoint_write_identity",
        ),
    )
    op.create_index("ix_agent_checkpoint_writes_thread_checkpoint", "agent_checkpoint_writes", ["thread_id", "checkpoint_ns", "checkpoint_id"])


def downgrade() -> None:
    op.drop_index("ix_agent_checkpoint_writes_thread_checkpoint", table_name="agent_checkpoint_writes")
    op.drop_table("agent_checkpoint_writes")
    op.drop_index("ix_agent_checkpoints_thread_created", table_name="agent_checkpoints")
    op.drop_table("agent_checkpoints")
    with op.batch_alter_table("agent_runs") as batch:
        batch.drop_index("ix_agent_runs_expires_at")
        batch.drop_index("ix_agent_runs_lease_expires_at")
        batch.drop_index("ix_agent_runs_task_type")
        for column in (
            "expires_at", "cancel_requested_at", "worker_attempts", "lease_version",
            "lease_expires_at", "lease_owner", "result_summary", "resume_payload",
            "task_payload", "task_type",
        ):
            batch.drop_column(column)
