"""add explicit tenant boundaries and indexed access metadata (P0-1)

历史兼容策略：已有用户各自获得一个默认租户，原 owner_id 继续表示资源所有者。
跨用户共享需要显式建立 TenantMembership，不能通过猜测 user_id 组成租户。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7b8c9d0e1f2"
down_revision: str | None = "f6a7b8c9d0e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tenants",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("slug", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
    )

    op.create_table(
        "tenant_memberships",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=30), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "user_id", name="uq_tenant_memberships_tenant_user"),
    )
    op.create_index("ix_tenant_memberships_tenant_id", "tenant_memberships", ["tenant_id"])
    op.create_index("ix_tenant_memberships_user_id", "tenant_memberships", ["user_id"])
    op.create_index("ix_tenant_memberships_is_active", "tenant_memberships", ["is_active"])

    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(sa.Column("default_tenant_id", sa.Integer(), nullable=True, comment="用户默认租户"))
        batch_op.create_index("ix_users_default_tenant_id", ["default_tenant_id"])
        batch_op.create_foreign_key(
            "fk_users_default_tenant_id", "tenants", ["default_tenant_id"], ["id"], ondelete="SET NULL"
        )

    # 每个历史用户先得到一个同名兼容租户。这个映射可在后续组织合并时迁移，
    # 但不会把 owner_id 永久当成 tenant_id。
    op.execute(
        "INSERT INTO tenants (name, slug, created_at) "
        "SELECT CONCAT('用户 ', id, ' 的组织'), CONCAT('user-', id), UTC_TIMESTAMP() FROM users"
    )
    op.execute(
        "UPDATE users u JOIN tenants t ON t.slug = CONCAT('user-', u.id) "
        "SET u.default_tenant_id = t.id"
    )
    op.execute(
        "INSERT INTO tenant_memberships (tenant_id, user_id, role, is_active, created_at) "
        "SELECT t.id, u.id, 'owner', 1, UTC_TIMESTAMP() "
        "FROM users u JOIN tenants t ON t.id = u.default_tenant_id"
    )

    with op.batch_alter_table("knowledge_bases") as batch_op:
        batch_op.add_column(sa.Column("tenant_id", sa.Integer(), nullable=True, comment="所属租户ID"))
        batch_op.add_column(
            sa.Column("access_scope", sa.String(length=20), nullable=False, server_default="private", comment="访问范围：private=仅所有者，tenant=租户成员")
        )
        batch_op.create_index("ix_knowledge_bases_tenant_id", ["tenant_id"])
        batch_op.create_index("ix_knowledge_bases_access_scope", ["access_scope"])
    op.execute(
        "UPDATE knowledge_bases kb JOIN users u ON u.id = kb.owner_id "
        "SET kb.tenant_id = u.default_tenant_id"
    )
    with op.batch_alter_table("knowledge_bases") as batch_op:
        batch_op.alter_column("tenant_id", existing_type=sa.Integer(), nullable=False)
        batch_op.create_foreign_key("fk_knowledge_bases_tenant_id", "tenants", ["tenant_id"], ["id"])
        batch_op.alter_column("access_scope", server_default=None)

    with op.batch_alter_table("documents") as batch_op:
        batch_op.add_column(sa.Column("tenant_id", sa.Integer(), nullable=True, comment="所属租户ID"))
        batch_op.add_column(
            sa.Column("access_scope", sa.String(length=20), nullable=False, server_default="private", comment="访问范围：private=仅知识库所有者，tenant=租户成员")
        )
        batch_op.add_column(
            sa.Column("document_version", sa.String(length=40), nullable=False, server_default="1", comment="文档版本标识")
        )
        batch_op.create_index("ix_documents_tenant_id", ["tenant_id"])
        batch_op.create_index("ix_documents_access_scope", ["access_scope"])
    op.execute(
        "UPDATE documents d JOIN knowledge_bases kb ON kb.id = d.knowledge_base_id "
        "SET d.tenant_id = kb.tenant_id"
    )
    with op.batch_alter_table("documents") as batch_op:
        batch_op.alter_column("tenant_id", existing_type=sa.Integer(), nullable=False)
        batch_op.create_foreign_key("fk_documents_tenant_id", "tenants", ["tenant_id"], ["id"])
        batch_op.alter_column("access_scope", server_default=None)
        batch_op.alter_column("document_version", server_default=None)


def downgrade() -> None:
    with op.batch_alter_table("documents") as batch_op:
        batch_op.drop_constraint("fk_documents_tenant_id", type_="foreignkey")
        batch_op.drop_index("ix_documents_access_scope")
        batch_op.drop_index("ix_documents_tenant_id")
        batch_op.drop_column("document_version")
        batch_op.drop_column("access_scope")
        batch_op.drop_column("tenant_id")
    with op.batch_alter_table("knowledge_bases") as batch_op:
        batch_op.drop_constraint("fk_knowledge_bases_tenant_id", type_="foreignkey")
        batch_op.drop_index("ix_knowledge_bases_access_scope")
        batch_op.drop_index("ix_knowledge_bases_tenant_id")
        batch_op.drop_column("access_scope")
        batch_op.drop_column("tenant_id")
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_constraint("fk_users_default_tenant_id", type_="foreignkey")
        batch_op.drop_index("ix_users_default_tenant_id")
        batch_op.drop_column("default_tenant_id")
    op.drop_index("ix_tenant_memberships_is_active", table_name="tenant_memberships")
    op.drop_index("ix_tenant_memberships_user_id", table_name="tenant_memberships")
    op.drop_index("ix_tenant_memberships_tenant_id", table_name="tenant_memberships")
    op.drop_table("tenant_memberships")
    op.drop_table("tenants")
