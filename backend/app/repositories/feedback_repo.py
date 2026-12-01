"""
 用户反馈数据访问层（P2-12）
"""

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.feedback import Feedback


class FeedbackRepository:
    """反馈 Repository"""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def create(self, **kwargs) -> Feedback:
        feedback = Feedback(**kwargs)
        self.db.add(feedback)
        await self.db.flush()
        await self.db.refresh(feedback)
        return feedback

    async def list_by_user(self, user_id: int, limit: int = 20) -> list[Feedback]:
        result = await self.db.execute(
            select(Feedback)
            .where(Feedback.user_id == user_id)
            .order_by(Feedback.id.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def list_all(
        self, max_rating: int | None = None, skip: int = 0, limit: int = 50
    ) -> tuple[list[Feedback], int]:
        """管理端分页；`max_rating` 用于只看差评（<= 2 星）"""
        conditions = []
        if max_rating is not None:
            conditions.append(Feedback.rating <= max_rating)

        count_query = select(func.count(Feedback.id))
        query = select(Feedback)
        for cond in conditions:
            count_query = count_query.where(cond)
            query = query.where(cond)

        total = (await self.db.execute(count_query)).scalar_one()
        result = await self.db.execute(
            query.order_by(Feedback.id.desc()).offset(skip).limit(limit)
        )
        return list(result.scalars().all()), total

    async def summary(self) -> dict[str, float | int]:
        """聚合：总数 / 平均分 / 差评数（Dashboard 与周报都用得上）"""
        row = (
            await self.db.execute(
                select(
                    func.count(Feedback.id),
                    func.avg(Feedback.rating),
                    func.sum(case((Feedback.rating <= 2, 1), else_=0)),
                )
            )
        ).one()
        total = int(row[0] or 0)
        average = round(float(row[1]), 2) if row[1] is not None else 0.0
        low = int(row[2] or 0)
        return {"total": total, "average_rating": average, "low_rating_count": low}
