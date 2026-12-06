from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import AppException
from app.services.feedback_service import FeedbackService

pytestmark = pytest.mark.unit


def service():
    svc = FeedbackService.__new__(FeedbackService)
    svc.repo = SimpleNamespace(create=AsyncMock(return_value=SimpleNamespace(id=1)))
    svc.session_repo = SimpleNamespace(
        verify_owner=AsyncMock(
            side_effect=lambda sid, uid: object() if sid in {10, 11} and uid == 1 else None
        )
    )
    svc.message_repo = SimpleNamespace(
        get=AsyncMock(
            side_effect=lambda mid: (
                SimpleNamespace(session_id=10)
                if mid == 100
                else SimpleNamespace(session_id=20)
                if mid == 200
                else None
            )
        )
    )
    return svc


@pytest.mark.asyncio
@pytest.mark.parametrize("sid,mid", [(None, None), (10, None), (None, 100), (10, 100)])
async def test_valid_feedback_keeps_optional_associations(sid, mid):
    svc = service()
    await svc.create(1, 5, session_id=sid, message_id=mid)
    svc.repo.create.assert_awaited_once_with(
        user_id=1, rating=5, comment=None, session_id=sid, message_id=mid
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "sid,mid,code",
    [
        (20, None, 404),
        (999, None, 404),
        (None, 200, 404),
        (None, 999, 404),
        (10, 200, 404),
        (11, 100, 422),
    ],
)
async def test_invalid_feedback_writes_nothing(sid, mid, code):
    svc = service()
    with pytest.raises(AppException) as error:
        await svc.create(1, 5, session_id=sid, message_id=mid)
    assert error.value.http_status_code == code
    svc.repo.create.assert_not_awaited()
