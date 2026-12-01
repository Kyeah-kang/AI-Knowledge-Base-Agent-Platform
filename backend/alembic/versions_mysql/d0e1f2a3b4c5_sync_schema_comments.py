"""synchronize model comments after tenant metadata migration"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d0e1f2a3b4c5"
down_revision: str | None = "c9d0e1f2a3b4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.alter_column(
            "default_tenant_id", existing_type=sa.Integer(), comment="用户默认租户"
        )
    with op.batch_alter_table("knowledge_bases") as batch_op:
        batch_op.alter_column("tenant_id", existing_type=sa.Integer(), comment="所属租户ID（历史直写数据可为空）")
        batch_op.alter_column("access_scope", existing_type=sa.String(length=20), comment="访问范围：private=仅所有者，tenant=租户成员")
    with op.batch_alter_table("documents") as batch_op:
        batch_op.alter_column("tenant_id", existing_type=sa.Integer(), comment="所属租户ID（历史直写数据可为空）")
        batch_op.alter_column("access_scope", existing_type=sa.String(length=20), comment="访问范围：private=仅知识库所有者，tenant=租户成员")
        batch_op.alter_column("document_version", existing_type=sa.String(length=40), comment="文档版本标识")

    with op.batch_alter_table("audit_logs") as batch_op:
        batch_op.alter_column("user_id", existing_type=sa.Integer(), comment="操作者用户ID（不加外键）")
        batch_op.alter_column("action", existing_type=sa.String(length=64), comment="动作标识")
        batch_op.alter_column("resource_type", existing_type=sa.String(length=32), comment="资源类型")
        batch_op.alter_column("detail", existing_type=sa.JSON(), comment="动作详情（含删除前快照）")
        batch_op.alter_column("request_id", existing_type=sa.String(length=64), comment="请求ID")


def downgrade() -> None:
    pass
