"""remove redundant tenant slug index"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c9d0e1f2a3b4"
down_revision: str | None = "b8c9d0e1f2a3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if op.get_context().as_sql:
        return
    indexes = sa.inspect(op.get_bind()).get_indexes("tenants")
    if any(index["name"] == "ix_tenants_slug" for index in indexes):
        op.drop_index("ix_tenants_slug", table_name="tenants")


def downgrade() -> None:
    op.create_index("ix_tenants_slug", "tenants", ["slug"], unique=True)
