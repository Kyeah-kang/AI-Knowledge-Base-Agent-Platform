"""Observer must preserve behavior while exposing truncation and rerank fallback."""

import copy

import pytest

from app.core.config import settings
from app.core.observation import Capture
from app.rag.retriever import Retriever
from app.services.chat_service import ChatService
from scripts.rag_eval.records import actual_visible_context

pytestmark = pytest.mark.unit


@pytest.mark.asyncio
async def test_observer_on_off_order_truncation_parents_and_fallback(monkeypatch):
    monkeypatch.setattr(settings, "VECTOR_SIMILARITY_THRESHOLD", 0.55)
    monkeypatch.setattr(settings, "VECTOR_MIN_SCORE_MARGIN", 0)
    monkeypatch.setattr(settings, "VECTOR_MIN_EVIDENCE_CHUNKS", 1)

    class Embed:
        is_available = True

        async def embed(self, text):
            return [1.0]

    class Store:
        def __init__(self):
            self.calls = []

        async def similarity_search(self, **kwargs):
            self.calls.append("dense")
            return [
                {
                    "chunk_id": i,
                    "parent_id": 100 if i <= 2 else 200,
                    "document_id": 1,
                    "content": str(i),
                    "similarity": 0.9,
                }
                for i in (1, 2, 3)
            ]

        async def keyword_search(self, **kwargs):
            self.calls.append("keyword")
            return []

        async def get_chunks_by_ids(self, ids, **kwargs):
            self.calls.append("parents")
            return [
                {"chunk_id": i, "document_id": 1, "content": "parent", "token_count": 1}
                for i in ids
            ]

    class Failing:
        async def rerank(self, query, rows):
            raise RuntimeError("fixed fallback")

    capture = Capture()
    results, calls = [], []
    for observer in (None, capture):
        store = Store()
        retriever = Retriever(Embed(), store, observer=observer)
        retriever.reranker = Failing()
        result = await retriever.retrieve_contract(
            "q", top_k=2, document_ids=[1], tenant_id=7, retrieval_mode="hybrid"
        )
        results.append((result.context, result.filtered_chunks, result.has_evidence))
        calls.append(store.calls)
    assert results[0] == results[1]
    assert calls[0] == calls[1] == ["dense", "keyword", "parents"]
    events = {e["stage"]: e for e in capture.events}
    assert len(events["fused"]["rows"]) == 3
    assert len(events["truncated"]["rows"]) == 2
    assert len(events["parents"]["rows"]) == 1
    assert events["reranked"]["status"] == "fallback"


def test_prompt_observer_includes_summary_outside_body_budget(monkeypatch):
    monkeypatch.setattr(settings, "PROMPT_MAX_CONTEXT_CHARS", 80)
    service = object.__new__(ChatService)
    service.observer = Capture()
    citations = [
        {
            "citation_id": 1,
            "document_name": "a",
            "source": "a",
            "version": "1",
            "snippet": "summary after cut",
        }
    ]
    context = "[文档片段 1]\n" + "正文" * 100 + "summary after cut"
    prompt = service._build_rag_system_prompt(context, None, citations)
    event = service.observer.events[0]
    assert "summary after cut" not in event["guarded"]
    rows = actual_visible_context([{"role": "system", "content": prompt}], event, citations)
    assert any(r["content"] == "summary after cut" for r in rows)
    copied = copy.deepcopy(event)
    service.observer = None
    assert service._build_rag_system_prompt(context, None, citations) == prompt
    assert copied == event
