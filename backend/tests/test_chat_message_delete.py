from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core.exceptions import AppException
from app.main import app
from app.routers.v1.chat import get_chat_service
from app.services.chat_service import ChatService


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_user_message_deletes_it_and_following_messages():
    service = ChatService.__new__(ChatService)
    service.session_repo = SimpleNamespace(verify_owner=AsyncMock(return_value=object()))
    service.message_repo = SimpleNamespace(
        get_in_session=AsyncMock(return_value=SimpleNamespace(role="user")),
        delete_from_message=AsyncMock(),
    )

    await service.delete_message(session_id=8, message_id=21, user_id=5)

    service.session_repo.verify_owner.assert_awaited_once_with(8, 5)
    service.message_repo.get_in_session.assert_awaited_once_with(8, 21)
    service.message_repo.delete_from_message.assert_awaited_once_with(8, 21)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_message_rejects_session_not_owned_by_user():
    service = ChatService.__new__(ChatService)
    service.session_repo = SimpleNamespace(verify_owner=AsyncMock(return_value=None))
    service.message_repo = SimpleNamespace(
        get_in_session=AsyncMock(), delete_from_message=AsyncMock()
    )

    with pytest.raises(AppException) as error:
        await service.delete_message(session_id=8, message_id=21, user_id=5)

    assert error.value.http_status_code == 404
    service.message_repo.get_in_session.assert_not_awaited()
    service.message_repo.delete_from_message.assert_not_awaited()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_delete_message_rejects_missing_or_non_user_target():
    service = ChatService.__new__(ChatService)
    service.session_repo = SimpleNamespace(verify_owner=AsyncMock(return_value=object()))
    service.message_repo = SimpleNamespace(
        get_in_session=AsyncMock(return_value=None),
        delete_from_message=AsyncMock(),
    )

    with pytest.raises(AppException) as missing:
        await service.delete_message(session_id=8, message_id=21, user_id=5)
    assert missing.value.http_status_code == 404

    service.message_repo.get_in_session.return_value = SimpleNamespace(role="assistant")
    with pytest.raises(AppException) as assistant:
        await service.delete_message(session_id=8, message_id=22, user_id=5)
    assert assistant.value.http_status_code == 400
    service.message_repo.delete_from_message.assert_not_awaited()


@pytest.mark.contract
@pytest.mark.asyncio
async def test_delete_chat_message_requires_login(anon_client):
    response = await anon_client.delete("/api/v1/chat/sessions/8/messages/21")
    assert response.status_code == 401


@pytest.mark.contract
@pytest.mark.asyncio
async def test_delete_chat_message_route_passes_authenticated_owner(auth_client):
    service = SimpleNamespace(delete_message=AsyncMock())
    app.dependency_overrides[get_chat_service] = lambda: service

    response = await auth_client.delete("/api/v1/chat/sessions/8/messages/21")

    assert response.status_code == 200
    assert response.json()["data"] is None
    service.delete_message.assert_awaited_once_with(8, 21, 1)
