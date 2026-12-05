"""P2-12：用户反馈闭环"""

from __future__ import annotations

import datetime

import pytest

from app.services.feedback_service import FeedbackService


class FakeFeedbackRepo:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    async def create(self, **kwargs):
        from types import SimpleNamespace

        self.rows.append(kwargs)
        return SimpleNamespace(id=len(self.rows), **kwargs)

    async def list_by_user(self, user_id, limit=20):
        return [r for r in self.rows if r["user_id"] == user_id][:limit]

    async def list_all(self, max_rating=None, skip=0, limit=50):
        rows = (
            self.rows if max_rating is None else [r for r in self.rows if r["rating"] <= max_rating]
        )
        return rows[skip : skip + limit], len(rows)

    async def summary(self):
        ratings = [r["rating"] for r in self.rows]
        return {
            "total": len(ratings),
            "average_rating": round(sum(ratings) / len(ratings), 2) if ratings else 0.0,
            "low_rating_count": sum(1 for r in ratings if r <= 2),
        }


@pytest.mark.unit
@pytest.mark.asyncio
async def test_service_records_feedback_fields():
    svc = FeedbackService.__new__(FeedbackService)
    svc.repo = FakeFeedbackRepo()
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    svc.session_repo = SimpleNamespace(verify_owner=AsyncMock(return_value=object()))
    svc.message_repo = SimpleNamespace(get=AsyncMock(return_value=SimpleNamespace(session_id=3)))

    feedback = await svc.create(user_id=7, rating=5, comment="很有用", session_id=3, message_id=11)

    assert feedback.rating == 5
    assert feedback.comment == "很有用"
    assert svc.repo.rows[0]["user_id"] == 7
    assert svc.repo.rows[0]["session_id"] == 3


@pytest.mark.unit
@pytest.mark.asyncio
async def test_service_summary_and_low_rating_filter():
    svc = FeedbackService.__new__(FeedbackService)
    svc.repo = FakeFeedbackRepo()
    await svc.create(user_id=1, rating=5)
    await svc.create(user_id=1, rating=2)
    await svc.create(user_id=2, rating=1)

    summary = await svc.summary()
    assert summary["total"] == 3
    assert summary["average_rating"] == 2.67
    assert summary["low_rating_count"] == 2

    bad_only, total_bad = await svc.list_all(max_rating=2)
    assert total_bad == 2
    assert all(item["rating"] <= 2 for item in bad_only)


@pytest.mark.contract
@pytest.mark.asyncio
async def test_feedback_requires_login(anon_client):
    resp = await anon_client.post("/api/v1/feedbacks", json={"rating": 5})
    assert resp.status_code == 401


@pytest.mark.contract
@pytest.mark.asyncio
async def test_feedback_rating_out_of_range_is_rejected(auth_client):
    resp = await auth_client.post("/api/v1/feedbacks", json={"rating": 0})
    assert resp.status_code == 422
    resp = await auth_client.post("/api/v1/feedbacks", json={"rating": 6})
    assert resp.status_code == 422


@pytest.mark.contract
@pytest.mark.asyncio
async def test_feedback_comment_too_long_is_rejected(auth_client):
    resp = await auth_client.post("/api/v1/feedbacks", json={"rating": 5, "comment": "x" * 2001})
    assert resp.status_code == 422


@pytest.mark.contract
@pytest.mark.asyncio
async def test_admin_feedback_endpoints_require_admin(auth_client):
    """普通用户访问管理端反馈视图 → 403"""
    assert (await auth_client.get("/api/v1/admin/feedbacks")).status_code == 403
    assert (await auth_client.get("/api/v1/admin/feedbacks/summary")).status_code == 403


@pytest.mark.integration
@pytest.mark.asyncio
async def test_feedback_roundtrip_in_real_db(db_available):
    """真库：写入两条反馈后聚合指标正确"""
    if not db_available:
        pytest.skip("MySQL 不可达，跳过集成测试")

    from app.database.session import MySQLAsyncSessionLocal
    from app.models.user import User
    from app.services.feedback_service import FeedbackService

    async with MySQLAsyncSessionLocal() as db:
        stamp = int(datetime.datetime.now().timestamp() * 1000)
        user = User(username=f"fb_{stamp}", hashed_password="x")
        db.add(user)
        await db.commit()

        svc = FeedbackService(db)
        await svc.create(user_id=user.id, rating=5, comment="好用")
        await svc.create(user_id=user.id, rating=1, comment="答非所问")
        await db.commit()

        mine = await svc.list_mine(user.id)
        assert len(mine) == 2

        bad, total_bad = await svc.list_all(max_rating=2)
        assert total_bad == 1
        assert bad[0].rating == 1

        # 清理
        for item in mine:
            await db.delete(item)
        await db.delete(user)
        await db.commit()
