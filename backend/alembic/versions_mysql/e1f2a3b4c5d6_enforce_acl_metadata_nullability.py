"""enforce non-null access metadata after legacy-compatible table rebuild"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e1f2a3b4c5d6"
down_revision: str | None = "d0e1f2a3b4c5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("audit_logs") as batch_op:
        batch_op.alter_column("action", existing_type=sa.String(length=64), nullable=False)
    with op.batch_alter_table("knowledge_bases") as batch_op:
        batch_op.alter_column("access_scope", existing_type=sa.String(length=20), nullable=False)
    with op.batch_alter_table("documents") as batch_op:
        batch_op.alter_column("access_scope", existing_type=sa.String(length=20), nullable=False)
        batch_op.alter_column("document_version", existing_type=sa.String(length=40), nullable=False)


def downgrade() -> None:
    pass
