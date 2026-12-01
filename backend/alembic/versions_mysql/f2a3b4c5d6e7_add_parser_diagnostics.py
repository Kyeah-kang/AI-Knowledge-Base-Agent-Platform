"""add structured parser diagnostics to documents"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f2a3b4c5d6e7"
down_revision: str | None = "e1f2a3b4c5d6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("documents") as batch_op:
        batch_op.add_column(
            sa.Column("parse_error_code", sa.String(length=64), nullable=True, comment="结构化解析错误码")
        )
        batch_op.add_column(
            sa.Column("parse_warnings", sa.JSON(), nullable=True, comment="解析警告和来源")
        )
        batch_op.add_column(
            sa.Column("parser_version", sa.String(length=32), nullable=True, comment="解析器名称和版本")
        )
        batch_op.create_index("ix_documents_parse_error_code", ["parse_error_code"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("documents") as batch_op:
        batch_op.drop_index("ix_documents_parse_error_code")
        batch_op.drop_column("parser_version")
        batch_op.drop_column("parse_warnings")
        batch_op.drop_column("parse_error_code")
