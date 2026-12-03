"""Extensible document parsing adapters with source metadata and OCR diagnostics."""

from __future__ import annotations

import logging
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

from app.core.config import settings
from app.core.exceptions import AppException

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class ParsedBlock:
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ParseIssue:
    code: str
    message: str
    severity: Literal["warning", "error"]
    page_no: int | None = None


@dataclass(slots=True)
class ParsedDocument:
    blocks: list[ParsedBlock]
    issues: list[ParseIssue]
    parser_name: str
    parser_version: str

    @property
    def has_errors(self) -> bool:
        return any(issue.severity == "error" for issue in self.issues)

    @property
    def text(self) -> str:
        return "\n\n".join(block.content for block in self.blocks if block.content.strip())


class ParserAdapter(Protocol):
    parser_name: str
    parser_version: str

    def parse(self, file_path: str) -> ParsedDocument: ...


def _issue(
    code: str,
    message: str,
    severity: Literal["warning", "error"] = "error",
    page_no: int | None = None,
) -> ParseIssue:
    return ParseIssue(code=code, message=message, severity=severity, page_no=page_no)


class TextParserAdapter:
    parser_name = "text"
    parser_version = "1"

    def parse(self, file_path: str) -> ParsedDocument:
        try:
            text = Path(file_path).read_text(encoding="utf-8", errors="replace")
        except Exception as exc:
            return ParsedDocument(
                [], [_issue("invalid_document", str(exc))], self.parser_name, self.parser_version
            )
        if not text.strip():
            return ParsedDocument(
                [], [_issue("empty_text", "文件内容为空")], self.parser_name, self.parser_version
            )
        return ParsedDocument(
            [ParsedBlock(text, {"chunk_type": "text"})], [], self.parser_name, self.parser_version
        )


class DocxParserAdapter:
    parser_name = "python-docx"
    parser_version = "1"

    def parse(self, file_path: str) -> ParsedDocument:
        try:
            from docx import Document as DocxDocument
            from docx.document import Document as _Document
            from docx.oxml.table import CT_Tbl
            from docx.oxml.text.paragraph import CT_P
            from docx.table import Table, _Cell
            from docx.text.paragraph import Paragraph

            document = DocxDocument(file_path)
            blocks: list[ParsedBlock] = []
            issues: list[ParseIssue] = []
            section_path: list[str] = []
            table_no = 0

            def iter_blocks(parent: _Document | _Cell):
                body = parent.element.body if isinstance(parent, _Document) else parent._tc
                for child in body.iterchildren():
                    if isinstance(child, CT_P):
                        yield Paragraph(child, parent)
                    elif isinstance(child, CT_Tbl):
                        yield Table(child, parent)

            for item in iter_blocks(document):
                if isinstance(item, Paragraph):
                    content = item.text.strip()
                    if not content:
                        continue
                    style_name = getattr(item.style, "name", "") or ""
                    match = re.search(r"Heading\s*([1-9])", style_name, re.I)
                    if match:
                        level = int(match.group(1))
                        section_path[:] = section_path[: level - 1]
                        section_path.append(content)
                    blocks.append(
                        ParsedBlock(
                            content,
                            {
                                "chunk_type": "text",
                                "section_path": " / ".join(section_path) or None,
                            },
                        )
                    )
                else:
                    table_no += 1
                    try:
                        markdown = self._table_to_markdown(item)
                    except Exception as exc:
                        issues.append(
                            _issue(
                                "table_extraction_failed", f"DOCX 表格 {table_no} 解析失败：{exc}"
                            )
                        )
                        continue
                    if markdown.strip():
                        blocks.append(
                            ParsedBlock(
                                markdown,
                                {
                                    "chunk_type": "table",
                                    "table_no": table_no,
                                    "section_path": " / ".join(section_path) or None,
                                },
                            )
                        )
            if not blocks:
                issues.append(_issue("empty_text", "Word 文件未能提取出任何文本内容"))
            return ParsedDocument(blocks, issues, self.parser_name, self.parser_version)
        except Exception as exc:
            return ParsedDocument(
                [],
                [_issue("invalid_document", f"Word 文件解析失败：{exc}")],
                self.parser_name,
                self.parser_version,
            )

    @staticmethod
    def _table_to_markdown(table: Any) -> str:
        rows = [
            [cell.text.strip().replace("|", "\\|").replace("\n", " ") for cell in row.cells]
            for row in table.rows
        ]
        if not rows:
            return ""
        width = max(len(row) for row in rows)
        normalized = [row + [""] * (width - len(row)) for row in rows]
        lines = [
            "| " + " | ".join(normalized[0]) + " |",
            "| " + " | ".join(["---"] * width) + " |",
        ]
        lines.extend("| " + " | ".join(row) + " |" for row in normalized[1:])
        return "\n".join(lines)


class PdfParserAdapter:
    parser_name = "pymupdf+tesseract"
    parser_version = "1"

    def parse(self, file_path: str) -> ParsedDocument:
        try:
            import fitz  # type: ignore[import-untyped]
        except ImportError:
            return ParsedDocument(
                [],
                [_issue("invalid_document", "未安装 PyMuPDF，无法解析 PDF")],
                self.parser_name,
                self.parser_version,
            )
        try:
            document = fitz.open(file_path)
        except Exception as exc:
            return ParsedDocument(
                [],
                [_issue("invalid_document", f"PDF 打开失败：{exc}")],
                self.parser_name,
                self.parser_version,
            )

        section_by_page = self._section_by_page(document)
        blocks: list[ParsedBlock] = []
        issues: list[ParseIssue] = []
        table_no = 0
        try:
            for page_index, page in enumerate(document):
                page_no = page_index + 1
                text = (page.get_text("text") or "").strip()
                section_path = section_by_page.get(page_no)
                has_images = bool(page.get_images(full=True))

                if self._needs_ocr(text, has_images):
                    ocr_text, ocr_issue = self._ocr_page(page, page_no)
                    if ocr_issue:
                        issues.append(ocr_issue)
                    elif ocr_text:
                        blocks.append(
                            ParsedBlock(
                                ocr_text,
                                {
                                    "page_no": page_no,
                                    "section_path": section_path,
                                    "chunk_type": "ocr",
                                    "ocr_used": True,
                                },
                            )
                        )
                elif text:
                    blocks.append(
                        ParsedBlock(
                            text,
                            {
                                "page_no": page_no,
                                "section_path": section_path,
                                "chunk_type": "text",
                            },
                        )
                    )

                try:
                    tables = page.find_tables().tables
                except AttributeError:
                    tables = []
                except Exception as exc:
                    issues.append(
                        _issue(
                            "table_extraction_failed",
                            f"PDF 第 {page_no} 页表格解析失败：{exc}",
                            page_no=page_no,
                        )
                    )
                    tables = []
                for table in tables:
                    table_no += 1
                    try:
                        markdown = self._table_to_markdown(table.extract())
                    except Exception as exc:
                        issues.append(
                            _issue(
                                "table_extraction_failed",
                                f"PDF 表格 {table_no} 解析失败：{exc}",
                                page_no=page_no,
                            )
                        )
                        continue
                    if markdown.strip():
                        blocks.append(
                            ParsedBlock(
                                markdown,
                                {
                                    "page_no": page_no,
                                    "section_path": section_path,
                                    "chunk_type": "table",
                                    "table_no": table_no,
                                },
                            )
                        )
            if not blocks and not issues:
                issues.append(_issue("empty_text", "PDF 文件未能提取出任何文本内容"))
            return ParsedDocument(blocks, issues, self.parser_name, self.parser_version)
        finally:
            document.close()

    @staticmethod
    def _section_by_page(document: Any) -> dict[int, str]:
        result: dict[int, str] = {}
        try:
            toc = document.get_toc(simple=True)
        except Exception:
            return result
        path: list[str] = []
        for level, title, page_no, *_ in toc:
            path[:] = path[: max(level - 1, 0)]
            path.append(str(title).strip())
            result[int(page_no)] = " / ".join(path)
        return result

    @staticmethod
    def _needs_ocr(text: str, has_images: bool) -> bool:
        if not settings.OCR_ENABLED:
            return False
        length = len(re.sub(r"\s+", "", text))
        return length == 0 or (has_images and length < settings.OCR_MIN_TEXT_CHARS * 5)

    @staticmethod
    def _ocr_page(page: Any, page_no: int) -> tuple[str, ParseIssue | None]:
        try:
            import pytesseract  # type: ignore[import-untyped]
            from PIL import Image  # type: ignore[import-untyped]
        except ImportError:
            return "", _issue(
                "ocr_unavailable", "未安装 pytesseract 或 Pillow，无法执行 OCR", page_no=page_no
            )
        command = settings.TESSERACT_CMD.strip()
        if command:
            pytesseract.pytesseract.tesseract_cmd = command
        elif shutil.which("tesseract") is None and not os.path.exists(
            getattr(pytesseract.pytesseract, "tesseract_cmd", "")
        ):
            return "", _issue("ocr_unavailable", "系统未找到 Tesseract 可执行文件", page_no=page_no)
        try:
            pixmap = page.get_pixmap(dpi=settings.OCR_DPI, alpha=False)
            image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
            tessdata_dir = settings.OCR_TESSDATA_DIR.strip()
            config = f"--tessdata-dir {tessdata_dir}" if tessdata_dir else ""
            text = pytesseract.image_to_string(
                image, lang=settings.OCR_LANGUAGE, config=config
            ).strip()
            if not text:
                return "", _issue("ocr_failed", "OCR 未返回文本", page_no=page_no)
            return text, None
        except Exception as exc:
            logger.exception("PDF 第 %s 页 OCR 失败", page_no)
            return "", _issue("ocr_failed", f"OCR 执行失败：{exc}", page_no=page_no)

    @staticmethod
    def _table_to_markdown(rows: list[list[Any]]) -> str:
        if not rows:
            return ""
        normalized = [
            [str(value or "").strip().replace("|", "\\|").replace("\n", " ") for value in row]
            for row in rows
        ]
        width = max(len(row) for row in normalized)
        normalized = [row + [""] * (width - len(row)) for row in normalized]
        lines = [
            "| " + " | ".join(normalized[0]) + " |",
            "| " + " | ".join(["---"] * width) + " |",
        ]
        lines.extend("| " + " | ".join(row) + " |" for row in normalized[1:])
        return "\n".join(lines)


class DocumentParser:
    """Dispatch document parsing to format-specific adapters."""

    def __init__(self):
        self._adapters: dict[str, ParserAdapter] = {
            "pdf": PdfParserAdapter(),
            "docx": DocxParserAdapter(),
            "md": TextParserAdapter(),
            "txt": TextParserAdapter(),
            "html": TextParserAdapter(),
        }

    def parse_document(self, file_path: str, file_type: str) -> ParsedDocument:
        adapter = self._adapters.get(file_type.lower())
        if adapter is None:
            return ParsedDocument(
                [], [_issue("invalid_document", f"不支持的文档格式：{file_type}")], "unknown", "1"
            )
        return adapter.parse(file_path)

    def parse(self, file_path: str, file_type: str) -> str:
        """Legacy string API retained for existing callers."""
        parsed = self.parse_document(file_path, file_type)
        if parsed.has_errors:
            first = next(issue for issue in parsed.issues if issue.severity == "error")
            raise AppException(code=400, message=first.message, http_status_code=400)
        if not parsed.text.strip():
            raise AppException(code=400, message="文档解析结果为空", http_status_code=400)
        return parsed.text
