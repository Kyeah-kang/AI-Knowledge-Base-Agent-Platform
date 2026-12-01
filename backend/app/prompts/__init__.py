"""
 提示词包（P2-5）

导入本包即完成模板注册（rag / agent 模块在 import 时调用 registry.register）。
"""

from app.prompts import agent, rag  # noqa: F401 - 导入即注册
from app.prompts.guard import FILTERED_MARK, sanitize, scan, scrub_output, wrap_context
from app.prompts.registry import (
    PromptNotFoundError,
    PromptRegistry,
    PromptTemplate,
    registry,
)

__all__ = [
    "FILTERED_MARK",
    "PromptNotFoundError",
    "PromptRegistry",
    "PromptTemplate",
    "registry",
    "sanitize",
    "scan",
    "scrub_output",
    "wrap_context",
]
