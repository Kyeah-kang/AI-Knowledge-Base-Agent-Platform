"""Paired retrieval comparisons using the application's evidence contract."""

import json
import math
import statistics
import time
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.document import DocumentChunk
from app.prompts.guard import sanitize
from app.rag.embeddings import EmbeddingService
from app.rag.retriever import RetrievalOptions, Retriever
from app.rag.vector_store import VectorStore
from scripts.evaluate_rag import (
    EVAL_DIR,
    EVAL_TENANT,
    index_corpus,
    isolated_index,
    load_corpus,
    load_qa,
)

COMPARISON_QA = EVAL_DIR / "qa_retrieval_comparison.jsonl"
TOP_K = 5
BASE_OPTIONS = RetrievalOptions(50, 50, "tsvector_trgm", 0.18, 60)


def normalize(text_value: str) -> str:
    return " ".join(text_value.casefold().split())


def validate_questions(questions: list[dict], corpus: dict[str, str]) -> None:
    ids: set[str] = set()
    source_splits: dict[str, str] = {}
    if {q["split"] for q in questions} != {"tune", "holdout"}:
        raise ValueError("Both tune and holdout splits are required")
    for item in questions:
        source, evidence = item["expected_source"], item["evidence"]
        if item["id"] in ids or not item["question"].strip() or bool(source) != bool(evidence):
            raise ValueError(f"Invalid question: {item['id']}")
        ids.add(item["id"])
        if source:
            if source_splits.setdefault(source, item["split"]) != item["split"]:
                raise ValueError(f"Source is present in both splits: {source}")
            if source not in corpus or any(
                not normalize(span) or normalize(span) not in normalize(corpus[source])
                for span in evidence
            ):
                raise ValueError(f"Evidence does not occur in the source: {item['id']}")


def evidence_rank(item: dict, rows: list[dict]) -> int | None:
    if not item["expected_source"]:
        return None
    return next(
        (
            rank
            for rank, row in enumerate(rows, 1)
            if row["source"] == item["expected_source"]
            and all(normalize(span) in normalize(row["content"]) for span in item["evidence"])
        ),
        None,
    )


def visible_context(context: str, chunks: list[dict], budget: int) -> list[dict]:
    """Use only the text that survives the same guard and budget as Chat."""
    visible = sanitize(context)[0][:budget]
    sections = []
    cursor = 0
    for rank, chunk in enumerate(chunks, 1):
        marker = f"[文档片段 {rank}]"
        offset = visible.find(marker, cursor)
        if offset < 0:
            break
        begin = visible.find("\n", offset)
        if begin < 0:
            break
        end = visible.find(f"[文档片段 {rank + 1}]", begin)
        body = visible[begin + 1 :] if end < 0 else visible[begin + 1 : end]
        sections.append({**chunk, "content": body})
        cursor = begin + 1
    return sections


def summarize(rows: list[dict]) -> dict:
    answerable = [row for row in rows if row["expected_source"]]
    negatives = [row for row in rows if not row["expected_source"]]
    ranks = [row["evidence_rank"] or 0 for row in answerable]
    result = {
        "answerable": len(answerable),
        "no_answer": len(negatives),
        "false_admits": sum(row["has_evidence"] for row in negatives),
        "candidate_evidence_hits": sum(row["candidate_rank"] is not None for row in answerable),
        "source_hits_at_5": sum(row["source_rank"] is not None for row in answerable),
        "evidence_mrr": statistics.mean(1 / rank if rank else 0 for rank in ranks) if ranks else 0,
    }
    for k in (1, 3, 5):
        hits = sum(0 < rank <= k for rank in ranks)
        result[f"evidence_hits_at_{k}"] = hits
        result[f"evidence_recall_at_{k}"] = hits / len(ranks) if ranks else 0
    result["false_admit_rate"] = result["false_admits"] / len(negatives) if negatives else 0
    result["candidate_evidence_recall"] = (
        result["candidate_evidence_hits"] / len(answerable) if answerable else 0
    )
    return result


def latencies(rows: list[dict], key: str) -> dict:
    ordered = sorted(row[key] for row in rows)
    return {"p50": statistics.median(ordered), "p95": ordered[math.ceil(0.95 * len(ordered)) - 1]}


async def evaluate(
    session: AsyncSession,
    ids: dict[int, str],
    questions: list[dict],
    embeddings: dict[str, tuple[list[float], float]],
    options: RetrievalOptions,
    *,
    hybrid: bool,
) -> dict:
    retriever = Retriever(EmbeddingService(), VectorStore(session))
    rows = []
    for index, item in enumerate(questions):
        vector, embed_ms = embeddings[item["id"]]
        arguments = dict(
            top_k=TOP_K,
            document_ids=list(ids),
            tenant_id=EVAL_TENANT,
            retrieval_mode="hybrid" if hybrid else "dense",
            query_embedding=vector,
            options=options,
        )
        if index == 0:
            await retriever.retrieve_contract(item["question"], **arguments)
        started = time.perf_counter()
        result = await retriever.retrieve_contract(item["question"], **arguments)
        retrieval_ms = (time.perf_counter() - started) * 1000
        candidates = [{**chunk, "source": ids[chunk["document_id"]]} for chunk in result.candidates]
        context = visible_context(
            result.context, result.filtered_chunks, settings.PROMPT_MAX_CONTEXT_CHARS
        )
        final = [{**chunk, "source": ids[chunk["document_id"]]} for chunk in context]
        rows.append(
            {
                "id": item["id"],
                "type": item["type"],
                "question": item["question"],
                "expected_source": item["expected_source"],
                "source_rank": next(
                    (
                        rank
                        for rank, chunk in enumerate(final, 1)
                        if chunk["source"] == item["expected_source"]
                    ),
                    None,
                ),
                "candidate_rank": evidence_rank(item, candidates),
                "evidence_rank": evidence_rank(item, final),
                "candidate_count": len(candidates),
                "keyword_only_count": sum(
                    chunk.get("keyword_rank") is not None and chunk.get("dense_rank") is None
                    for chunk in candidates
                ),
                "candidate_ranking": [
                    {
                        key: chunk.get(key)
                        for key in (
                            "chunk_id",
                            "parent_id",
                            "source",
                            "similarity",
                            "dense_rank",
                            "keyword_rank",
                        )
                    }
                    for chunk in candidates
                ],
                "sources": [chunk["source"] for chunk in final],
                "has_evidence": result.has_evidence,
                "rejection_reason": result.rejection_reason,
                "embedding_ms": embed_ms,
                "retrieval_ms": retrieval_ms,
                "with_embedding_ms": retrieval_ms + embed_ms,
                "phase_ms": result.phase_ms,
            }
        )
    return {
        **summarize(rows),
        "options": asdict(options),
        "retrieval_ms": latencies(rows, "retrieval_ms"),
        "with_embedding_ms": latencies(rows, "with_embedding_ms"),
        "by_type": {
            kind: summarize([row for row in rows if row["type"] == kind])
            for kind in sorted({row["type"] for row in rows})
        },
        "per_question": rows,
    }


def passes_gates(report: dict, baseline: dict) -> bool:
    return (
        report["false_admits"] <= baseline["false_admits"]
        and report["retrieval_ms"]["p95"] <= 1.2 * baseline["retrieval_ms"]["p95"]
    )


def quality_order(report: dict, baseline: dict) -> tuple:
    return (
        passes_gates(report, baseline),
        report["evidence_hits_at_5"],
        report["evidence_mrr"],
        -report["retrieval_ms"]["p95"],
    )


async def verify_scope(session: AsyncSession, vector: list[float]) -> None:
    """Verify filtering in recall, exact scoring and parent expansion against PostgreSQL."""
    rows = [
        DocumentChunk(
            document_id=doc,
            tenant_id=tenant,
            is_active=active,
            chunk_level=level,
            chunk_index=0,
            content="SCOPE-997 scope verification",
            embedding=vector if level == "child" else None,
        )
        for doc, tenant, active, level in (
            (9001, EVAL_TENANT, True, "child"),
            (9001, EVAL_TENANT + 1, True, "child"),
            (9001, EVAL_TENANT, False, "child"),
            (9002, EVAL_TENANT, True, "child"),
            (9001, EVAL_TENANT, False, "parent"),
            (9002, EVAL_TENANT, True, "parent"),
        )
    ]
    async with session.begin_nested() as fixture:
        session.add_all(rows)
        await session.flush()
        rows[0].parent_id = rows[-1].id
        await session.flush()
        ids = [row.id for row in rows]
        store = VectorStore(session)
        scope = dict(document_ids=[9001], tenant_id=EVAL_TENANT)
        for mode in ("tsvector", "tsvector_trgm", "trigram"):
            hits = await store.keyword_search("SCOPE-997", search_mode=mode, **scope)
            assert [hit["chunk_id"] for hit in hits] == ids[:1], mode
        hits = await store.similarity_search(vector, **scope)
        assert [hit["chunk_id"] for hit in hits] == ids[:1]
        assert list(await store.score_candidates(vector, ids, **scope)) == ids[:1]
        assert await store.get_chunks_by_ids(ids[-2:], **scope) == []
        result = await Retriever(EmbeddingService(), store).retrieve_contract(
            "SCOPE-997",
            query_embedding=vector,
            options=BASE_OPTIONS,
            retrieval_mode="hybrid",
            **scope,
        )
        assert [hit["parent_chunk_id"] for hit in result.filtered_chunks] == ids[:1]
        await fixture.rollback()


async def run_comparison(qa_path: Path, output_path: Path) -> None:
    questions = load_qa(qa_path)
    validate_questions(questions, dict(load_corpus()))
    tune = [item for item in questions if item["split"] == "tune"]
    holdout = [item for item in questions if item["split"] == "holdout"]
    embedder = EmbeddingService()
    embeddings = {}
    await embedder.embed("检索评测预热")
    for item in questions:
        started = time.perf_counter()
        vector = await embedder.embed(item["question"])
        if not vector:
            raise ValueError(f"Empty query embedding: {item['id']}")
        embeddings[item["id"]] = (vector, (time.perf_counter() - started) * 1000)

    async with isolated_index() as session:
        ids, legacy_count = await index_corpus(session, 500, 50)
        a = await evaluate(
            session, ids, holdout, embeddings, replace(BASE_OPTIONS, dense_top_k=5), hybrid=False
        )

    async with isolated_index() as session:
        ids, child_count = await index_corpus(session, 500, 50, parent_child=True)
        await verify_scope(session, next(iter(embeddings.values()))[0])
        # The permission probes roll back with their savepoint.
        await session.execute(text("ANALYZE pg_temp.document_chunks"))
        baseline = await evaluate(session, ids, tune, embeddings, BASE_OPTIONS, hybrid=False)
        trials = {}
        options = BASE_OPTIONS
        for field, values in (
            ("trigram_threshold", (0.10, 0.14, 0.18, 0.22)),
            ("dense_top_k", (20, 50, 100)),
            ("keyword_top_k", (20, 50, 100)),
            ("rrf_k", (20, 60, 100)),
        ):
            variants = [replace(options, **{field: value}) for value in values]
            for variant in variants:
                if variant not in trials:
                    trials[variant] = await evaluate(
                        session, ids, tune, embeddings, variant, hybrid=True
                    )
            options = max(variants, key=lambda variant: quality_order(trials[variant], baseline))

        fixed = {"A": a}
        for name, variant in (
            ("B", BASE_OPTIONS),
            ("C", replace(BASE_OPTIONS, keyword_mode="tsvector")),
            ("D", BASE_OPTIONS),
        ):
            fixed[name] = await evaluate(
                session, ids, holdout, embeddings, variant, hybrid=name != "B"
            )
        finalist = (
            fixed["D"]
            if options == BASE_OPTIONS
            else await evaluate(session, ids, holdout, embeddings, options, hybrid=True)
        )
        current_behavior = await evaluate(
            session,
            ids,
            holdout,
            embeddings,
            replace(options, require_dense_evidence=False),
            hybrid=True,
        )

    b = fixed["B"]
    changes = [
        {
            "id": base["id"],
            "type": base["type"],
            "question": base["question"],
            "expected_source": base["expected_source"],
            "dense_rank": base["evidence_rank"],
            "hybrid_rank": candidate["evidence_rank"],
            "hybrid_candidate_rank": candidate["candidate_rank"],
            "dense_admitted": base["has_evidence"],
            "hybrid_admitted": candidate["has_evidence"],
        }
        for base, candidate in zip(b["per_question"], finalist["per_question"], strict=True)
        if (base["evidence_rank"], base["has_evidence"])
        != (candidate["evidence_rank"], candidate["has_evidence"])
    ]
    gain = finalist["evidence_hits_at_5"] - b["evidence_hits_at_5"]
    gates = passes_gates(finalist, b)
    recommendation = "hybrid" if gates and gain >= 3 else "dense"
    report = {
        "generated_at": datetime.now(UTC).isoformat(),
        "qa": str(qa_path),
        "embedding_model": settings.EMBEDDING_MODEL_NAME,
        "evidence_threshold": settings.VECTOR_SIMILARITY_THRESHOLD,
        "min_evidence_chunks": settings.VECTOR_MIN_EVIDENCE_CHUNKS,
        "min_score_margin": settings.VECTOR_MIN_SCORE_MARGIN,
        "hnsw_ef_search": settings.HNSW_EF_SEARCH,
        "top_k": TOP_K,
        "context_budget_chars": settings.PROMPT_MAX_CONTEXT_CHARS,
        "indexed_children": {"legacy": legacy_count, "parent_child": child_count},
        "scope_check": "passed",
        "tune_dense": baseline,
        "tuning_trials": list(trials.values()),
        "holdout_controls": fixed,
        "holdout_finalist": finalist,
        "holdout_with_original_evidence_policy": current_behavior,
        "changed_questions": changes,
        "holdout_net_evidence_hits": gain,
        "gates_passed": gates,
        "recommendation": recommendation,
        "recommendation_rule": "Require gates and at least three net holdout evidence hits.",
    }
    with output_path.open("x", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)
    for name, arm in (*fixed.items(), ("finalist", finalist)):
        print(
            f"{name}: evidence@5 {arm['evidence_hits_at_5']}/{arm['answerable']}; "
            f"MRR {arm['evidence_mrr']:.4f}; false admits {arm['false_admits']}/{arm['no_answer']}; "
            f"retrieval p95 {arm['retrieval_ms']['p95']:.2f} ms"
        )
    print(f"Recommended: {recommendation}\nReport: {output_path}")
