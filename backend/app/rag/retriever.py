"""
Retriever — RAG 检索编排

完整的检索流程：
  用户问题 → 生成 embedding → 向量相似度搜索 → 格式化上下文 → 注入 LLM

职责：
  1. 接收用户问题 + 知识库 ID
  2. 生成问题 embedding
  3. 在指定知识库的文档切片中做相似度搜索
  4. 将检索结果格式化为 LLM 可用的上下文文本

用法：
    retriever = Retriever(embedding_service, vector_store)
    context = await retriever.retrieve("什么是Python", kb_ids=[1])
    # → "以下是与问题相关的文档内容：\n\n[切片1内容]\n---\n[切片2内容]..."
"""

import logging
import time
from dataclasses import dataclass
from typing import Any

from app.core import metrics
from app.core.config import settings
from app.core.exceptions import RetrievalError
from app.core.observation import Observer, observe
from app.rag.contracts import RetrievalResult
from app.rag.embeddings import EmbeddingService
from app.rag.reranker import CrossEncoderReranker, get_reranker
from app.rag.rrf import RankedCandidate, fuse_ranked_candidates
from app.rag.vector_store import VectorStore

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RetrievalOptions:
    """Explicit candidate sizes and evidence policy for controlled comparisons."""

    dense_top_k: int
    keyword_top_k: int
    keyword_mode: str
    trigram_threshold: float
    rrf_k: int
    require_dense_evidence: bool = True


class Retriever:
    """
    RAG 检索器 — 编排检索流程

    包含三步骤：
      1. embed: 将用户问题转为向量
      2. search: 在向量库中做相似度搜索
      3. format: 将结果格式化为 LLM 上下文
    """

    def __init__(
        self,
        embed_service: EmbeddingService,
        vector_store: VectorStore,
        *,
        observer: Observer | None = None,
    ):
        """
        参数：
            embed_service: Embedding 服务（文本→向量）
            vector_store: 向量存储（相似度搜索）
        """
        self.observer = observer
        self.embedder = embed_service
        self.vector_store = vector_store
        # 复用进程级单例：Retriever 每请求新建，模型不能跟着每请求重载（否则每次问答 +6~10s）
        self.reranker: CrossEncoderReranker | None = (
            get_reranker() if settings.RERANK_ENABLED and hasattr(vector_store, "pg_db") else None
        )

    async def retrieve(
        self,
        query: str,
        top_k: int | None = None,
        document_ids: list[int] | None = None,
        tenant_id: int | None = None,
        retrieval_mode: str | None = None,
    ) -> str:
        """
        检索相关文档片段并格式化为上下文。

        参数：
            query: 用户问题
            top_k: 返回最多 K 个切片（默认从配置读取）
            document_ids: 可选，限定搜索的文档范围

        返回：
            格式化后的上下文文本；**检索成功但没有命中时返回空字符串**

        异常：
            RetrievalError: 检索链路不可用（Embedding 未配置 / 调用失败 / 向量库报错）。
                            调用方必须处理，不允许把它当成"没找到"继续回答。
        """
        result = await self.retrieve_contract(
            query,
            top_k=top_k,
            document_ids=document_ids,
            tenant_id=tenant_id,
            retrieval_mode=retrieval_mode,
        )
        if not result.has_evidence:
            return ""
        return result.context

    async def _search(
        self,
        query: str,
        top_k: int | None = None,
        document_ids: list[int] | None = None,
        tenant_id: int | None = None,
        query_embedding: list[float] | None = None,
    ) -> list[dict[str, Any]]:
        """
        检索的共用内核：embed → 向量搜索 → 返回原始结果列表（可能为空）。

        把"失败"和"空结果"分开表达：失败抛 RetrievalError，空结果返回 []。
        """
        if query_embedding is None and not self.embedder.is_available:
            metrics.incr("rag_retrieval_total", status="unavailable")
            logger.error("RAG 检索不可用：Embedding 服务未配置（EMBEDDING_API_KEY 为空）")
            raise RetrievalError(
                "知识库检索不可用：未配置 Embedding 服务",
                detail="EmbeddingService.is_available=False",
            )

        top_k = top_k or settings.VECTOR_TOP_K
        started = time.perf_counter()
        try:
            try:
                if query_embedding is None:
                    query_embedding = await self.embedder.embed(query)
            except Exception as e:
                metrics.incr("rag_retrieval_total", status="error")
                logger.error("RAG 检索失败：查询向量生成失败: %s", e)
                raise RetrievalError("知识库检索失败：查询向量生成失败", detail=str(e)) from e

            if not query_embedding:
                metrics.incr("rag_retrieval_total", status="empty")
                return []

            try:
                if tenant_id is None:
                    results = await self.vector_store.similarity_search(
                        query_embedding=query_embedding,
                        top_k=top_k,
                        document_ids=document_ids,
                    )
                else:
                    results = await self.vector_store.similarity_search(
                        query_embedding=query_embedding,
                        top_k=top_k,
                        document_ids=document_ids,
                        tenant_id=tenant_id,
                    )
            except Exception as e:
                metrics.incr("rag_retrieval_total", status="error")
                logger.error("RAG 检索失败：向量检索出错: %s", e)
                raise RetrievalError("知识库检索失败：向量检索出错", detail=str(e)) from e

            if not results:
                metrics.incr("rag_retrieval_total", status="empty")
                logger.info("RAG 检索未找到相关内容（top_k=%s）", top_k)
                return []

            metrics.incr("rag_retrieval_total", status="ok")
            return results
        finally:
            metrics.observe_ms("rag_retrieval_latency", (time.perf_counter() - started) * 1000)

    async def retrieve_contract(
        self,
        query: str,
        top_k: int | None = None,
        document_ids: list[int] | None = None,
        tenant_id: int | None = None,
        retrieval_mode: str | None = None,
        *,
        options: RetrievalOptions | None = None,
        query_embedding: list[float] | None = None,
    ) -> RetrievalResult:
        """Execute dense, keyword, or hybrid retrieval with one evidence contract."""
        mode = (retrieval_mode or settings.RETRIEVAL_MODE).lower()
        if mode not in {"dense", "keyword", "hybrid"}:
            raise RetrievalError(f"不支持的检索模式：{mode}")
        if options and (tenant_id is None or not document_ids):
            return RetrievalResult(rejection_reason="no_candidates")
        if (
            options
            and options.require_dense_evidence
            and mode == "hybrid"
            and query_embedding is None
        ):
            try:
                query_embedding = await self.embedder.embed(query)
            except Exception as exc:
                raise RetrievalError("知识库检索失败：查询向量生成失败") from exc

        dense_limit = options.dense_top_k if options else settings.DENSE_RETRIEVAL_TOP_K
        keyword_limit = options.keyword_top_k if options else settings.KEYWORD_RETRIEVAL_TOP_K
        rrf_k = options.rrf_k if options else settings.RRF_K
        dense: list[dict[str, Any]] = []
        keyword: list[dict[str, Any]] = []
        phase_ms: dict[str, float] = {}
        if mode in {"dense", "hybrid"}:
            started = time.perf_counter()
            dense = await self._search(
                query,
                top_k=dense_limit if options or mode == "hybrid" else top_k,
                document_ids=document_ids,
                tenant_id=tenant_id,
                query_embedding=query_embedding,
            )
            phase_ms["dense"] = (time.perf_counter() - started) * 1000
            for rank, item in enumerate(dense, start=1):
                item["dense_rank"] = rank
                item.setdefault("chunk_id", item.get("document_id", rank))

        if mode in {"keyword", "hybrid"}:
            started = time.perf_counter()
            try:
                keyword_search = getattr(self.vector_store, "keyword_search", None)
                if keyword_search is not None:
                    keyword_options = (
                        {"trigram_threshold": options.trigram_threshold} if options else {}
                    )
                    keyword = await keyword_search(
                        query=query,
                        top_k=keyword_limit if options or mode == "hybrid" else top_k,
                        document_ids=document_ids,
                        tenant_id=tenant_id,
                        search_mode=options.keyword_mode
                        if options
                        else settings.KEYWORD_SEARCH_MODE,
                        **keyword_options,
                    )
                    for rank, item in enumerate(keyword, start=1):
                        item["keyword_rank"] = rank
                        item.setdefault("chunk_id", item.get("document_id", rank))
                elif mode == "keyword":
                    raise RetrievalError("关键词检索不可用：VectorStore 未实现 keyword_search")
            except Exception as exc:
                if mode == "keyword" or options:
                    raise RetrievalError("关键词检索失败", detail=str(exc)) from exc
                metrics.incr("hybrid_search_total", status="fallback")
                logger.warning("关键词检索失败，回退 Dense：%s", exc)
                keyword = []
            phase_ms["keyword"] = (time.perf_counter() - started) * 1000

        if mode == "dense":
            candidates = dense
            for rank, item in enumerate(candidates, start=1):
                item.setdefault("rrf_score", 1 / (rrf_k + rank))
        elif mode == "keyword":
            candidates = keyword
            for rank, item in enumerate(candidates, start=1):
                item.setdefault("rrf_score", 1 / (rrf_k + rank))
        else:
            started = time.perf_counter()
            fused = fuse_ranked_candidates(dense, keyword, rrf_k)
            candidates = [self._candidate_to_dict(item) for item in fused]
            phase_ms["rrf"] = (time.perf_counter() - started) * 1000
            metrics.incr("hybrid_search_total", status="ok" if candidates else "empty")

        observe(self, "dense", rows=dense)
        observe(self, "keyword", rows=keyword)
        observe(self, "fused", rows=candidates)
        if not candidates:
            observe(
                self,
                "retrieval_final",
                rows=[],
                has_evidence=False,
                rejection_reason="no_candidates",
                phase_ms=phase_ms,
            )
            return RetrievalResult(rejection_reason="no_candidates", phase_ms=phase_ms)

        final_limit = top_k or settings.VECTOR_TOP_K
        matched_evidence = bool(options and options.require_dense_evidence)
        if not matched_evidence:
            candidates = candidates[:final_limit]
        elif mode == "hybrid" and query_embedding:
            keyword_only = [
                item["chunk_id"] for item in candidates if item.get("similarity") is None
            ]
            if keyword_only:
                started = time.perf_counter()
                try:
                    scores = await self.vector_store.score_candidates(
                        query_embedding,
                        keyword_only,
                        document_ids=document_ids,
                        tenant_id=tenant_id,
                    )
                except Exception as exc:
                    raise RetrievalError("知识库检索失败：候选向量评分出错") from exc
                phase_ms["candidate_scoring"] = (time.perf_counter() - started) * 1000
                for item in candidates:
                    if item["chunk_id"] in scores:
                        item["similarity"] = scores[item["chunk_id"]]

        observe(
            self,
            "truncated",
            rows=candidates,
            final_limit=final_limit,
            matched_evidence=matched_evidence,
        )
        dense_scores = [float(item.get("similarity", 0)) for item in dense]
        if matched_evidence:
            dense_scores = sorted(
                (item["similarity"] for item in candidates if item.get("similarity") is not None),
                reverse=True,
            )
        top_score = dense_scores[0] if dense_scores else None
        second_score = dense_scores[1] if len(dense_scores) > 1 else 0.0
        margin = max(0.0, (top_score or 0.0) - second_score)
        threshold = settings.VECTOR_SIMILARITY_THRESHOLD
        filtered = []
        rejected = []
        for item in candidates:
            similarity = item.get("similarity")
            if similarity is None:
                if not matched_evidence:
                    filtered.append(item)
                else:
                    rejected.append(
                        {"chunk_id": item.get("chunk_id"), "reason": "dense_evidence_required"}
                    )
            elif similarity >= threshold:
                filtered.append(item)
            else:
                rejected.append(
                    {"chunk_id": item.get("chunk_id"), "reason": "below_similarity_threshold"}
                )

        observe(self, "similarity_filtered", rows=filtered, rejected=rejected, threshold=threshold)
        context_chunks, expanded = await self._expand_parent_context(
            filtered, tenant_id=tenant_id, document_ids=document_ids, limit=final_limit
        )
        observe(self, "parents", rows=context_chunks, expanded=expanded)
        if self.reranker is not None and context_chunks:
            observe(self, "rerank_input", rows=context_chunks[: settings.RERANK_TOP_K])
            started = time.perf_counter()
            rerank_ok = True
            try:
                reranked = await self.reranker.rerank(
                    query, context_chunks[: settings.RERANK_TOP_K]
                )
            except Exception as exc:  # noqa: BLE001 - 重排是增强项，失败必须降级而非阻断
                # reranker 加载/推理失败（模型缺失、超时、显存不足）不应让整个问答失败：
                # 保留 RRF 融合后的顺序继续返回，用户仍能拿到基于知识库的回答。
                rerank_ok = False
                reranked = context_chunks
                metrics.incr("rerank_total", status="fallback")
                logger.warning("重排失败，降级为 RRF 顺序继续：%s", exc)
            observe(self, "reranked", rows=reranked, status="ok" if rerank_ok else "fallback")
            phase_ms["rerank"] = (time.perf_counter() - started) * 1000
            context_chunks = reranked[: settings.RERANK_FINAL_TOP_K]
            # 只有真正重排成功才按 rerank_score 过滤；降级结果没有该字段，不能拿它过滤
            if rerank_ok and context_chunks and settings.RERANK_SCORE_THRESHOLD > 0:
                context_chunks = [
                    item
                    for item in context_chunks
                    if item.get("rerank_score", 0) >= settings.RERANK_SCORE_THRESHOLD
                ]
            if not context_chunks:
                reason = "below_rerank_threshold"
            else:
                reason = None
        else:
            reason = None
        metrics.incr("rrf_candidate_count", value=len(candidates))
        metrics.incr("parent_expansion_count", value=expanded)

        if not filtered:
            reason = "below_similarity_threshold"
        elif (
            len(context_chunks if matched_evidence else filtered)
            < settings.VECTOR_MIN_EVIDENCE_CHUNKS
        ):
            reason = "insufficient_evidence"
        elif margin < settings.VECTOR_MIN_SCORE_MARGIN:
            reason = "low_score_margin"

        has_evidence = reason is None
        observe(
            self,
            "retrieval_final",
            rows=context_chunks if has_evidence else [],
            has_evidence=has_evidence,
            rejection_reason=reason,
            top_score=top_score,
            score_margin=margin,
            phase_ms=phase_ms,
        )
        return RetrievalResult(
            candidates=candidates,
            filtered_chunks=context_chunks if has_evidence else [],
            has_evidence=has_evidence,
            top_score=top_score,
            score_margin=margin,
            rejection_reason=reason,
            context=self._format_context(context_chunks) if has_evidence else "",
            phase_ms=phase_ms,
        )

    @staticmethod
    def _candidate_to_dict(candidate: RankedCandidate) -> dict[str, Any]:
        payload = dict(candidate.payload)
        payload.update(
            {
                "dense_rank": candidate.dense_rank,
                "keyword_rank": candidate.keyword_rank,
                "similarity": candidate.dense_similarity,
                "keyword_score": candidate.keyword_score,
                "rrf_score": candidate.rrf_score,
                "parent_id": candidate.parent_id,
            }
        )
        return payload

    async def _expand_parent_context(
        self,
        chunks: list[dict[str, Any]],
        tenant_id: int | None = None,
        document_ids: list[int] | None = None,
        limit: int | None = None,
    ) -> tuple[list[dict[str, Any]], int]:
        if not chunks:
            return [], 0
        parent_ids = list(
            dict.fromkeys(
                int(chunk["parent_id"]) for chunk in chunks if chunk.get("parent_id") is not None
            )
        )
        get_chunks = getattr(self.vector_store, "get_chunks_by_ids", None)
        parents = {}
        if get_chunks is not None and parent_ids:
            parent_rows = await get_chunks(
                parent_ids, tenant_id=tenant_id, document_ids=document_ids
            )
            parents = {int(item["chunk_id"]): item for item in parent_rows}

        result: list[dict[str, Any]] = []
        seen: set[int] = set()
        expanded = 0
        for chunk in chunks:
            if limit is not None and len(result) >= limit:
                break
            parent_id_value = chunk.get("parent_id")
            parent = parents.get(int(parent_id_value)) if parent_id_value is not None else None
            if parent and any(
                parent.get(field) != chunk.get(field)
                for field in (
                    "document_id",
                    "tenant_id",
                    "knowledge_base_id",
                    "document_version",
                    "access_scope",
                )
            ):
                parent = None
            parent_id = int(parent["chunk_id"] if parent else chunk["chunk_id"])
            if parent_id in seen:
                continue
            seen.add(parent_id)
            if parent is not None:
                combined = dict(chunk)
                combined["parent_chunk_id"] = parent_id
                combined["parent_content"] = parent["content"]
                combined["content"] = parent["content"]
                combined["token_count"] = parent.get("token_count", chunk.get("token_count", 0))
                result.append(combined)
                expanded += 1
            else:
                combined = dict(chunk)
                combined["parent_chunk_id"] = parent_id
                combined["parent_content"] = chunk.get("content", "")
                result.append(combined)
        return result, expanded

    async def retrieve_with_details(
        self,
        query: str,
        top_k: int | None = None,
        document_ids: list[int] | None = None,
        tenant_id: int | None = None,
        retrieval_mode: str | None = None,
    ) -> dict[str, Any]:
        """
        检索并返回详细结果（含元数据，按阈值过滤）。

        返回：
            {
                "has_results": bool,
                "context": "格式化后的文本",
                "chunks": [{"content": "...", "similarity": 0.92, ...}, ...],
                "chunk_count": int,
            }

        异常：
            RetrievalError: 同 retrieve()，链路不可用时抛出而不是伪装成"无结果"。
        """
        result = await self.retrieve_contract(
            query,
            top_k=top_k,
            document_ids=document_ids,
            tenant_id=tenant_id,
            retrieval_mode=retrieval_mode,
        )

        return {
            "has_results": result.has_evidence,
            "has_evidence": result.has_evidence,
            "context": result.context,
            "chunks": result.filtered_chunks,
            "filtered_chunks": result.filtered_chunks,
            "candidates": result.candidates,
            "chunk_count": len(result.filtered_chunks),
            "top_score": result.top_score,
            "score_margin": result.score_margin,
            "rejection_reason": result.rejection_reason,
        }

    def _format_context(self, chunks: list[dict[str, Any]]) -> str:
        """
        将检索结果格式化为 LLM 上下文。

        格式：
            以下是与用户问题相关的文档内容：

            [文档片段 1]
            ...

            ---

            [文档片段 2]
            ...
        """
        if not chunks:
            return ""

        parts = ["以下是与用户问题相关的文档内容：\n"]
        for i, chunk in enumerate(chunks, 1):
            similarity = chunk.get("similarity", 0)
            sim_str = f"（相关度: {similarity:.2f}）" if similarity else ""
            parts.append(f"[文档片段 {i}] {sim_str}")
            parts.append(chunk["content"].strip())
            parts.append("")

        return "\n---\n".join(parts)
