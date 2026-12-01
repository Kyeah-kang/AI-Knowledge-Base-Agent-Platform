"""
VectorStore — pgvector 向量存储与检索

封装 DocumentChunkRepository 的向量操作，提供高层 API：
  - 存储 embedding 到指定 chunk
  - 批量存储 embeddings
  - 相似度搜索（按文档 ID 范围过滤）

用法：
    vector_store = VectorStore(pg_db)
    results = await vector_store.similarity_search(
        query_embedding=[...], top_k=5, kb_id=1
    )
"""

import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.document_repo import DocumentChunkRepository

logger = logging.getLogger(__name__)


class VectorStore:
    """
    向量存储 — pgvector 操作封装

    职责：
      1. 向量存储（批量/单个）
      2. 相似度搜索
      3. 结果格式化
    """

    def __init__(self, pg_db: AsyncSession):
        """
        参数：
            pg_db: PostgreSQL 异步会话
        """
        self.pg_db = pg_db
        self.chunk_repo = DocumentChunkRepository(pg_db)

    async def similarity_search(
        self,
        query_embedding: list[float],
        top_k: int = 5,
        document_ids: list[int] | None = None,
        tenant_id: int | None = None,
    ) -> list[dict[str, Any]]:
        """
        向量相似度搜索。

        参数：
            query_embedding: 查询向量
            top_k: 返回前 K 条结果
            document_ids: 可选，限定文档 ID 列表

        返回：
            [
                {
                    "chunk_id": 1,
                    "document_id": 1,
                    "content": "切片内容...",
                    "chunk_index": 0,
                    "similarity": 0.92,
                },
                ...
            ]
        """
        results = await self.chunk_repo.similarity_search(
            query_embedding=query_embedding,
            top_k=top_k,
            document_ids=document_ids,
            tenant_id=tenant_id,
        )

        return [
            {
                "chunk_id": chunk.id,
                "document_id": chunk.document_id,
                "parent_id": chunk.parent_id,
                "chunk_level": chunk.chunk_level,
                "token_count": chunk.token_count,
                "content": chunk.content,
                "chunk_index": chunk.chunk_index,
                "similarity": round(similarity, 4),
                "tenant_id": chunk.tenant_id,
                "knowledge_base_id": chunk.knowledge_base_id,
                "page_no": chunk.page_no,
                "section_path": chunk.section_path,
                "chunk_type": chunk.chunk_type,
                "access_scope": chunk.access_scope,
                "document_version": chunk.document_version,
            }
            for chunk, similarity in results
        ]

    async def score_candidates(
        self,
        query_embedding: list[float],
        chunk_ids: list[int],
        *,
        document_ids: list[int] | None,
        tenant_id: int | None,
    ) -> dict[int, float]:
        return await self.chunk_repo.score_candidates(
            query_embedding, chunk_ids, document_ids=document_ids, tenant_id=tenant_id
        )

    async def keyword_search(
        self,
        query: str,
        top_k: int = 50,
        document_ids: list[int] | None = None,
        tenant_id: int | None = None,
        search_mode: str | None = None,
        trigram_threshold: float | None = None,
    ) -> list[dict[str, Any]]:
        results = await self.chunk_repo.keyword_search(
            query_text=query,
            top_k=top_k,
            document_ids=document_ids,
            tenant_id=tenant_id,
            search_mode=search_mode,
            trigram_threshold=trigram_threshold,
        )
        return [
            {
                "chunk_id": item["chunk"].id,
                "parent_id": item["chunk"].parent_id,
                "chunk_level": item["chunk"].chunk_level,
                "token_count": item["chunk"].token_count,
                "document_id": item["chunk"].document_id,
                "content": item["chunk"].content,
                "chunk_index": item["chunk"].chunk_index,
                "keyword_score": round(item["keyword_score"], 6),
                "tsvector_score": round(item["tsvector_score"], 6),
                "trigram_score": round(item["trigram_score"], 6),
                "keyword_source": item["keyword_source"],
                "tenant_id": item["chunk"].tenant_id,
                "knowledge_base_id": item["chunk"].knowledge_base_id,
                "page_no": item["chunk"].page_no,
                "section_path": item["chunk"].section_path,
                "chunk_type": item["chunk"].chunk_type,
                "access_scope": item["chunk"].access_scope,
                "document_version": item["chunk"].document_version,
            }
            for item in results
        ]

    async def get_chunks_by_ids(
        self,
        chunk_ids: list[int],
        tenant_id: int | None = None,
        document_ids: list[int] | None = None,
    ) -> list[dict[str, Any]]:
        chunks = await self.chunk_repo.get_by_ids(
            chunk_ids, tenant_id=tenant_id, document_ids=document_ids
        )
        return [
            {
                "chunk_id": chunk.id,
                "parent_id": chunk.parent_id,
                "chunk_level": chunk.chunk_level,
                "token_count": chunk.token_count,
                "document_id": chunk.document_id,
                "content": chunk.content,
                "chunk_index": chunk.chunk_index,
                "tenant_id": chunk.tenant_id,
                "knowledge_base_id": chunk.knowledge_base_id,
                "page_no": chunk.page_no,
                "section_path": chunk.section_path,
                "chunk_type": chunk.chunk_type,
                "access_scope": chunk.access_scope,
                "document_version": chunk.document_version,
            }
            for chunk in chunks
        ]

    async def store_embedding(self, chunk_id: int, embedding: list[float]) -> None:
        """存储单个切片的向量嵌入"""
        await self.chunk_repo.update_embedding(chunk_id, embedding)

    async def store_embeddings(
        self, chunk_ids: list[int], embeddings: list[list[float]]
    ) -> None:
        """批量存储向量嵌入"""
        await self.chunk_repo.update_embeddings_batch(chunk_ids, embeddings)
