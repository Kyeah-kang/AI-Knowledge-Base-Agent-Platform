"""P2 reranker and citation contract tests."""

import pytest

from app.rag.citations import citations_for_prompt, number_citations, validate_citations
from app.rag.reranker import CrossEncoderReranker

pytestmark = pytest.mark.unit


def test_citation_numbering_and_validation():
    citations = number_citations([{"document_name": "a.pdf", "snippet": "事实"}])
    assert citations[0]["citation_id"] == 1
    assert validate_citations("结论[1]", citations) == (True, [])
    assert validate_citations("结论[2]", citations) == (False, [2])
    assert validate_citations("没有引用的事实", citations) == (False, [])
    assert "[1]" in citations_for_prompt(citations)


@pytest.mark.asyncio
async def test_cross_encoder_reranker_orders_candidates(monkeypatch):
    class FakeModel:
        def predict(self, pairs, **kwargs):
            return [0.2, 0.9]

    reranker = CrossEncoderReranker()
    reranker._model = FakeModel()
    result = await reranker.rerank(
        "问题",
        [{"chunk_id": 1, "content": "弱"}, {"chunk_id": 2, "content": "强"}],
    )
    assert [item["chunk_id"] for item in result] == [2, 1]
    assert result[0]["rerank_rank"] == 1
