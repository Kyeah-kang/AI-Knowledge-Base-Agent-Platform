"""
 Feedback 模型 — 用户反馈闭环（P2-12）

为什么单独建表而不是塞进 chat_messages：
  反馈是**用户对答案的评价**，和消息本身的生命周期不同；
  一个人可以对同一条消息改评价（用 upsert 语义），而消息是不可变的。
"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import MySQLBase
from app.utils.datetime_utils import utc_now


class Feedback(MySQLBase):
    """一条用户反馈（1-5 星 + 可选评论）"""

    __tablename__ = "feedbacks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)

    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=False, index=True, comment="反馈者"
    )
    # 关联到会话/消息（可空：允许对整体体验打分）
    session_id: Mapped[int | None] = mapped_column(
        Integer, nullable=True, index=True, comment="关联会话（可空）"
    )
    message_id: Mapped[int | None] = mapped_column(
        Integer, nullable=True, comment="关联消息（可空）"
    )

    rating: Mapped[int] = mapped_column(
        Integer, nullable=False, comment="评分 1-5 星"
    )
    comment: Mapped[str | None] = mapped_column(
        Text, nullable=True, comment="文字反馈"
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, nullable=False, index=True, comment="反馈时间（UTC）"
    )

    def __repr__(self) -> str:
        return f"<Feedback(id={self.id}, rating={self.rating}, user={self.user_id})>"
