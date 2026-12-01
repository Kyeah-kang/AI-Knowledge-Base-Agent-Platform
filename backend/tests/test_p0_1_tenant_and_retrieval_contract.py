"""P0-1/P0-3 的租户边界和统一检索契约测试。"""

from datetime import datetime
from types import SimpleNamespace

import pytest

from app.agent.state import get_default_state
from app.core.config import settings
from app.rag.contracts import RetrievalResult
from app.rag.retriever import Retriever
from app.repositories.document_repo import DocumentChunkRepository
from app.services.chat_service import ChatService


class FakeEmbedder:
    is_available = True

    async def embed(self, query):
        return [1.0]


class RecordingVectorStore:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    async def similarity_search(self, **kwargs):
        self.calls.append(kwargs)
        return self.rows


@pytest.mark.asyncio
async def test_retrieval_contract_applies_threshold_and_reports_reason(monkeypatch):
    monkeypatch.setattr(settings, "VECTOR_SIMILARITY_THRESHOLD", 0.8)
    store = RecordingVectorStore(
        [{"document_id": 1, "content": "低相关内容", "similarity": 0.79}]
    )
    retriever = Retriever(FakeEmbedder(), store)

    result = await retriever.retrieve_contract(
        "问题", document_ids=[1], tenant_id=42
    )

    assert result.has_evidence is False
    assert result.filtered_chunks == []
    assert result.rejection_reason == "below_similarity_threshold"
    assert result.top_score == 0.79
    assert store.calls[0]["document_ids"] == [1]
    assert store.calls[0]["tenant_id"] == 42


@pytest.mark.asyncio
async def test_retrieval_contract_is_shared_by_legacy_details_adapter(monkeypatch):
    monkeypatch.setattr(settings, "VECTOR_SIMILARITY_THRESHOLD", 0.5)
    store = RecordingVectorStore(
        [
            {"document_id": 1, "content": "制度正文", "similarity": 0.9},
            {"document_id": 2, "content": "补充正文", "similarity": 0.6},
        ]
    )
    retriever = Retriever(FakeEmbedder(), store)

    details = await retriever.retrieve_with_details("问题", tenant_id=42)

    assert details["has_results"] is True
    assert details["top_score"] == 0.9
    assert details["score_margin"] == pytest.approx(0.3)
    assert len(details["filtered_chunks"]) == 2


def test_agent_state_carries_tenant_boundary_into_tool_loop():
    state = get_default_state(document_ids=[11], tenant_id=42)

    assert state["document_ids"] == [11]
    assert state["tenant_id"] == 42


class CaptureSession:
    def __init__(self):
        self.statements = []

    async def execute(self, statement):
        self.statements.append(statement)
        return SimpleNamespace(all=lambda: [])


@pytest.mark.asyncio
async def test_vector_query_contains_tenant_filter_before_execution():
    session = CaptureSession()
    repo = DocumentChunkRepository(session)

    await repo.similarity_search([0.1] * 1024, document_ids=[11], tenant_id=42)

    query_sql = str(session.statements[-1])
    assert "document_chunks.tenant_id" in query_sql
    assert "document_chunks.document_id" in query_sql


@pytest.mark.asyncio
async def test_chat_refuses_without_evidence_before_calling_llm():
    class MessageRepo:
        def __init__(self):
            self.created = []

        async def create(self, **kwargs):
            self.created.append(kwargs)
            return SimpleNamespace(
                id=len(self.created),
                session_id=1,
                role=kwargs["role"],
                content=kwargs["content"],
                extra_meta=kwargs.get("extra_meta"),
                created_at=datetime(2026, 1, 1),
            )

    class FailingLLM:
        def build_messages(self, *args, **kwargs):
            raise AssertionError("low-evidence query must not build an LLM prompt")

    service = object.__new__(ChatService)
    service.session_repo = SimpleNamespace(
        verify_owner=_verify_session, touch=_noop
    )
    service.message_repo = MessageRepo()
    service.llm = FailingLLM()
    service._last_retrieval_result = RetrievalResult(
        rejection_reason="below_similarity_threshold"
    )

    async def fake_retrieve(*args, **kwargs):
        return "", []

    service._retrieve_rag_context = fake_retrieve
    response = await service.send_message(1, 7, "企业制度是什么", knowledge_base_ids=[9])

    assert "资料不足" in response.content
    assert service.message_repo.created[-1]["role"] == "assistant"


def _owner_session():
    return SimpleNamespace(id=1, model_name="test")


async def _noop(*args, **kwargs):
    return None


async def _verify_session(*args, **kwargs):
    return _owner_session()
