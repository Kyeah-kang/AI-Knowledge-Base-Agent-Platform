"""Cross-Encoder reranking provider."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any

from app.core import metrics
from app.core.config import settings
from app.core.exceptions import RetrievalError

logger = logging.getLogger(__name__)

# 加载失败后的重试冷却：避免模型缺失时每个请求都卡在加载，
# 又能在模型补上后（无需重启进程）自动恢复重排。
_LOAD_RETRY_COOLDOWN_SECONDS = 300.0


class CrossEncoderReranker:
    """Lazy-loaded sentence-transformers CrossEncoder wrapper."""

    def __init__(self) -> None:
        self._model: Any = None
        self._load_lock = asyncio.Lock()
        # 记录失败时间而不是布尔值：冷却期过后允许再试一次（进程不必重启）。
        self._load_failed_at: float | None = None

    async def _load(self) -> Any:
        if self._model is not None:
            return self._model
        if (
            self._load_failed_at is not None
            and (time.monotonic() - self._load_failed_at) < _LOAD_RETRY_COOLDOWN_SECONDS
        ):
            raise RetrievalError("重排模型不可用（加载失败，已降级）")
        async with self._load_lock:
            if self._model is not None:
                return self._model
            started = time.perf_counter()
            try:
                cache = settings.RERANK_CACHE_DIR
                hf_cache = os.path.join(cache, "huggingface")
                os.makedirs(hf_cache, exist_ok=True)
                os.environ["HF_HOME"] = hf_cache
                os.environ["HF_HUB_CACHE"] = os.path.join(hf_cache, "hub")
                os.environ["SENTENCE_TRANSFORMERS_HOME"] = cache
                os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"
                from sentence_transformers import CrossEncoder

                self._model = await asyncio.to_thread(
                    CrossEncoder,
                    settings.RERANK_MODEL_NAME,
                    cache_folder=cache,
                    local_files_only=settings.RERANK_LOCAL_FILES_ONLY,
                )
                metrics.incr("rerank_model_load_total", status="ok")
                self._load_failed_at = None
                logger.info(
                    "Reranker loaded model=%s cache=%s latency_ms=%.1f",
                    settings.RERANK_MODEL_NAME,
                    settings.RERANK_CACHE_DIR,
                    (time.perf_counter() - started) * 1000,
                )
                return self._model
            except Exception as exc:
                self._load_failed_at = time.monotonic()
                metrics.incr("rerank_model_load_total", status="error")
                raise RetrievalError("重排模型加载失败", detail=str(exc)) from exc

    async def rerank(self, query: str, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not candidates:
            return []
        model = await self._load()
        pairs = [
            (query, item.get("parent_content") or item.get("content", "")) for item in candidates
        ]
        started = time.perf_counter()
        try:
            scores = await asyncio.wait_for(
                asyncio.to_thread(
                    model.predict,
                    pairs,
                    batch_size=settings.RERANK_BATCH_SIZE,
                    show_progress_bar=False,
                ),
                timeout=settings.RERANK_TIMEOUT_SECONDS,
            )
        except TimeoutError as exc:
            metrics.incr("rerank_total", status="timeout")
            raise RetrievalError("重排模型调用超时") from exc
        except Exception as exc:
            metrics.incr("rerank_total", status="error")
            raise RetrievalError("重排模型调用失败", detail=str(exc)) from exc
        metrics.observe_ms("rerank_latency", (time.perf_counter() - started) * 1000)
        metrics.incr("rerank_total", status="ok")
        result = []
        for candidate, score in zip(candidates, scores, strict=True):
            item = dict(candidate)
            item["rerank_score"] = float(score)
            result.append(item)
        result.sort(key=lambda item: (-item["rerank_score"], item.get("chunk_id", 0)))
        for rank, item in enumerate(result, start=1):
            item["rerank_rank"] = rank
        return result


_shared_reranker: CrossEncoderReranker | None = None


def get_reranker() -> CrossEncoderReranker:
    """返回进程级共享的 reranker 单例。

    Retriever 是每请求新建的（ChatService/AgentService 随请求构造），
    如果 reranker 也跟着新建，模型每次问答都要从磁盘重新加载（实测 6–10 秒）。
    这里做成进程级单例：权重只加载一次，后续请求直接复用内存中的模型。
    """
    global _shared_reranker
    if _shared_reranker is None:
        _shared_reranker = CrossEncoderReranker()
    return _shared_reranker


def reset_shared_reranker() -> None:
    """清空单例（仅用于测试）。"""
    global _shared_reranker
    _shared_reranker = None
