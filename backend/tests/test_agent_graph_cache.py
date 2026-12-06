"""A3：默认 Agent 图缓存复用；带 runtime 的图不能缓存（闭包绑定 per-request 对象）。"""

import pytest

from app.agent import graph

pytestmark = pytest.mark.unit


def test_default_agent_graph_is_cached(monkeypatch):
    monkeypatch.setattr(graph, "_cached_default_graph", None)
    first = graph.create_agent_graph()
    second = graph.create_agent_graph()
    assert first is not None
    assert first is second  # 默认图复用同一个编译产物


def test_graph_with_runtime_is_not_cached():
    first = graph.create_agent_graph(runtime={"pg_db": None})
    second = graph.create_agent_graph(runtime={"pg_db": None})
    assert first is not None
    assert first is not second  # runtime 闭包绑定，不能复用
