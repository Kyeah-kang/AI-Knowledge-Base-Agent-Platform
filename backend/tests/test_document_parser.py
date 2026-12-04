"""P0-2 parser adapter and source metadata tests."""

import asyncio
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.rag.document_parser import (
    DocumentParser,
    DocxParserAdapter,
    ParsedDocument,
    PdfParserAdapter,
)
from app.rag.text_splitter import TextSplitter
from app.services.document_service import DocumentService

pytestmark = pytest.mark.unit


def _make_text_pdf(path: Path) -> None:
    import fitz

    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), "Travel policy: hotel limit is 600 RMB.")
    document.save(path)
    document.close()


def _make_empty_pdf(path: Path) -> None:
    import fitz

    document = fitz.open()
    document.new_page()
    document.save(path)
    document.close()


def _make_docx_with_table(path: Path) -> None:
    from docx import Document

    document = Document()
    document.add_heading("差旅管理", level=1)
    document.add_paragraph("员工出差需要提前审批。")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "城市"
    table.cell(0, 1).text = "住宿上限"
    table.cell(1, 0).text = "一线城市"
    table.cell(1, 1).text = "600 元"
    document.save(path)


def test_text_pdf_keeps_page_metadata_and_does_not_call_ocr(tmp_path, monkeypatch):
    pdf = tmp_path / "text.pdf"
    _make_text_pdf(pdf)
    called = False

    def fail_ocr(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("text PDF should not call OCR")

    monkeypatch.setattr(PdfParserAdapter, "_ocr_page", staticmethod(fail_ocr))
    result = DocumentParser().parse_document(str(pdf), "pdf")

    assert not result.has_errors
    assert result.blocks[0].metadata["page_no"] == 1
    assert result.blocks[0].metadata["chunk_type"] == "text"
    assert "600 RMB" in result.text
    assert called is False


def test_empty_pdf_triggers_ocr_and_preserves_ocr_metadata(tmp_path, monkeypatch):
    pdf = tmp_path / "scan.pdf"
    _make_empty_pdf(pdf)
    monkeypatch.setattr(
        PdfParserAdapter,
        "_ocr_page",
        staticmethod(lambda page, page_no: ("扫描件制度内容", None)),
    )
    result = DocumentParser().parse_document(str(pdf), "pdf")

    assert not result.has_errors
    assert result.blocks[0].metadata == {
        "page_no": 1,
        "section_path": None,
        "chunk_type": "ocr",
        "ocr_used": True,
    }


def test_ocr_failure_is_explicit(tmp_path, monkeypatch):
    pdf = tmp_path / "scan.pdf"
    _make_empty_pdf(pdf)
    monkeypatch.setattr(
        PdfParserAdapter,
        "_ocr_page",
        staticmethod(
            lambda page, page_no: (
                "",
                SimpleNamespace(
                    code="ocr_failed", message="OCR boom", severity="error", page_no=page_no
                ),
            )
        ),
    )
    result = DocumentParser().parse_document(str(pdf), "pdf")

    assert result.has_errors
    assert result.issues[0].code == "ocr_failed"
    assert result.issues[0].page_no == 1


def test_docx_parses_heading_and_table_metadata(tmp_path):
    docx = tmp_path / "policy.docx"
    _make_docx_with_table(docx)
    result = DocxParserAdapter().parse(str(docx))

    assert not result.has_errors
    assert any(block.metadata["chunk_type"] == "table" for block in result.blocks)
    table = next(block for block in result.blocks if block.metadata["chunk_type"] == "table")
    assert table.metadata["table_no"] == 1
    assert table.metadata["section_path"] == "差旅管理"
    assert "600 元" in table.content


def test_pdf_table_becomes_independent_block(monkeypatch, tmp_path):
    pdf = tmp_path / "table.pdf"
    _make_text_pdf(pdf)

    class FakeTable:
        def extract(self):
            return [["字段", "值"], ["部门", "技术部"]]

    class FakeTables:
        tables = [FakeTable()]

    monkeypatch.setattr("fitz.Page.find_tables", lambda page: FakeTables())
    result = DocumentParser().parse_document(str(pdf), "pdf")

    table = next(block for block in result.blocks if block.metadata["chunk_type"] == "table")
    assert table.metadata["table_no"] == 1
    assert "技术部" in table.content


def test_split_blocks_preserves_page_and_table_boundaries():
    splitter = TextSplitter(chunk_size=12, chunk_overlap=2)
    chunks = splitter.split_blocks(
        [
            {"content": "page one content", "metadata": {"page_no": 1, "chunk_type": "text"}},
            {
                "content": "| A | B |\n|---|---|\n| 1 | 2 |",
                "metadata": {"page_no": 2, "chunk_type": "table"},
            },
        ]
    )

    assert chunks
    assert all(chunk["metadata"]["page_no"] in (1, 2) for chunk in chunks)
    assert any(chunk["metadata"]["chunk_type"] == "table" for chunk in chunks)


def test_legacy_parse_returns_text_from_structured_result(tmp_path):
    text_file = tmp_path / "policy.txt"
    text_file.write_text("policy content", encoding="utf-8")

    assert DocumentParser().parse(str(text_file), "txt") == "policy content"


def test_document_service_persists_structured_parse_failure(tmp_path):
    class FailingParser:
        def parse_document(self, file_path, file_type):
            return ParsedDocument(
                blocks=[],
                issues=[
                    SimpleNamespace(
                        code="ocr_failed", message="OCR boom", severity="error", page_no=2
                    )
                ],
                parser_name="pymupdf+tesseract",
                parser_version="1",
            )

    class RecordingRepo:
        def __init__(self, doc):
            self.doc = doc
            self.calls = []

        async def update_status(self, *args, **kwargs):
            self.calls.append((args, kwargs))
            self.doc.status = args[1]
            self.doc.error_message = kwargs.get("error_message")
            self.doc.parse_error_code = kwargs.get("parse_error_code")
            self.doc.parse_warnings = kwargs.get("parse_warnings")
            self.doc.parser_version = kwargs.get("parser_version")
            return self.doc

    doc = SimpleNamespace(
        id=9,
        knowledge_base_id=1,
        tenant_id=1,
        access_scope="private",
        document_version="1",
        filename="scan.pdf",
        file_type="pdf",
        file_size=10,
        file_path="scan.pdf",
        status="pending",
        chunk_count=0,
        error_message=None,
        parse_error_code=None,
        parse_warnings=None,
        parser_version=None,
        created_at=datetime(2026, 1, 1),
        updated_at=datetime(2026, 1, 1),
    )
    service = DocumentService.__new__(DocumentService)
    service.parser = FailingParser()
    service.doc_repo = RecordingRepo(doc)
    service.splitter = TextSplitter()
    service.pg_db = None
    service.embedder = SimpleNamespace(is_available=False)

    result = asyncio.run(service._process_document(doc, tmp_path / "scan.pdf", "pdf"))

    assert result.document.status == "failed"
    assert result.document.parse_error_code == "ocr_failed"
    assert result.document.parser_version == "pymupdf+tesseract@1"
    assert result.document.parse_warnings["issues"][0]["page_no"] == 2


def test_document_service_passes_source_metadata_to_chunk_repository(tmp_path):
    class Parser:
        def parse_document(self, file_path, file_type):
            return ParsedDocument(
                blocks=[
                    SimpleNamespace(
                        content="page text",
                        metadata={"page_no": 3, "section_path": "Policy", "chunk_type": "text"},
                    ),
                    SimpleNamespace(
                        content="| A | B |",
                        metadata={"page_no": 4, "table_no": 1, "chunk_type": "table"},
                    ),
                ],
                issues=[],
                parser_name="test",
                parser_version="1",
            )

    class ChunkRepo:
        def __init__(self):
            self.rows = []

        async def bulk_create(self, rows):
            self.rows = rows

        async def get_by_document(self, document_id):
            return []

    class Repo:
        async def update_status(self, *args, **kwargs):
            return doc

    doc = SimpleNamespace(
        id=10,
        knowledge_base_id=2,
        tenant_id=7,
        access_scope="tenant",
        document_version="3",
        filename="policy.txt",
        file_type="txt",
        file_size=10,
        file_path="policy.txt",
        status="pending",
        chunk_count=0,
        error_message=None,
        parse_error_code=None,
        parse_warnings=None,
        parser_version=None,
        created_at=datetime(2026, 1, 1),
        updated_at=datetime(2026, 1, 1),
    )
    service = DocumentService.__new__(DocumentService)
    service.parser = Parser()
    service.doc_repo = Repo()
    service.chunk_repo = ChunkRepo()
    service.splitter = TextSplitter(chunk_size=100, chunk_overlap=0)
    service.embedder = SimpleNamespace(is_available=False)
    service.pg_db = SimpleNamespace(rollback=lambda: None)

    asyncio.run(service._process_document(doc, tmp_path / "policy.txt", "txt"))

    assert len(service.chunk_repo.rows) == 2
    assert service.chunk_repo.rows[0]["page_no"] == 3
    assert service.chunk_repo.rows[0]["section_path"] == "Policy"
    assert service.chunk_repo.rows[1]["chunk_type"] == "table"
    assert service.chunk_repo.rows[1]["access_scope"] == "tenant"
