"""
 AuditLog 模型 — 操作审计（P2-3）

为什么需要审计表：
  "谁在什么时候删了什么" 是排障和合规的第一手证据。
  软删除解决"数据还在"，审计解决"是谁干的、之前的快照是什么"。

设计取舍：
  - user_id 用普通 Integer（不加外键）：用户被删后审计记录必须仍然存在。
  - username 冗余存一份：用户改名/删除后，日志仍能还原出当时的身份。
  - detail 用 JSON：不同动作关心的"before 快照"结构不同，不值得为每种动作建表。
"""

from datetime import datetime

from sqlalchemy import JSON, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import MySQLBase
from app.utils.datetime_utils import utc_now


class AuditLog(MySQLBase):
    """一条操作审计记录"""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    # 操作者（可能为空：系统动作）
    user_id: Mapped[int | None] = mapped_column(
        Integer, nullable=True, index=True, comment="操作者用户ID（不加外键）"
    )
    username: Mapped[str | None] = mapped_column(
        String(64), nullable=True, comment="操作者用户名（冗余快照）"
    )

    # 做了什么
    action: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True
    )
    resource_type: Mapped[str | None] = mapped_column(
        String(32), nullable=True, index=True, comment="资源类型"
    )
    resource_id: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="资源ID"
    )

    # 上下文
    detail: Mapped[dict | None] = mapped_column(
        JSON, nullable=True, comment="动作详情（含删除前快照）"
    )
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="来源 IP")
    request_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True, comment="请求ID"
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, nullable=False, index=True, comment="发生时间（UTC）"
    )

    def __repr__(self) -> str:
        return f"<AuditLog(id={self.id}, action='{self.action}', user={self.username})>"
