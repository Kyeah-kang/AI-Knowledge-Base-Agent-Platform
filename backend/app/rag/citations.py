"""Citation numbering and validation for generated answers."""

from __future__ import annotations

import re
from typing import Any

# 上下文里用的是 [文档片段 N]，模型通常会照抄；同时兼容纯 [N] 写法。
_CITATION_RE = re.compile(r"\[(?:文档片段\s*)?(\d+)\]")


def number_citations(chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result = []
    for citation_id, chunk in enumerate(chunks, start=1):
        item = dict(chunk)
        item["citation_id"] = citation_id
        result.append(item)
    return result


def validate_citations(answer: str, citations: list[dict[str, Any]]) -> tuple[bool, list[int]]:
    valid = {int(item["citation_id"]) for item in citations}
    found = [int(value) for value in _CITATION_RE.findall(answer or "")]
    if valid and not found:
        return False, []
    invalid = sorted({value for value in found if value not in valid or value <= 0})
    return not invalid, invalid


def citations_for_prompt(citations: list[dict[str, Any]]) -> str:
    lines = []
    for item in citations:
        lines.append(
            f"[{item['citation_id']}] 文档：{item.get('document_name', '未知')}；"
            f"页码：{item.get('page_no') or '未知'}；章节：{item.get('section_path') or '未知'}；"
            f"内容：{item.get('snippet', '')}"
        )
    return "\n".join(lines)
