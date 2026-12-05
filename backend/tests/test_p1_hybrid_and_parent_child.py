"""P1-1/P1-2/P1-3 parent-child, keyword, and RRF tests."""

import asyncio
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import delete

from app.core.config import settings
from app.database.session import PostgreSQLAsyncSessionLocal
from app.models.document import DocumentChunk
from app.rag.document_parser import ParsedBlock, ParsedDocument
from app.rag.retriever import RetrievalOptions, Retriever
from app.rag.rrf import fuse_ranked_candidates
from app.rag.text_splitter import TextSplitter
from app.repositories.document_repo import DocumentChunkRepository
from app.services.document_service import DocumentService

pytestmark = pytest.mark.integration


def test_parent_child_splitter_preserves_source_metadata_and_levels():
    splitter = TextSplitter(chunk_size=100, chunk_overlap=10)
    hierarchy = splitter.split_parent_child_blocks(
        [{"content": "政策内容 " * 80, "metadata": {"page_no": 3, "chunk_type": "text"}}],
        parent_size=30,
        parent_overlap=3,
        child_size=10,
        child_overlap=2,
    )

    assert hierarchy
    assert all(parent["parent_token_count"] > 0 for parent in hierarchy)
    assert all(
        child["metadata"]["page_no"] == 3 for parent in hierarchy for child in parent["children"]
    )
    assert all(child["token_count"] > 0 for parent in hierarchy for child in parent["children"])


def test_rrf_merges_duplicate_children_and_orders_by_fused_rank():
    dense = [
        {"chunk_id": 1, "similarity": 0.91, "parent_id": 10},
        {"chunk_id": 2, "similarity": 0.88, "parent_id": 20},
    ]
    keyword = [
        {"chunk_id": 2, "keyword_score": 0.8, "parent_id": 20},
        {"chunk_id": 3, "keyword_score": 0.7, "parent_id": 30},
    ]

    result = fuse_ranked_candidates(dense, keyword, rrf_k=60)

    assert [item.chunk_id for item in result] == [2, 1, 3]
    assert result[0].dense_rank == 2
    assert result[0].keyword_rank == 1
    assert result[0].rrf_score == pytest.approx(1 / 62 + 1 / 61)


class HybridEmbedder:
    is_available = True

    async def embed(self, query):
        return [1.0]


class HybridStore:
    def __init__(self):
        self.calls = []

    async def similarity_search(self, **kwargs):
        self.calls.append(("dense", kwargs))
        return [
            {
                "chunk_id": 1,
                "parent_id": 10,
                "content": "dense child",
                "similarity": 0.91,
                "document_id": 1,
            }
        ]

    async def keyword_search(self, **kwargs):
        self.calls.append(("keyword", kwargs))
        return [
            {
                "chunk_id": 1,
                "parent_id": 10,
                "content": "keyword child",
                "keyword_score": 0.7,
                "document_id": 1,
            },
            {
                "chunk_id": 2,
                "parent_id": 10,
                "content": "same parent",
                "keyword_score": 0.6,
                "document_id": 1,
            },
        ]

    async def get_chunks_by_ids(self, ids, *, tenant_id, document_ids):
        assert tenant_id == 7
        assert document_ids == [1]
        return [
            {
                "chunk_id": 10,
                "document_id": 1,
                "parent_id": None,
                "content": "完整 parent context",
                "token_count": 20,
            }
        ]


@pytest.mark.asyncio
async def test_hybrid_search_uses_both_paths_and_dedupes_parent_context(monkeypatch):
    monkeypatch.setattr(settings, "RETRIEVAL_MODE", "hybrid")
    store = HybridStore()
    retriever = Retriever(HybridEmbedder(), store)

    result = await retriever.retrieve_contract(
        "制度编号 123",
        document_ids=[1],
        tenant_id=7,
    )

    assert result.has_evidence is True
    assert [kind for kind, _ in store.calls] == ["dense", "keyword"]
    assert len(result.filtered_chunks) == 1
    assert result.filtered_chunks[0]["parent_chunk_id"] == 10
    assert result.filtered_chunks[0]["content"] == "完整 parent context"
    assert result.candidates[0]["rrf_score"] > 0
    assert store.calls[0][1]["tenant_id"] == 7
    assert store.calls[1][1]["tenant_id"] == 7


@pytest.mark.asyncio
async def test_comparison_drops_unscored_hits_and_limits_after_parent_dedup(monkeypatch):
    monkeypatch.setattr(settings, "VECTOR_SIMILARITY_THRESHOLD", 0.55)
    monkeypatch.setattr(settings, "VECTOR_MIN_EVIDENCE_CHUNKS", 1)
    monkeypatch.setattr(settings, "VECTOR_MIN_SCORE_MARGIN", 0)

    class Store(HybridStore):
        async def similarity_search(self, **kwargs):
            assert kwargs["top_k"] == 20
            return [
                {
                    "chunk_id": 1,
                    "parent_id": 10,
                    "content": "A1",
                    "similarity": 0.90,
                    "document_id": 1,
                },
                {
                    "chunk_id": 2,
                    "parent_id": 10,
                    "content": "A2",
                    "similarity": 0.85,
                    "document_id": 1,
                },
            ]

        async def keyword_search(self, **kwargs):
            assert kwargs["trigram_threshold"] == 0.14
            return [
                {
                    "chunk_id": chunk_id,
                    "content": str(chunk_id),
                    "document_id": 1,
                    "keyword_score": 1.0,
                }
                for chunk_id in (3, 4, 5)
            ]

        async def score_candidates(self, vector, ids, *, document_ids, tenant_id):
            assert set(ids) == {3, 4, 5}
            assert document_ids == [1] and tenant_id == 7
            return {4: 0.54, 5: 0.56}

    options = RetrievalOptions(20, 50, "tsvector_trgm", 0.14, 60)
    result = await Retriever(HybridEmbedder(), Store()).retrieve_contract(
        "审批",
        top_k=2,
        document_ids=[1],
        tenant_id=7,
        retrieval_mode="hybrid",
        options=options,
        query_embedding=[1.0],
    )
    assert {chunk["chunk_id"] for chunk in result.candidates} == {1, 2, 3, 4, 5}
    assert [chunk["parent_chunk_id"] for chunk in result.filtered_chunks] == [10, 5]


def test_document_service_writes_parent_then_child_rows(tmp_path, monkeypatch):
    class Parser:
        def parse_document(self, *_):
            return ParsedDocument(
                blocks=[
                    ParsedBlock(
                        "POLICY-123 approval limit is 2000 RMB. " * 20,
                        {"page_no": 2, "chunk_type": "text"},
                    )
                ],
                issues=[],
                parser_name="test",
                parser_version="1",
            )

    class Repo:
        async def update_status(self, *args, **kwargs):
            doc.status = args[1]
            doc.chunk_count = args[2] if len(args) > 2 and args[2] is not None else doc.chunk_count
            return doc

    class ChunkRepo:
        def __init__(self):
            self.rows = []
            self.next_id = 1

        async def bulk_create(self, rows):
            created = []
            for row in rows:
                obj = SimpleNamespace(id=self.next_id, **row)
                self.next_id += 1
                created.append(obj)
            self.rows.extend(created)
            return created

        async def get_by_document(self, *_):
            return self.rows

    class Embedder:
        is_available = True

        async def embed_batch(self, texts):
            return [[0.1] * 1024 for _ in texts]

    class VectorStore:
        def __init__(self):
            self.calls = []

        async def store_embeddings(self, ids, vectors):
            self.calls.append((ids, vectors))

    doc = SimpleNamespace(
        id=91,
        tenant_id=7,
        knowledge_base_id=8,
        access_scope="tenant",
        document_version="1",
        filename="policy.txt",
        file_type="txt",
        file_size=10,
        status="pending",
        chunk_count=0,
        parse_warnings=None,
        parser_version=None,
        error_message=None,
        created_at=datetime(2026, 1, 1),
        updated_at=datetime(2026, 1, 1),
    )
    service = DocumentService.__new__(DocumentService)
    service.parser = Parser()
    service.doc_repo = Repo()
    service.chunk_repo = ChunkRepo()
    service.splitter = TextSplitter(chunk_size=100, chunk_overlap=10)
    service.embedder = Embedder()
    service.vector_store = VectorStore()
    service.pg_db = SimpleNamespace()

    from unittest.mock import AsyncMock

    service.doc_repo.assert_lease = AsyncMock(return_value=doc)
    service.chunk_repo.lock_document = AsyncMock()
    service.chunk_repo.delete_by_document = AsyncMock()

    async def create(**kwargs):
        return (await service.chunk_repo.bulk_create([kwargs]))[0]

    service.chunk_repo.create = create
    service.mysql_db = SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock(), flush=AsyncMock())
    service.pg_db = SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock())
    monkeypatch.setattr("app.core.cache.invalidate_document_cache", AsyncMock())

    async def process():
        prepared = await service.prepare_document(Path(tmp_path / "policy.txt"), "txt")
        return await service.publish_document(doc.id, prepared, "fixture-lease")

    result = asyncio.run(process())

    assert result.document.status == "completed"
    assert service.chunk_repo.rows[0].chunk_level == "parent"
    assert all(row.chunk_level == "child" for row in service.chunk_repo.rows[1:])
    assert all(
        row.parent_id == service.chunk_repo.rows[0].id for row in service.chunk_repo.rows[1:]
    )
    assert len(service.vector_store.calls) == 1
    assert len(service.vector_store.calls[0][0]) == len(service.chunk_repo.rows) - 1


@pytest.mark.integration
@pytest.mark.asyncio
async def test_postgres_keyword_modes_filter_scope_and_return_source(db_available):
    if not db_available:
        pytest.skip("MySQL/PG 端口不可达，跳过集成测试")
    document_id = 9_999_992
    tenant_id = 9_998
    async with PostgreSQLAsyncSessionLocal() as session:
        session.add(
            DocumentChunk(
                document_id=document_id,
                tenant_id=tenant_id,
                knowledge_base_id=tenant_id,
                chunk_index=0,
                chunk_level="child",
                token_count=8,
                chunk_type="text",
                access_scope="private",
                document_version="1",
                content="差旅报销住宿标准 POLICY-123 limit 2000 RMB",
            )
        )
        await session.commit()
        repo = DocumentChunkRepository(session)

        exact = await repo.keyword_search(
            "POLICY-123",
            top_k=5,
            document_ids=[document_id],
            tenant_id=tenant_id,
            search_mode="tsvector",
        )
        trigram = await repo.keyword_search(
            "住宿标准",
            top_k=5,
            document_ids=[document_id],
            tenant_id=tenant_id,
            search_mode="trigram",
        )
        denied = await repo.keyword_search(
            "POLICY-123",
            top_k=5,
            document_ids=[document_id],
            tenant_id=tenant_id + 1,
            search_mode="tsvector_trgm",
        )

        assert exact
        assert trigram
        assert exact[0]["keyword_source"] == "tsvector"
        assert trigram[0]["keyword_source"] == "trigram"
        assert denied == []
        await session.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document_id))
        await session.commit()
