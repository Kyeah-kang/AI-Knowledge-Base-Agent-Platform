"""Prepare document content without database transactions or mutable ORM objects."""

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.rag.document_parser import ParsedBlock, ParsedDocument


@dataclass
class PreparedDocument:
    status: str = "failed"
    groups: list[dict[str, Any]] = field(default_factory=list)
    embeddings: list[list[float]] | None = None
    parser_version: str | None = None
    parse_warnings: dict | None = None
    parse_error_code: str | None = None
    error_message: str | None = None


async def prepare_document(
    parser, splitter, embedder, path: Path, file_type: str
) -> PreparedDocument:
    result = PreparedDocument()
    try:
        if hasattr(parser, "parse_document"):
            parsed = await asyncio.to_thread(parser.parse_document, str(path), file_type)
        else:
            text = await asyncio.to_thread(parser.parse, str(path), file_type)
            parsed = ParsedDocument([ParsedBlock(text, {})], [], "legacy", "1")
    except Exception as exc:
        result.error_message = f"文档解析失败：{exc}"
        result.parse_error_code = "invalid_document"
        return result
    result.parser_version = f"{parsed.parser_name}@{parsed.parser_version}"
    issues = [
        {
            "code": issue.code,
            "message": issue.message,
            "severity": issue.severity,
            "page_no": issue.page_no,
        }
        for issue in parsed.issues
    ]
    warnings = [issue for issue in issues if issue["severity"] == "warning"]
    result.parse_warnings = {"issues": warnings} if warnings else None
    fatal = next((issue for issue in parsed.issues if issue.severity == "error"), None)
    if fatal:
        result.error_message = fatal.message
        result.parse_error_code = fatal.code
        result.parse_warnings = {"issues": issues}
        return result
    if not parsed.blocks or not parsed.text.strip():
        result.error_message, result.parse_error_code = (
            "文档解析结果为空，没有可索引的文本",
            "empty_text",
        )
        return result
    try:
        if hasattr(splitter, "split_parent_child_blocks"):
            result.groups = await asyncio.to_thread(
                splitter.split_parent_child_blocks,
                [{"content": block.content, "metadata": block.metadata} for block in parsed.blocks],
                parent_size=settings.PARENT_CHUNK_SIZE_TOKENS,
                parent_overlap=settings.PARENT_CHUNK_OVERLAP_TOKENS,
                child_size=settings.CHILD_CHUNK_SIZE_TOKENS,
                child_overlap=settings.CHILD_CHUNK_OVERLAP_TOKENS,
            )
        else:
            chunks = await asyncio.to_thread(splitter.split_text, parsed.text)
            result.groups = [
                {
                    "children": [
                        {
                            "content": chunk["content"],
                            "metadata": chunk.get("metadata", {}),
                            "token_count": len(chunk["content"]),
                        }
                        for chunk in chunks
                    ]
                }
            ]
    except Exception as exc:
        result.error_message = f"文本切片失败：{exc}"
        return result
    children = [child for group in result.groups for child in group["children"]]
    if not children:
        result.error_message = "文本切片结果为空"
        return result
    if not embedder.is_available:
        result.error_message = "未配置 Embedding 服务（EMBEDDING_API_KEY 为空），该文档将检索不到"
        return result
    try:
        result.embeddings = await embedder.embed_batch([child["content"] for child in children])
        if len(result.embeddings) != len(children):
            raise RuntimeError("向量数量与切片数量不一致")
    except Exception as exc:
        result.embeddings = None
        result.error_message = f"向量生成失败：{exc}"
        return result
    result.status = "completed"
    return result
