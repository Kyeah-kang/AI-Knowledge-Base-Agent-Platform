"""add Agent P1 governance, run, approval and trace tables"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import MEDIUMTEXT

revision: str = "g1a2b3c4d5e6"
down_revision: str | None = "f2a3b4c5d6e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tenant_memberships", sa.Column("department", sa.String(100), nullable=True))
    with op.batch_alter_table("agent_tools") as batch:
        batch.add_column(sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
        batch.add_column(sa.Column("executor_name", sa.String(100), nullable=True))
        batch.add_column(sa.Column("risk_level", sa.String(16), nullable=False, server_default="low"))
        batch.add_column(sa.Column("timeout_ms", sa.Integer(), nullable=False, server_default="15000"))
        batch.add_column(sa.Column("max_output_chars", sa.Integer(), nullable=False, server_default="12000"))
        batch.add_column(sa.Column("requires_confirmation", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch.add_column(sa.Column("allowed_roles", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("allowed_scopes", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("idempotent", sa.Boolean(), nullable=False, server_default=sa.true()))
        batch.add_column(sa.Column("retry_policy", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("schema_history", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("schema_version", sa.Integer(), nullable=False, server_default="1"))
        batch.add_column(sa.Column("created_by", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("updated_by", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("disabled_at", sa.DateTime(), nullable=True))

    tools = sa.table("agent_tools", sa.column("allowed_roles", sa.JSON()),
                     sa.column("allowed_scopes", sa.JSON()), sa.column("retry_policy", sa.JSON()))
    op.execute(tools.update().values(
        allowed_roles=sa.func.JSON_ARRAY(), allowed_scopes=sa.func.JSON_ARRAY(),
        retry_policy=sa.func.JSON_OBJECT(),
    ))
    for name in ("allowed_roles", "allowed_scopes", "retry_policy"):
        op.alter_column("agent_tools", name, existing_type=sa.JSON(), nullable=False)
    op.create_table(
        "agent_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("run_id", sa.String(64), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=True),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("session_id", sa.Integer(), nullable=True),
        sa.Column("request_id", sa.String(64), nullable=True),
        sa.Column("input_summary", sa.Text(), nullable=True),
        sa.Column("prompt_version", sa.String(32), nullable=True),
        sa.Column("model_name", sa.String(100), nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("duration_ms", sa.Float(), nullable=True),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False),
        sa.Column("completion_tokens", sa.Integer(), nullable=False),
        sa.Column("tool_result_chars", sa.Integer(), nullable=False),
        sa.Column("estimated_cost", sa.Float(), nullable=False),
        sa.Column("failure_type", sa.String(64), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id"),
    )
    op.create_index("ix_agent_runs_tenant_id", "agent_runs", ["tenant_id"])
    op.create_index("ix_agent_runs_user_id", "agent_runs", ["user_id"])
    op.create_index("ix_agent_runs_session_id", "agent_runs", ["session_id"])
    op.create_index("ix_agent_runs_request_id", "agent_runs", ["request_id"])
    op.create_index("ix_agent_runs_status", "agent_runs", ["status"])

    op.create_table(
        "agent_tool_calls",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("run_id", sa.String(64), nullable=False),
        sa.Column("sequence_no", sa.Integer(), nullable=False),
        sa.Column("tool_call_id", sa.String(128), nullable=False),
        sa.Column("tool_name", sa.String(100), nullable=False),
        sa.Column("tool_version", sa.Integer(), nullable=False),
        sa.Column("arguments_summary", sa.Text(), nullable=True),
        sa.Column("arguments_hash", sa.String(64), nullable=True),
        sa.Column("result_summary", sa.Text(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("error_type", sa.String(64), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("duration_ms", sa.Float(), nullable=True),
        sa.Column("retry_count", sa.Integer(), nullable=False),
        sa.Column("requires_approval", sa.Boolean(), nullable=False),
        sa.Column("approval_status", sa.String(32), nullable=True),
        sa.Column("idempotency_key", sa.String(128), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_agent_tool_calls_run_id", "agent_tool_calls", ["run_id"])
    op.create_index("ix_agent_tool_calls_tool_name", "agent_tool_calls", ["tool_name"])
    op.create_index("ix_agent_tool_calls_idempotency_key", "agent_tool_calls", ["idempotency_key"], unique=True)

    op.create_table(
        "agent_approvals",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("approval_id", sa.String(64), nullable=False),
        sa.Column("run_id", sa.String(64), nullable=False),
        sa.Column("tool_call_id", sa.String(128), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=True),
        sa.Column("requester_id", sa.Integer(), nullable=True),
        sa.Column("continuation", MEDIUMTEXT(), nullable=True),
        sa.Column("approver_id", sa.Integer(), nullable=True),
        sa.Column("tool_name", sa.String(100), nullable=False),
        sa.Column("arguments_summary", sa.Text(), nullable=True),
        sa.Column("arguments_hash", sa.String(64), nullable=True),
        sa.Column("risk_level", sa.String(16), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("approval_id"),
    )
    op.create_index("ix_agent_approvals_run_id", "agent_approvals", ["run_id"])
    op.create_index("ix_agent_approvals_tenant_id", "agent_approvals", ["tenant_id"])
    op.create_index("ix_agent_approvals_expiration", "agent_approvals", ["status", "expires_at"])


def downgrade() -> None:
    op.drop_column("tenant_memberships", "department")
    op.drop_index("ix_agent_approvals_expiration", table_name="agent_approvals")
    op.drop_index("ix_agent_approvals_tenant_id", table_name="agent_approvals")
    op.drop_index("ix_agent_approvals_run_id", table_name="agent_approvals")
    op.drop_table("agent_approvals")
    op.drop_index("ix_agent_tool_calls_idempotency_key", table_name="agent_tool_calls")
    op.drop_index("ix_agent_tool_calls_tool_name", table_name="agent_tool_calls")
    op.drop_index("ix_agent_tool_calls_run_id", table_name="agent_tool_calls")
    op.drop_table("agent_tool_calls")
    for name in ("ix_agent_runs_status", "ix_agent_runs_request_id", "ix_agent_runs_session_id", "ix_agent_runs_user_id", "ix_agent_runs_tenant_id"):
        op.drop_index(name, table_name="agent_runs")
    op.drop_table("agent_runs")
    with op.batch_alter_table("agent_tools") as batch:
        for name in ("disabled_at", "updated_by", "created_by", "schema_history", "schema_version", "retry_policy", "idempotent", "allowed_scopes", "allowed_roles", "requires_confirmation", "max_output_chars", "timeout_ms", "risk_level", "executor_name", "version"):
            batch.drop_column(name)
