import asyncio
import os
import subprocess
import sys
import threading
from datetime import timedelta
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.core.config import settings
from app.database.session import MySQLAsyncSessionLocal, PostgreSQLAsyncSessionLocal
from app.models.document import Document, DocumentChunk
from app.models.knowledge_base import KnowledgeBase
from app.models.user import User
from app.repositories.document_repo import DocumentRepository, LostDocumentLease
from app.repositories.tenant_repo import TenantRepository
from app.services.document_service import DocumentService
from app.utils.datetime_utils import utc_now

pytestmark = pytest.mark.integration


@pytest_asyncio.fixture
async def document(tmp_path, monkeypatch):
    from app.rag.embeddings import EmbeddingService

    async def embeddings(self, texts):
        return [[0.1] * settings.EMBEDDING_DIMENSION for _ in texts]

    monkeypatch.setattr(EmbeddingService, "embed_batch", embeddings)
    path = tmp_path / "policy.txt"
    path.write_text("出差补贴为每天120元。住宿上限为600元。\n" * 120, encoding="utf-8")
    async with MySQLAsyncSessionLocal() as db:
        user = User(username=f"s1-{uuid4().hex}", hashed_password="test")
        db.add(user)
        await db.flush()
        tenant = await TenantRepository(db).ensure_for_user(user.id)
        kb = KnowledgeBase(
            name="stage1", owner_id=user.id, tenant_id=tenant.id, access_scope="private"
        )
        db.add(kb)
        await db.flush()
        doc = Document(
            knowledge_base_id=kb.id,
            tenant_id=tenant.id,
            filename=path.name,
            file_path=str(path),
            file_type="txt",
            file_size=path.stat().st_size,
            status="pending",
        )
        db.add(doc)
        await db.commit()
        doc_id = doc.id
    # All records live in the isolated test database used by the test runner.
    return doc_id, path


async def claim(doc_id, owner="worker", lease_seconds=60):
    async with MySQLAsyncSessionLocal() as db:
        doc = await DocumentRepository(db).claim_pending_document(
            owner, lease_seconds, document_id=doc_id
        )
        await db.commit()
        return doc


@pytest.mark.asyncio
async def test_claim_changes_status_and_uses_a_per_attempt_token(document):
    doc_id, _ = document
    first = await claim(doc_id)
    assert first.status == "processing"
    assert first.worker_attempts == 1
    assert first.lease_owner != "worker"
    assert await claim(doc_id) is None


@pytest.mark.asyncio
async def test_expired_owner_cannot_renew_or_release_a_new_claim(document):
    doc_id, _ = document
    first = await claim(doc_id)
    async with MySQLAsyncSessionLocal() as db:
        doc = await db.get(Document, doc_id)
        doc.lease_expires_at = utc_now() - timedelta(seconds=1)
        await db.commit()
        repo = DocumentRepository(db)
        await repo.recover_stale_processing(utc_now(), 3)
        await db.commit()
    second = await claim(doc_id)
    assert first.lease_owner != second.lease_owner
    async with MySQLAsyncSessionLocal() as db:
        repo = DocumentRepository(db)
        assert not await repo.renew_lease(doc_id, first.lease_owner, 60)
        await repo.release_lease(doc_id, first.lease_owner)
        await db.commit()
        current = await db.get(Document, doc_id)
        assert current.lease_owner == second.lease_owner
        assert current.worker_attempts == 2


@pytest.mark.asyncio
async def test_preparation_never_holds_a_business_transaction(document):
    doc_id, path = document
    doc = await claim(doc_id)
    async with MySQLAsyncSessionLocal() as db, PostgreSQLAsyncSessionLocal() as pg:
        service = DocumentService(db, pg)
        prepared = await service.prepare_document(path, "txt")
        assert not db.in_transaction()
        assert not pg.in_transaction()
        assert prepared.status == "completed"
        await service.publish_document(doc_id, prepared, doc.lease_owner)
    async with MySQLAsyncSessionLocal() as db, PostgreSQLAsyncSessionLocal() as pg:
        assert (await db.get(Document, doc_id)).status == "completed"
        chunks = list(
            await pg.scalars(select(DocumentChunk).where(DocumentChunk.document_id == doc_id))
        )
        assert any(row.chunk_level == "parent" for row in chunks)
        assert any(row.embedding is not None for row in chunks if row.chunk_level == "child")


@pytest.mark.asyncio
async def test_two_workers_claim_the_same_document_only_once(document):
    doc_id, _ = document
    results = await asyncio.gather(claim(doc_id, "a"), claim(doc_id, "b"))
    assert sum(row is not None for row in results) == 1


@pytest.mark.asyncio
async def test_embedding_failure_preserves_inactive_chunks_for_backfill(document, monkeypatch):
    from app.rag.embeddings import EmbeddingService

    async def fail(*args):
        raise RuntimeError("fixture embedding failure")

    monkeypatch.setattr(EmbeddingService, "embed_batch", fail)
    doc_id, path = document
    doc = await claim(doc_id)
    async with MySQLAsyncSessionLocal() as db, PostgreSQLAsyncSessionLocal() as pg:
        service = DocumentService(db, pg)
        prepared = await service.prepare_document(path, "txt")
        result = await service.publish_document(doc_id, prepared, doc.lease_owner)
        assert result.document.status == "failed"
        assert "fixture embedding failure" in result.message
        rows = list(
            await pg.scalars(select(DocumentChunk).where(DocumentChunk.document_id == doc_id))
        )
        assert rows and all(not row.is_active and row.embedding is None for row in rows)
        current = await db.get(Document, doc_id)
        kb = await db.get(KnowledgeBase, current.knowledge_base_id)
        assert (
            await DocumentRepository(db).get_accessible_documents(
                [current.knowledge_base_id], kb.owner_id, current.tenant_id
            )
            == []
        )


@pytest.mark.asyncio
async def test_old_prepared_result_cannot_publish_after_reclaim(document):
    doc_id, path = document
    old = await claim(doc_id)
    async with MySQLAsyncSessionLocal() as db, PostgreSQLAsyncSessionLocal() as pg:
        prepared = await DocumentService(db, pg).prepare_document(path, "txt")
    async with MySQLAsyncSessionLocal() as db:
        row = await db.get(Document, doc_id)
        row.lease_expires_at = utc_now() - timedelta(seconds=1)
        await db.commit()
        await DocumentRepository(db).recover_stale_processing(utc_now(), 3)
        await db.commit()
    new = await claim(doc_id)
    async with MySQLAsyncSessionLocal() as db, PostgreSQLAsyncSessionLocal() as pg:
        service = DocumentService(db, pg)
        with pytest.raises(LostDocumentLease):
            await service.publish_document(doc_id, prepared, old.lease_owner)
        assert not list(
            await pg.scalars(select(DocumentChunk).where(DocumentChunk.document_id == doc_id))
        )
        await pg.rollback()
        await service.publish_document(doc_id, prepared, new.lease_owner)


@pytest.mark.asyncio
async def test_heartbeat_keeps_ownership_beyond_original_expiration(document, monkeypatch):
    from app.services.document_task_worker import execute_claimed_document

    doc_id, path = document
    monkeypatch.setattr(settings, "DOCUMENT_TASK_LEASE_SECONDS", 10)
    monkeypatch.setattr(settings, "DOCUMENT_TASK_LEASE_RENEW_SECONDS", 0.05)
    renewed_after_expiry = asyncio.Event()
    continue_preparation = asyncio.Event()
    real_renew = DocumentRepository.renew_lease
    async with MySQLAsyncSessionLocal() as db, PostgreSQLAsyncSessionLocal() as pg:
        service = DocumentService(db, pg)
        prepared = await service.prepare_document(path, "txt")
        row = await claim(doc_id, lease_seconds=1)
        original_expiry = row.lease_expires_at

        async def prepare(*args):
            await continue_preparation.wait()
            return prepared

        async def renew(self, *args):
            result = await real_renew(self, *args)
            if result and utc_now() > original_expiry:
                renewed_after_expiry.set()
            return result

        monkeypatch.setattr(service, "prepare_document", prepare)
        monkeypatch.setattr(DocumentRepository, "renew_lease", renew)
        task = asyncio.create_task(
            execute_claimed_document(service, doc_id, path, "txt", row.lease_owner)
        )
        try:
            async with asyncio.timeout(15):
                await renewed_after_expiry.wait()
                assert await claim(doc_id, "competitor") is None
                continue_preparation.set()
                result = await task
            assert result.document.status == "completed"
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_renewal_loss_cancels_preparation_without_publishing(document, monkeypatch):
    from app.services.document_task_worker import DocumentTaskWorker

    doc_id, path = document
    row = await claim(doc_id)
    started, cancelled = asyncio.Event(), asyncio.Event()

    async def prepare(self, *args):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    async def lose(self, *args):
        await started.wait()
        return False

    monkeypatch.setattr(DocumentService, "prepare_document", prepare)
    monkeypatch.setattr(DocumentRepository, "renew_lease", lose)
    async with asyncio.timeout(5):
        await DocumentTaskWorker()._execute(doc_id, str(path), "txt", owner=row.lease_owner)
    assert cancelled.is_set()
    async with MySQLAsyncSessionLocal() as db, PostgreSQLAsyncSessionLocal() as pg:
        assert (await db.get(Document, doc_id)).status == "processing"
        assert not list(
            await pg.scalars(select(DocumentChunk).where(DocumentChunk.document_id == doc_id))
        )


@pytest.mark.asyncio
async def test_interrupted_parser_thread_cannot_publish_after_recovery(document, monkeypatch):
    from app.rag.document_parser import DocumentParser
    from app.services.document_task_worker import execute_claimed_document

    doc_id, path = document
    old = await claim(doc_id)
    parsing, release, finished = threading.Event(), threading.Event(), threading.Event()
    original_parse = DocumentParser.parse_document

    def parse(self, *args):
        if not parsing.is_set():
            parsing.set()
            try:
                if not release.wait(timeout=20):
                    raise TimeoutError("test parser barrier was not released")
                return original_parse(self, *args)
            finally:
                finished.set()
        return original_parse(self, *args)

    async def lose(self, *args):
        assert await asyncio.to_thread(parsing.wait, 5)
        return False

    monkeypatch.setattr(DocumentParser, "parse_document", parse)
    monkeypatch.setattr(DocumentRepository, "renew_lease", lose)
    try:
        async with MySQLAsyncSessionLocal() as db, PostgreSQLAsyncSessionLocal() as pg:
            with pytest.raises(LostDocumentLease):
                async with asyncio.timeout(8):
                    await execute_claimed_document(
                        DocumentService(db, pg), doc_id, path, "txt", old.lease_owner
                    )
            # The cancelled thread is still blocked, while a new attempt takes over.
            current = await db.get(Document, doc_id)
            assert current.status == "processing"
            current.lease_expires_at = utc_now() - timedelta(seconds=1)
            await db.commit()
            await DocumentRepository(db).recover_stale_processing(utc_now(), 3)
            await db.commit()
            new = await claim(doc_id)
            service = DocumentService(db, pg)
            result = await service.publish_document(
                doc_id, await service.prepare_document(path, "txt"), new.lease_owner
            )
            assert result.document.status == "completed"
            before = list(
                await pg.scalars(select(DocumentChunk).where(DocumentChunk.document_id == doc_id))
            )
            release.set()
            assert await asyncio.to_thread(finished.wait, 5)
            await db.refresh(current)
            assert current.status == "completed" and current.worker_attempts == 2
            after = list(
                await pg.scalars(select(DocumentChunk).where(DocumentChunk.document_id == doc_id))
            )
            assert [chunk.id for chunk in after] == [chunk.id for chunk in before]
    finally:
        release.set()


@pytest.mark.asyncio
async def test_process_exit_between_commits_is_recovered_without_duplicate_chunks(document):
    doc_id, _ = document
    path = document[1].with_name("process-exit.txt")
    path.write_text("出差补贴为每天120元。住宿上限为600元。\n" * 12, encoding="utf-8")
    row = await claim(doc_id)
    program = """
import asyncio, os
from pathlib import Path
from app.core.config import settings
from app.database.session import MySQLAsyncSessionLocal, PostgreSQLAsyncSessionLocal
from app.rag.embeddings import EmbeddingService
from app.services.document_service import DocumentService

async def embed(self, texts):
    return [[0.1] * settings.EMBEDDING_DIMENSION for _ in texts]
async def exit_before_mysql_commit():
    os._exit(71)
async def main():
    EmbeddingService.embed_batch = embed
    async with MySQLAsyncSessionLocal() as db, PostgreSQLAsyncSessionLocal() as pg:
        service = DocumentService(db, pg)
        prepared = await service.prepare_document(Path(os.environ["S1_PATH"]), "txt")
        db.commit = exit_before_mysql_commit
        await service.publish_document(int(os.environ["S1_DOC"]), prepared, os.environ["S1_OWNER"])
asyncio.run(main())
"""
    env = dict(os.environ, S1_DOC=str(doc_id), S1_PATH=str(path), S1_OWNER=row.lease_owner)
    process = await asyncio.to_thread(
        subprocess.run, [sys.executable, "-c", program], env=env, capture_output=True, timeout=30
    )
    assert process.returncode == 71, process.stderr.decode(errors="replace")
    async with PostgreSQLAsyncSessionLocal() as pg:
        before = list(
            await pg.scalars(select(DocumentChunk).where(DocumentChunk.document_id == doc_id))
        )
        assert before
    async with MySQLAsyncSessionLocal() as db:
        current = await db.get(Document, doc_id)
        assert current.status == "processing"
        current.lease_expires_at = utc_now() - timedelta(seconds=1)
        await db.commit()
        await DocumentRepository(db).recover_stale_processing(utc_now(), 3)
        await db.commit()
    resumed = await claim(doc_id)
    async with MySQLAsyncSessionLocal() as db, PostgreSQLAsyncSessionLocal() as pg:
        service = DocumentService(db, pg)
        await service.publish_document(
            doc_id, await service.prepare_document(path, "txt"), resumed.lease_owner
        )
        after = list(
            await pg.scalars(select(DocumentChunk).where(DocumentChunk.document_id == doc_id))
        )
        assert len(after) == len(before)
        assert len({(chunk.chunk_level, chunk.chunk_index) for chunk in after}) == len(after)
        assert (await db.get(Document, doc_id)).status == "completed"


@pytest.mark.asyncio
async def test_synchronous_fallback_persists_and_clears_error(document):
    doc_id, path = document
    async with MySQLAsyncSessionLocal() as db, PostgreSQLAsyncSessionLocal() as pg:
        doc = await db.get(Document, doc_id)
        doc.error_message = "previous processing failure"
        doc.parse_error_code = "previous"
        await db.commit()
        result = await DocumentService(db, pg)._process_document(doc, path, "txt")
        assert result.document.status == "completed"
        assert result.document.error_message is None
        assert result.document.parse_error_code is None
        assert result.document.parser_version == "text@1"
        assert result.chunk_count > 0
    async with MySQLAsyncSessionLocal() as db:
        doc = await db.get(Document, doc_id)
        assert doc.status == "completed" and doc.lease_owner is None


@pytest.mark.asyncio
async def test_vector_write_failure_persists_failed_instead_of_false_completion(
    document, monkeypatch
):
    from app.rag.vector_store import VectorStore

    async def fail(*args):
        raise RuntimeError("fixture vector write failed")

    monkeypatch.setattr(VectorStore, "store_embeddings", fail)
    doc_id, path = document
    async with MySQLAsyncSessionLocal() as db, PostgreSQLAsyncSessionLocal() as pg:
        doc = await db.get(Document, doc_id)
        result = await DocumentService(db, pg)._process_document(doc, path, "txt")
        assert result.document.status == "failed"
        assert "fixture vector write failed" in result.document.error_message
    async with MySQLAsyncSessionLocal() as db, PostgreSQLAsyncSessionLocal() as pg:
        assert (await db.get(Document, doc_id)).status == "failed"
        assert not list(
            await pg.scalars(select(DocumentChunk).where(DocumentChunk.document_id == doc_id))
        )


@pytest.mark.asyncio
async def test_parse_error_and_retry_exhaustion_are_persisted(document, monkeypatch):
    from app.rag.document_parser import DocumentParser, ParsedDocument, ParseIssue

    monkeypatch.setattr(
        DocumentParser,
        "parse_document",
        lambda *args: ParsedDocument(
            [], [ParseIssue("ocr_failed", "OCR fixture", "error", 2)], "fixture", "1"
        ),
    )
    doc_id, path = document
    row = await claim(doc_id)
    async with MySQLAsyncSessionLocal() as db, PostgreSQLAsyncSessionLocal() as pg:
        service = DocumentService(db, pg)
        result = await service.publish_document(
            doc_id, await service.prepare_document(path, "txt"), row.lease_owner
        )
        assert result.document.status == "failed"
        assert result.document.parse_error_code == "ocr_failed"
        assert result.document.parse_warnings["issues"][0]["page_no"] == 2
        current = await db.get(Document, doc_id)
        current.status = "processing"
        current.worker_attempts = 3
        current.lease_expires_at = utc_now() - timedelta(seconds=1)
        await db.commit()
        await DocumentRepository(db).recover_stale_processing(utc_now(), 3)
        await db.commit()
        await db.refresh(current)
        assert current.status == "failed" and current.parse_error_code == "worker_timeout"
    assert await claim(doc_id) is None
