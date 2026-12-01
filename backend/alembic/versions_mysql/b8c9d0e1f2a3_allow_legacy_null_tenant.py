"""allow legacy direct ORM writes to omit tenant metadata"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b8c9d0e1f2a3"
down_revision: str | None = "a7b8c9d0e1f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 应用入口始终写入 tenant_id。这里只为历史脚本和旧 ORM 直写保留兼容，
    # 检索层会拒绝 NULL tenant 的切片，避免它们跨租户暴露。
    with op.batch_alter_table("knowledge_bases") as batch_op:
        batch_op.alter_column("tenant_id", existing_type=sa.Integer(), nullable=True)
    with op.batch_alter_table("documents") as batch_op:
        batch_op.alter_column("tenant_id", existing_type=sa.Integer(), nullable=True)


def downgrade() -> None:
    # 只有完成历史数据回填后才能安全收紧为 NOT NULL。
    with op.batch_alter_table("documents") as batch_op:
        batch_op.alter_column("tenant_id", existing_type=sa.Integer(), nullable=False)
    with op.batch_alter_table("knowledge_bases") as batch_op:
        batch_op.alter_column("tenant_id", existing_type=sa.Integer(), nullable=False)
