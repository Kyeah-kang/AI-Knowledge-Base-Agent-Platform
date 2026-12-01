"""
 用户反馈服务（P2-12）
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.feedback import Feedback
from app.repositories.feedback_repo import FeedbackRepository


class FeedbackService:
    """创建与查询用户反馈"""

    def __init__(self, db: AsyncSession):
        self.repo = FeedbackRepository(db)

    async def create(
        self,
        user_id: int,
        rating: int,
        comment: str | None = None,
        session_id: int | None = None,
        message_id: int | None = None,
    ) -> Feedback:
        return await self.repo.create(
            user_id=user_id,
            rating=rating,
            comment=comment,
            session_id=session_id,
            message_id=message_id,
        )

    async def list_mine(self, user_id: int, limit: int = 20) -> list[Feedback]:
        return await self.repo.list_by_user(user_id, limit)

    async def list_all(
        self, max_rating: int | None = None, skip: int = 0, limit: int = 50
    ) -> tuple[list[Feedback], int]:
        return await self.repo.list_all(max_rating=max_rating, skip=skip, limit=limit)

    async def summary(self) -> dict[str, float | int]:
        return await self.repo.summary()
