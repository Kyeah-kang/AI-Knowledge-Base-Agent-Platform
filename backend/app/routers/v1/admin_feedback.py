"""
 管理端反馈视图（P2-12）：差评优先，方便形成闭环
"""

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_db
from app.models.user import User
from app.routers.v1 import get_current_admin
from app.services.feedback_service import FeedbackService

router = APIRouter(prefix="/admin/feedbacks", tags=["管理端"])


class FeedbackItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    session_id: int | None
    message_id: int | None
    rating: int
    comment: str | None
    created_at: datetime


class FeedbackPage(BaseModel):
    items: list[FeedbackItem]
    total: int


class FeedbackSummary(BaseModel):
    total: int
    average_rating: float
    low_rating_count: int


@router.get(
    "",
    response_model=FeedbackPage,
    summary="反馈列表（可按最高星级筛选出差评）",
)
async def list_feedback(
    max_rating: int | None = Query(None, ge=1, le=5, description="只看 <= 该星级，例如 2 = 差评"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> FeedbackPage:
    service = FeedbackService(db)
    items, total = await service.list_all(max_rating=max_rating, skip=skip, limit=limit)
    return FeedbackPage(
        items=[FeedbackItem.model_validate(item) for item in items], total=total
    )


@router.get(
    "/summary",
    response_model=FeedbackSummary,
    summary="反馈聚合指标",
)
async def feedback_summary(
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> FeedbackSummary:
    service = FeedbackService(db)
    data = await service.summary()
    return FeedbackSummary(**data)  # type: ignore[arg-type]
