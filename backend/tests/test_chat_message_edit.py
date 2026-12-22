import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.main import app
from app.repositories.chat_repo import ChatMessageRepository
from app.routers.v1.chat import get_chat_service
from app.services.chat_service import ChatService


async def _answer_stream(*_args, **_kwargs):
    yield "重新"
    yield "回答"


def _edit_service(*, owner=True, target_role="user"):
    target = SimpleNamespace(id=21, role=target_role, content="修改后的问题")
    service = ChatService.__new__(ChatService)
    service.session_repo = SimpleNamespace(
        verify_owner=AsyncMock(
            return_value=SimpleNamespace(model_name="deepseek-chat") if owner else None
        ),
        touch=AsyncMock(),
        db=SimpleNamespace(rollback=AsyncMock()),
    )
    service.message_repo = SimpleNamespace(
        get_in_session=AsyncMock(return_value=target),
        edit_from_message=AsyncMock(),
        get_recent_history=AsyncMock(return_value=[]),
        create=AsyncMock(return_value=SimpleNamespace(id=22)),
    )
    service._retrieve_rag_context = AsyncMock(return_value=("", []))
    service._build_rag_system_prompt = Mock(return_value="system")
    service._last_retrieval_result = None
    service.llm = SimpleNamespace(
        build_messages=Mock(return_value=[{"role": "user", "content": "修改后的问题"}]),
        chat_stream=_answer_stream,
    )
    service.pg_db = None
    return service


@pytest.mark.unit
@pytest.mark.asyncio
async def test_edit_repository_updates_one_message_and_deletes_only_later_messages():
    db = SimpleNamespace(execute=AsyncMock(), flush=AsyncMock())
    repository = ChatMessageRepository(db)

    await repository.edit_from_message(session_id=8, message_id=21, content="新问题")

    update_statement = str(db.execute.await_args_list[0].args[0])
    delete_statement = str(db.execute.await_args_list[1].args[0])
    assert "chat_messages.session_id =" in update_statement
    assert "chat_messages.id =" in update_statement
    assert "SET content" in update_statement
    assert "chat_messages.session_id =" in delete_statement
    assert "chat_messages.id >" in delete_statement
    db.flush.assert_awaited_once()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_edit_message_replaces_target_truncates_history_and_streams_new_answer():
    service = _edit_service()

    events = [
        event
        async for event in service.edit_message_stream(
            session_id=8,
            message_id=21,
            user_id=5,
            content="修改后的问题",
            knowledge_base_ids=[3],
            model_name="deepseek-chat",
        )
    ]

    service.session_repo.verify_owner.assert_awaited_with(8, 5)
    assert service.session_repo.verify_owner.await_count == 2
    service.message_repo.get_in_session.assert_awaited_with(8, 21)
    service.message_repo.edit_from_message.assert_awaited_once_with(8, 21, "修改后的问题")
    service.session_repo.touch.assert_awaited_once_with(8)
    service.message_repo.get_recent_history.assert_awaited_once()
    assert service.message_repo.get_recent_history.await_args.kwargs["exclude_id"] == 21
    assert any('"token": "重新"' in event for event in events)
    assert any('"token": "回答"' in event for event in events)
    assert any('"done": true' in event for event in events)
    service.message_repo.create.assert_awaited_once_with(
        session_id=8,
        role="assistant",
        content="重新回答",
        extra_meta={"citations": []},
    )


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("owner", "target_role", "expected_message"),
    [
        (False, "user", "会话不存在"),
        (True, None, "消息不存在"),
        (True, "assistant", "只能编辑用户消息"),
    ],
)
async def test_edit_message_rejects_unauthorized_or_invalid_target(
    owner, target_role, expected_message
):
    service = _edit_service(owner=owner, target_role=target_role)
    if target_role is None:
        service.message_repo.get_in_session.return_value = None

    events = [
        event
        async for event in service.edit_message_stream(
            session_id=8, message_id=21, user_id=5, content="修改后的问题"
        )
    ]

    error_payload = json.loads(
        next(event.split("data: ", 1)[1] for event in events if event.startswith("event: error"))
    )
    assert error_payload["message"] == expected_message
    service.message_repo.edit_from_message.assert_not_awaited()
    service.message_repo.create.assert_not_awaited()


@pytest.mark.contract
@pytest.mark.asyncio
async def test_edit_message_stream_requires_login(anon_client):
    response = await anon_client.post(
        "/api/v1/chat/sessions/8/messages/21/edit/stream",
        json={"content": "修改后的问题"},
    )
    assert response.status_code == 401


@pytest.mark.contract
@pytest.mark.asyncio
async def test_edit_message_stream_route_passes_request_to_service(auth_client):
    async def events(**_kwargs):
        yield 'data: {"token":"ok","done":false}\n\n'
        yield 'data: {"token":"","done":true}\n\n'

    service = SimpleNamespace(edit_message_stream=Mock(side_effect=events))
    app.dependency_overrides[get_chat_service] = lambda: service

    response = await auth_client.post(
        "/api/v1/chat/sessions/8/messages/21/edit/stream",
        json={
            "content": "修改后的问题",
            "knowledge_base_ids": [3],
            "model_name": "deepseek-chat",
        },
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert '"token":"ok"' in response.text
    kwargs = service.edit_message_stream.call_args.kwargs
    assert kwargs == {
        "session_id": 8,
        "message_id": 21,
        "user_id": 1,
        "content": "修改后的问题",
        "system_prompt": None,
        "knowledge_base_ids": [3],
        "model_name": "deepseek-chat",
    }
