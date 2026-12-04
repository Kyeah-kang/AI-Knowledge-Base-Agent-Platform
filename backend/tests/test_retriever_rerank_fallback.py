"""RAG 重排失败降级测试。

约束：reranker 是增强项，模型缺失/加载失败/推理超时时，
检索必须**降级为 RRF 顺序继续返回**，而不是让整个问答失败。
"""

import pytest

from app.core import metrics
from app.rag.retriever import Retriever

pytestmark = pytest.mark.unit


class FakeEmbedder:
    is_available = True

    async def embed(self, text):
        return [0.1] * 1024


class FakeVectorStore:
    pg_db = None  # 让 Retriever 构造时具备创建 reranker 的前提

    async def similarity_search(self, query_embedding, top_k=5, document_ids=None, **kwargs):
        return [
            {
                "chunk_id": 1,
                "document_id": 1,
                "content": "员工每年享有 15 天带薪年假",
                "similarity": 0.82,
            }
        ]


class FailingReranker:
    """模拟模型缺失/加载失败：直接抛异常。"""

    async def rerank(self, query, candidates):
        raise RuntimeError("重排模型加载失败")


class OkReranker:
    async def rerank(self, query, candidates):
        result = []
        for item in candidates:
            enriched = dict(item)
            enriched["rerank_score"] = 0.9
            result.append(enriched)
        return result


@pytest.mark.asyncio
async def test_retrieve_survives_reranker_failure():
    """重排失败 → 降级为 RRF 顺序，仍有证据、仍能返回上下文。"""
    metrics.reset()
    retriever = Retriever(FakeEmbedder(), FakeVectorStore())
    retriever.reranker = FailingReranker()

    res = await retriever.retrieve_contract(
        "年假几天", tenant_id=1, document_ids=[1], retrieval_mode="dense"
    )

    assert res.has_evidence is True
    assert "15 天" in res.context
    assert "rerank" in res.phase_ms
    counters = metrics.snapshot()["counters"]
    assert counters.get("rerank_total{status=fallback}") == 1


@pytest.mark.asyncio
async def test_retrieve_uses_reranker_when_ok():
    """重排正常时仍走重排（不因降级逻辑误伤正常路径）。"""
    retriever = Retriever(FakeEmbedder(), FakeVectorStore())
    retriever.reranker = OkReranker()

    res = await retriever.retrieve_contract(
        "年假几天", tenant_id=1, document_ids=[1], retrieval_mode="dense"
    )

    assert res.has_evidence is True
    assert "15 天" in res.context
