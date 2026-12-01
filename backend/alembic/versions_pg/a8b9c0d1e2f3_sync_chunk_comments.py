"""synchronize document chunk metadata comments"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a8b9c0d1e2f3"
down_revision: str | None = "f7a8b9c0d1e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("document_chunks", "tenant_id", existing_type=sa.Integer(), comment="所属租户ID（跨库复制，旧数据回填前可为空）")
    op.alter_column("document_chunks", "knowledge_base_id", existing_type=sa.Integer(), comment="所属知识库ID（跨库复制）")
    op.alter_column("document_chunks", "page_no", existing_type=sa.Integer(), comment="来源页码")
    op.alter_column("document_chunks", "section_path", existing_type=sa.Text(), comment="来源章节路径")
    op.alter_column("document_chunks", "chunk_type", existing_type=sa.String(length=30), comment="切片类型：text/table/ocr")
    op.alter_column("document_chunks", "access_scope", existing_type=sa.String(length=20), comment="访问范围快照：private/tenant")
    op.alter_column("document_chunks", "document_version", existing_type=sa.String(length=40), comment="文档版本快照")


def downgrade() -> None:
    pass
