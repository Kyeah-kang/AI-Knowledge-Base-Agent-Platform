"""
文本切片器 — 将长文本分割成适合 LLM 上下文的小块

核心策略：
  1. RecursiveCharacterTextSplitter（LangChain）— 按分隔符递归切分，保持语义完整
  2. 段落分割 — 按 \n\n 切分，每段独立

为什么需要切片？
  - LLM 有上下文窗口限制（如 4K/8K/128K tokens）
  - 一个大文档可能超过限制，需要切成小块
  - RAG 检索时以切片为单位搜索，提高命中精度

用法：
    splitter = TextSplitter(chunk_size=500, chunk_overlap=50)
    chunks = splitter.split_text(content)
    # → [{"content": "...", "index": 0}, {"content": "...", "index": 1}, ...]
"""

from typing import Any

# 可选导入 LangChain 的 RecursiveCharacterTextSplitter
# LangChain 1.x 已把它拆到独立的 langchain-text-splitters 包；
# 旧路径 `langchain.text_splitter` 在 1.x 里已不存在，静默 ImportError 会让切片
# 悄悄退化成"按字符硬切"，同一份文档在不同机器上切出不同结果（P0-9）。
try:
    from langchain_text_splitters import (
        RecursiveCharacterTextSplitter as LangChainSplitter,
    )

    _HAS_LANGCHAIN = True
except ImportError:  # pragma: no cover - 兼容旧环境
    try:
        from langchain.text_splitter import (  # type: ignore[no-redef]
            RecursiveCharacterTextSplitter as LangChainSplitter,
        )

        _HAS_LANGCHAIN = True
    except ImportError:
        LangChainSplitter = None  # type: ignore[assignment]
        _HAS_LANGCHAIN = False


class TextSplitter:
    """
    文本切片器

    默认使用 LangChain 的 RecursiveCharacterTextSplitter，
    如果 LangChain 不可用，降级为按字符数简单切分。
    """

    def __init__(
        self,
        chunk_size: int = 500,  # 每个切片的目标字符数
        chunk_overlap: int = 50,  # 相邻切片的重叠字符数
        separators: list[str] | None = None,  # 分隔符优先级列表
    ):
        """
        参数：
            chunk_size: 每个切片的目标大小（字符数）
            chunk_overlap: 相邻切片的重叠量，保持上下文连贯
            separators: 分隔符优先级，默认按段落→句子→词递进
        """
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.separators = separators or ["\n\n", "\n", "。", ".", " ", ""]

    def split_text(self, text: str) -> list[dict[str, Any]]:
        """
        将文本分割成切片列表。

        返回：
            [
                {"content": "第一段...", "index": 0, "metadata": {}},
                {"content": "第二段...", "index": 1, "metadata": {}},
                ...
            ]
        """
        if _HAS_LANGCHAIN:
            return self._split_with_langchain(text)
        else:
            return self._split_simple(text)

    def split_text_with_metadata(
        self,
        text: str,
        base_metadata: dict | None = None,
    ) -> list[dict[str, Any]]:
        """
        分割文本并为每个切片附加基础元数据。

        参数：
            text: 要切分的文本
            base_metadata: 附加到每个切片的元数据，如 {"page": 1}

        返回：
            每个切片包含 content、index、metadata
        """
        base = base_metadata or {}
        chunks = self.split_text(text)

        for chunk in chunks:
            # 合并基础元数据
            chunk["metadata"] = {**base, **chunk.get("metadata", {})}

        return chunks

    def split_blocks(self, blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Split independent parsed blocks while preserving source metadata.

        Blocks are intentionally split separately so a chunk never crosses a PDF
        page, table, or OCR boundary.
        """
        result: list[dict[str, Any]] = []
        for block in blocks:
            content = str(block.get("content", ""))
            metadata = dict(block.get("metadata") or {})
            for chunk in self.split_text(content):
                result.append(
                    {
                        "content": chunk["content"],
                        "metadata": {**metadata, **chunk.get("metadata", {})},
                    }
                )
        return [
            {"content": item["content"], "index": index, "metadata": item["metadata"]}
            for index, item in enumerate(result)
        ]

    @staticmethod
    def _token_count(text: str) -> int:
        from app.services.llm_service import LLMService

        return LLMService.count_tokens(text)

    def _split_with_token_budget(self, text: str, chunk_size: int, chunk_overlap: int) -> list[str]:
        if _HAS_LANGCHAIN:
            splitter = LangChainSplitter(
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
                separators=self.separators,
                length_function=self._token_count,
            )
            return [doc.page_content for doc in splitter.create_documents([text])]

        # The fallback keeps the same contract when the optional splitter is absent.
        char_size = max(chunk_size * 2, 1)
        char_overlap = min(max(chunk_overlap * 2, 0), char_size - 1)
        original_size, original_overlap = self.chunk_size, self.chunk_overlap
        try:
            self.chunk_size, self.chunk_overlap = char_size, char_overlap
            return [item["content"] for item in self._split_simple(text)]
        finally:
            self.chunk_size, self.chunk_overlap = original_size, original_overlap

    def split_parent_child_blocks(
        self,
        blocks: list[dict[str, Any]],
        parent_size: int,
        parent_overlap: int,
        child_size: int,
        child_overlap: int,
    ) -> list[dict[str, Any]]:
        """Create independent parent contexts and child retrieval chunks."""
        result: list[dict[str, Any]] = []
        parent_index = 0
        for block in blocks:
            content = str(block.get("content", "")).strip()
            if not content:
                continue
            metadata = dict(block.get("metadata") or {})
            parent_texts = (
                [content]
                if metadata.get("chunk_type") == "table"
                else self._split_with_token_budget(content, parent_size, parent_overlap)
            )
            for parent_text in parent_texts:
                child_texts = (
                    [parent_text]
                    if metadata.get("chunk_type") == "table"
                    else self._split_with_token_budget(parent_text, child_size, child_overlap)
                )
                result.append(
                    {
                        "parent_index": parent_index,
                        "parent_content": parent_text,
                        "parent_metadata": metadata,
                        "parent_token_count": self._token_count(parent_text),
                        "children": [
                            {
                                "content": child_text,
                                "metadata": dict(metadata),
                                "token_count": self._token_count(child_text),
                            }
                            for child_text in child_texts
                            if child_text.strip()
                        ],
                    }
                )
                parent_index += 1
        return result

    # ─── 内部实现 ───

    def _split_with_langchain(self, text: str) -> list[dict[str, Any]]:
        """使用 LangChain 的 RecursiveCharacterTextSplitter"""
        splitter = LangChainSplitter(
            chunk_size=self.chunk_size,
            chunk_overlap=self.chunk_overlap,
            separators=self.separators,
            length_function=len,
        )

        docs = splitter.create_documents([text])
        return [
            {
                "content": doc.page_content,
                "index": i,
                "metadata": doc.metadata,
            }
            for i, doc in enumerate(docs)
        ]

    def _split_simple(self, text: str) -> list[dict[str, Any]]:
        """
        简易版分割（LangChain 不可用时的降级方案）。
        按固定字符数切分，优先在换行处断开。
        """
        chunks = []
        start = 0
        text_len = len(text)

        while start < text_len:
            # 计算当前切片的结束位置
            end = start + self.chunk_size

            if end >= text_len:
                # 最后一段
                chunks.append(text[start:])
                break

            # 尽量在换行符处断开
            newline_pos = text.rfind("\n", start, end)
            if newline_pos > start + self.chunk_size // 2:
                end = newline_pos

            chunk_text = text[start:end].strip()
            if chunk_text:
                chunks.append(chunk_text)

            # 移动起始位置（考虑重叠）
            start = end - self.chunk_overlap

        return [{"content": chunk, "index": i, "metadata": {}} for i, chunk in enumerate(chunks)]
