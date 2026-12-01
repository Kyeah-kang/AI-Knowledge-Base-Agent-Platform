"""检索层的稳定数据契约。"""

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class RetrievalResult:
    """召回、阈值裁决和拒答原因的统一表示。"""

    candidates: list[dict[str, Any]] = field(default_factory=list)
    filtered_chunks: list[dict[str, Any]] = field(default_factory=list)
    has_evidence: bool = False
    top_score: float | None = None
    score_margin: float = 0.0
    rejection_reason: str | None = None
    context: str = ""
    phase_ms: dict[str, float] = field(default_factory=dict)

    @property
    def chunks(self) -> list[dict[str, Any]]:
        """兼容旧调用方的命名。"""
        return self.filtered_chunks
