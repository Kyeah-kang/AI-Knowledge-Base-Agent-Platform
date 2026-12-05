"""P1 四项优化的回归测试（成本观测 / Prometheus 指标 / 知识库列表 N+1）。

全部不依赖真实数据库与网络：
- 仓储用"行级 fake session"，只测 SQL 构造与结果映射；
- 指标是进程内单例，用 fixture 隔离；
- /metrics 端点走 ASGITransport，不碰 DB。
"""

from __future__ import annotations

from datetime import datetime

import pytest

from app.core import metrics
from app.models.knowledge_base import KnowledgeBase
from app.repositories.document_repo import DocumentRepository
from app.services.knowledge_base_service import KnowledgeBaseService

pytestmark = pytest.mark.contract

# ─────────────────── 测试替身 ───────────────────


class _RowsResult:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _RowsSession:
    """只回答 `.all()` 的最小会话，用于批量统计的 SQL 结果映射测试。"""

    def __init__(self, rows=None):
        self._rows = rows or []

    async def execute(self, *args, **kwargs):
        return _RowsResult(self._rows)


# ─────────────────── P1-4：知识库文档数批量统计 ───────────────────


@pytest.mark.asyncio
async def test_count_by_knowledge_base_batch_groups_rows():
    repo = DocumentRepository(_RowsSession(rows=[(1, 3), (2, 5)]))
    result = await repo.count_by_knowledge_base_batch([1, 2, 3])
    assert result == {1: 3, 2: 5}


@pytest.mark.asyncio
async def test_count_by_knowledge_base_batch_empty_input():
    repo = DocumentRepository(_RowsSession())
    assert await repo.count_by_knowledge_base_batch([]) == {}


@pytest.mark.asyncio
async def test_list_by_user_uses_single_batch_count():
    class _FakeKbRepo:
        async def get_by_owner_id(self, owner_id, skip=0, limit=20):
            items = [
                KnowledgeBase(
                    id=1,
                    name="a",
                    owner_id=1,
                    tenant_id=1,
                    access_scope="private",
                    created_at=datetime(2026, 1, 1),
                    updated_at=datetime(2026, 1, 1),
                ),
                KnowledgeBase(
                    id=2,
                    name="b",
                    owner_id=1,
                    tenant_id=1,
                    access_scope="private",
                    created_at=datetime(2026, 1, 1),
                    updated_at=datetime(2026, 1, 1),
                ),
            ]
            return items, 2

    class _FakeDocRepo:
        def __init__(self, counts):
            self.counts = counts
            self.batch_calls = 0
            self.single_calls = 0

        async def count_by_knowledge_base_batch(self, kb_ids):
            self.batch_calls += 1
            return {kb_id: self.counts.get(kb_id, 0) for kb_id in kb_ids}

        async def count_by_knowledge_base(self, kb_id):  # 不应再被调用
            self.single_calls += 1
            return self.counts.get(kb_id, 0)

    service = KnowledgeBaseService(db=object(), pg_db=None)
    service.repo = _FakeKbRepo()
    doc_repo = _FakeDocRepo({1: 3, 2: 5})
    service.doc_repo = doc_repo

    items, total = await service.list_by_user(user_id=1)

    assert total == 2
    assert [item.doc_count for item in items] == [3, 5]
    assert doc_repo.batch_calls == 1  # 只发一次批量查询
    assert doc_repo.single_calls == 0  # 不再逐库 count


# ─────────────────── P1-1：成本单价可算出非零 estimated_cost ───────────────────


def test_budget_exceeded_uses_configured_prices(monkeypatch):
    from app.agent import graph

    monkeypatch.setattr(graph.settings, "AGENT_INPUT_COST_PER_1K_TOKENS", 0.003)
    monkeypatch.setattr(graph.settings, "AGENT_OUTPUT_COST_PER_1K_TOKENS", 0.009)
    budget = {"prompt_tokens": 1000, "completion_tokens": 500, "tool_result_chars": 0}

    exceeded = graph.budget_exceeded(budget)

    assert exceeded is False
    # (1000*0.003 + 500*0.009) / 1000 = 0.003 + 0.0045 = 0.0075
    assert budget["estimated_cost"] == pytest.approx(0.0075, rel=1e-6)


def test_budget_exceeded_with_zero_prices_reports_zero(monkeypatch):
    from app.agent import graph

    monkeypatch.setattr(graph.settings, "AGENT_INPUT_COST_PER_1K_TOKENS", 0.0)
    monkeypatch.setattr(graph.settings, "AGENT_OUTPUT_COST_PER_1K_TOKENS", 0.0)
    budget = {"prompt_tokens": 1000, "completion_tokens": 500, "tool_result_chars": 0}

    graph.budget_exceeded(budget)

    assert budget["estimated_cost"] == 0.0


# ─────────────────── P1-2：Prometheus 文本导出与 /metrics 端点 ───────────────────


@pytest.fixture
def clean_metrics():
    """隔离进程内全局指标，避免污染其他用例。"""
    metrics.reset()
    try:
        yield
    finally:
        metrics.reset()


def test_prometheus_text_renders_counters_gauges_and_rates(clean_metrics):
    metrics.incr("rag_retrieval_total", status="ok")
    metrics.incr("rag_retrieval_total", status="empty")
    metrics.observe_ms("rag_retrieval_latency", 12.5, quantiles=True)

    text = metrics.prometheus_text()

    assert "# TYPE rag_retrieval_total counter" in text
    assert 'rag_retrieval_total{status="ok"} 1' in text
    assert 'rag_retrieval_total{status="empty"} 1' in text
    # empty / total = 1/2 = 0.5
    assert "rag_retrieval_total_failure_rate 0.5" in text
    assert "rag_retrieval_latency_count" in text


@pytest.mark.asyncio
async def test_metrics_endpoint_returns_prometheus_text(anon_client):
    response = await anon_client.get("/metrics")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
