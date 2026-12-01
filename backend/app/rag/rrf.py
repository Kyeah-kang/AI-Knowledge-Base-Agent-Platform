"""Reciprocal Rank Fusion for dense and keyword candidate lists."""

from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class RankedCandidate:
    chunk_id: int
    dense_rank: int | None
    keyword_rank: int | None
    dense_similarity: float | None
    keyword_score: float | None
    rrf_score: float
    parent_id: int | None
    payload: dict[str, Any]


def fuse_ranked_candidates(
    dense: list[dict[str, Any]],
    keyword: list[dict[str, Any]],
    rrf_k: int = 60,
) -> list[RankedCandidate]:
    merged: dict[int, RankedCandidate] = {}
    for rank, item in enumerate(dense, start=1):
        chunk_id = int(item["chunk_id"])
        merged[chunk_id] = RankedCandidate(
            chunk_id=chunk_id,
            dense_rank=rank,
            keyword_rank=None,
            dense_similarity=float(item.get("similarity", 0.0)),
            keyword_score=None,
            rrf_score=1 / (rrf_k + rank),
            parent_id=item.get("parent_id"),
            payload=dict(item),
        )

    for rank, item in enumerate(keyword, start=1):
        chunk_id = int(item["chunk_id"])
        candidate = merged.get(chunk_id)
        if candidate is None:
            candidate = RankedCandidate(
                chunk_id=chunk_id,
                dense_rank=None,
                keyword_rank=rank,
                dense_similarity=None,
                keyword_score=float(item.get("keyword_score", 0.0)),
                rrf_score=1 / (rrf_k + rank),
                parent_id=item.get("parent_id"),
                payload=dict(item),
            )
            merged[chunk_id] = candidate
        else:
            candidate.keyword_rank = rank
            candidate.keyword_score = float(item.get("keyword_score", 0.0))
            candidate.rrf_score += 1 / (rrf_k + rank)
            candidate.payload.update(item)

    return sorted(
        merged.values(),
        key=lambda item: (
            -item.rrf_score,
            item.dense_rank if item.dense_rank is not None else 10**9,
            item.keyword_rank if item.keyword_rank is not None else 10**9,
            item.chunk_id,
        ),
    )
