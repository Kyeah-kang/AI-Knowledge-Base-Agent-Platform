"""reranker 进程级单例测试。

背景：Retriever 由 ChatService/AgentService 每请求构造，若 reranker 跟着新建，
则每次问答都要重新从磁盘加载 2.2GB 权重（实测 6–10 秒）。
这里锁定两件事：
1. 多个 Retriever 复用同一个 reranker 实例（模型只加载一次）
2. 加载失败后进入冷却期，不会每个请求都重试（但冷却期后可恢复）
"""

import sys
import types

import pytest

from app.core import metrics
from app.core.config import settings
from app.core.exceptions import RetrievalError
from app.rag import reranker as reranker_module
from app.rag.reranker import get_reranker, reset_shared_reranker
from app.rag.retriever import Retriever

pytestmark = pytest.mark.unit


class FakeEmbedder:
    is_available = True

    async def embed(self, text):
        return [0.1] * 1024


class FakeVectorStore:
    pg_db = None


@pytest.fixture(autouse=True)
def _clean_singleton():
    reset_shared_reranker()
    yield
    reset_shared_reranker()


def test_get_reranker_is_singleton():
    first = get_reranker()
    second = get_reranker()
    assert first is second


def test_retrievers_share_one_reranker(monkeypatch):
    """两个 Retriever（等价于两次请求）必须复用同一个 reranker。

    CI 里 RERANK_ENABLED=false（避免下载 2.2GB 权重），此时 Retriever.reranker
    按设计就是 None，单例逻辑根本不参与。这里显式打开开关，测的是
    「开启时复用同一实例」这个契约，而不是「关闭时是什么」。

    注意 get_reranker() 只构造对象、不加载权重（懒加载在 _load() 里），
    所以打开开关不会真的去读模型文件。
    """
    monkeypatch.setattr(settings, "RERANK_ENABLED", True)
    a = Retriever(FakeEmbedder(), FakeVectorStore())
    b = Retriever(FakeEmbedder(), FakeVectorStore())
    assert a.reranker is not None
    assert a.reranker is b.reranker
    assert a.reranker is get_reranker()


@pytest.mark.asyncio
async def test_load_failure_enters_cooldown(monkeypatch, tmp_path):
    """首次加载失败后，冷却期内不再尝试加载（避免每请求卡 6~10s）。"""
    calls = {"n": 0}

    class ExplodingCrossEncoder:
        def __init__(self, *args, **kwargs):
            calls["n"] += 1
            raise OSError("模型文件缺失")

    fake_module = types.SimpleNamespace(CrossEncoder=ExplodingCrossEncoder)
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake_module)
    monkeypatch.setattr(reranker_module.settings, "RERANK_CACHE_DIR", str(tmp_path))
    metrics.reset()

    instance = get_reranker()
    with pytest.raises(RetrievalError, match="重排模型加载失败"):
        await instance._load()
    assert calls["n"] == 1
    assert instance._load_failed_at is not None

    # 冷却期内再次调用：直接拒绝，不再触发一次加载
    with pytest.raises(RetrievalError, match="已降级"):
        await instance._load()
    assert calls["n"] == 1

    counters = metrics.snapshot()["counters"]
    assert counters.get("rerank_model_load_total{status=error}") == 1


@pytest.mark.asyncio
async def test_load_recovers_after_cooldown(monkeypatch, tmp_path):
    """冷却期过后允许重试：模型补上后无需重启进程即可恢复。"""
    calls = {"n": 0}

    class ExplodingCrossEncoder:
        def __init__(self, *args, **kwargs):
            calls["n"] += 1
            raise OSError("模型文件缺失")

    monkeypatch.setitem(
        sys.modules,
        "sentence_transformers",
        types.SimpleNamespace(CrossEncoder=ExplodingCrossEncoder),
    )
    monkeypatch.setattr(reranker_module.settings, "RERANK_CACHE_DIR", str(tmp_path))

    instance = get_reranker()
    with pytest.raises(RetrievalError):
        await instance._load()
    assert calls["n"] == 1

    # 把失败时间往前挪，模拟冷却期已过
    instance._load_failed_at -= reranker_module._LOAD_RETRY_COOLDOWN_SECONDS + 1
    with pytest.raises(RetrievalError):
        await instance._load()
    assert calls["n"] == 2
