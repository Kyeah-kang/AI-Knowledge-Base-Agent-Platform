"""
 用户反馈接口（P2-12）

反馈闭环的三段：
  1. 用户提交（本文件 POST /feedbacks）
  2. 用户回看自己的反馈（GET /feedbacks/mine）
  3. 管理端看聚合与差评（/admin/feedbacks，见 admin.py）
"""

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_db
from app.models.user import User
from app.routers.v1 import get_current_user
from app.services.feedback_service import FeedbackService

router = APIRouter(prefix="/feedbacks", tags=["用户反馈"])


class FeedbackCreate(BaseModel):
    """提交反馈"""

    rating: int = Field(ge=1, le=5, description="评分：1-5 星")
    comment: str | None = Field(default=None, max_length=2000, description="文字反馈")
    session_id: int | None = Field(default=None, description="关联会话（可空）")
    message_id: int | None = Field(default=None, description="关联消息（可空）")


class FeedbackResponse(BaseModel):
    """反馈记录"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    session_id: int | None
    message_id: int | None
    rating: int
    comment: str | None
    created_at: datetime


@router.post(
    "",
    response_model=FeedbackResponse,
    summary="提交反馈",
    description="对某次回答或整体体验打分（1-5 星），可附文字说明。",
)
async def create_feedback(
    payload: FeedbackCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FeedbackResponse:
    """提交一条反馈"""
    service = FeedbackService(db)
    feedback = await service.create(
        user_id=current_user.id,
        rating=payload.rating,
        comment=payload.comment,
        session_id=payload.session_id,
        message_id=payload.message_id,
    )
    await db.commit()
    return FeedbackResponse.model_validate(feedback)


@router.get(
    "/mine",
    response_model=list[FeedbackResponse],
    summary="我提交过的反馈",
)
async def list_my_feedback(
    limit: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[FeedbackResponse]:
    """只返回当前用户自己的反馈（不暴露他人数据）"""
    service = FeedbackService(db)
    items = await service.list_mine(current_user.id, limit=limit)
    return [FeedbackResponse.model_validate(item) for item in items]
