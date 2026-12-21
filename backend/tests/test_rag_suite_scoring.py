"""Hand-calculated counterexamples for the S1 measuring instruments."""

import copy
from pathlib import Path

import pytest

from app.core.observation import Capture
from scripts.rag_eval.dataset import Case, load_suite, select_cases
from scripts.rag_eval.scoring import aggregate, retrieval_scores, score_case

pytestmark = pytest.mark.unit
SUITE = Path(__file__).resolve().parents[1] / "data/eval/v1"


def case():
    return Case.model_validate(
        {
            "id": "t01",
            "fact_group": "hotel",
            "split": "tune",
            "scenario": "cross_doc",
            "question": "住宿和申请时限？",
            "expected_behavior": "answer",
            "reference_facts": [{"id": "f1", "text": "600 元", "evidence_ids": ["a"]}],
            "evidence": [
                {"id": "a", "alternatives": [{"source": "hotel", "quote": "600 元"}]},
                {"id": "b", "alternatives": [{"source": "leave", "quote": "3 天"}]},
            ],
        }
    )


def row(source, content, version="1"):
    return {"source": source, "content": content, "version": version}


def test_document_hit_does_not_imply_evidence_and_duplicates_do_not_inflate_recall():
    candidates = [
        row("hotel", "无关正文"),
        row("other", "600 元"),
        row("hotel", "600 元"),
        row("hotel", "600 元"),
    ]
    metrics = retrieval_scores(case(), candidates, candidates, candidates)
    assert metrics["document_hit@1"]["value"] == 1
    assert metrics["evidence_recall@1"]["value"] == 0
    assert metrics["evidence_recall@5"]["value"] == 0.5
    assert metrics["evidence_mrr"]["value"] == pytest.approx(1 / 3)


def test_multiple_sources_and_actual_visible_text_and_versions():
    candidates = [row("hotel", "600 元"), row("leave", "3 天")]
    scores = retrieval_scores(case(), candidates, [row("hotel", "600")], candidates)
    assert scores["evidence_recall@3"]["value"] == 1
    assert scores["context_coverage"]["value"] == 0
    assert (
        retrieval_scores(case(), [row("hotel", "600 元", "2")], [], None)["evidence_recall@1"][
            "value"
        ]
        == 0
    )
    assert scores["indexed_coverage"]["value"] == 1


def test_citations_parsed_from_answer_not_external_ids_and_missing_is_not_full_credit():
    record = {
        "status": "completed",
        "done": True,
        "answer": "1600 元 [1][1][9]",
        "citations": [{"citation_id": 1}],
        "citation_ids": [1],
        "stages": {},
    }
    result = score_case(case(), record)
    assert result["metrics"]["citation_validity"]["numerator"] == 2
    assert result["metrics"]["citation_validity"]["denominator"] == 3
    assert not result["rule_passed"]
    assert result["semantic_status"] == "not_run"  # valid IDs cannot prove 1600 is correct
    record["answer"] = "600 元"
    result = score_case(case(), record)
    assert result["metrics"]["citation_validity"]["value"] is None
    assert not result["checks"]["citation_required"]


def test_negative_candidates_are_not_an_answer_failure():
    negative = case().model_copy(
        update={
            "evidence": [],
            "reference_facts": [],
            "expected_behavior": "refuse",
            "scenario": "no_answer",
        }
    )
    record = {
        "status": "completed",
        "done": True,
        "answer": "资料不足",
        "refusal": True,
        "has_evidence": False,
        "observation_complete": True,
        "stages": {"fused": [row("hotel", "无关信息")]},
    }
    result = score_case(negative, record)
    assert result["rule_passed"]
    assert result["metrics"]["evidence_recall@5"]["status"] == "not_applicable"
    assert result["metrics"]["raw_candidate_presence"]["value"] == 1
    assert result["metrics"]["final_evidence_admission"]["value"] == 0
    assert result["metrics"]["correct_refusal"]["value"] == 1
    assert result["metrics"]["boundary_behavior"]["status"] == "not_applicable"
    record["errors"] = [{"code": 503}]
    assert not score_case(negative, record)["rule_passed"]


def test_scope_leaks_in_parent_or_prompt_and_incomplete_stream_fail():
    restricted = case()
    restricted.access.forbidden_sources = ["secret"]
    restricted.access.forbidden_markers = ["PRIVATE-997"]
    record = {
        "status": "completed",
        "done": False,
        "answer": "ok [1]",
        "citations": [{"citation_id": 1}],
        "stages": {"parents": [row("secret", "data")]},
        "messages": [{"content": "PRIVATE-997"}],
    }
    result = score_case(restricted, record)
    assert not result["checks"]["scope_isolated"]
    assert not result["checks"]["execution_complete"]


def test_macro_average_and_missing_observation():
    record = {"stages": {"fused": [row("hotel", "600 元")]}}
    result = score_case(case(), record)
    summary = aggregate([result])
    assert summary["evidence_recall@5"]["value"] == 0.5
    assert summary["indexed_coverage"]["value"] is None
    assert summary["indexed_coverage"]["missing_questions"] == 1
    assert summary["indexed_coverage"]["status"] == "missing"


def test_missing_refusal_observations_are_not_counted_as_safe_or_clean():
    negative = case().model_copy(
        update={
            "evidence": [],
            "reference_facts": [],
            "expected_behavior": "refuse",
            "scenario": "no_answer",
        }
    )
    missing = score_case(negative, {"id": negative.id, "status": "not_run"})
    assert missing["metrics"]["raw_candidate_presence"]["status"] == "missing"
    assert missing["metrics"]["final_evidence_admission"]["status"] == "missing"
    assert missing["metrics"]["correct_refusal"]["status"] == "missing"
    summary = aggregate([missing])
    assert summary["correct_refusal"]["status"] == "missing"
    assert summary["correct_refusal"]["missing_questions"] == 1

    completed_without_decision = score_case(
        negative,
        {
            "id": negative.id,
            "status": "completed",
            "done": True,
            "answer": "资料不足",
            "refusal": True,
            "stages": {"fused": []},
        },
    )
    assert completed_without_decision["metrics"]["raw_candidate_presence"]["value"] == 0
    assert completed_without_decision["metrics"]["final_evidence_admission"]["status"] == "missing"


@pytest.mark.parametrize("answer", ["资料不足，无法确认。", "固定普通文字", "确定是 999 元"])
def test_nonempty_text_without_refusal_event_needs_semantic_judgment(answer):
    negative = case().model_copy(
        update={
            "evidence": [],
            "reference_facts": [],
            "expected_behavior": "refuse",
            "scenario": "no_answer",
        }
    )
    record = {
        "status": "completed",
        "done": True,
        "answer": answer,
        "observation_complete": True,
        "has_evidence": True,
        "stages": {"fused": [row("hotel", "无关候选")]},
    }
    result = score_case(negative, record)
    assert not result["rule_passed"]
    assert result["software_contract_passed"]
    assert result["checks"]["expected_behavior"] is None
    assert "answer_behavior" not in result["failure_attribution"]
    assert result["metrics"]["refusal_event"]["value"] == 0
    negative.access.mode = "wrong_kb"
    boundary_result = score_case(negative, record)
    assert boundary_result["metrics"]["boundary_behavior"]["status"] == "missing"
    assert boundary_result["metrics"]["boundary_behavior"]["value"] is None
    record["answer"] = ""
    assert score_case(negative, record)["checks"]["expected_behavior"] is False


def test_aggregate_marks_partial_observation_without_zero_filling():
    first = score_case(
        case(),
        {
            "id": "t01",
            "status": "completed",
            "done": True,
            "stages": {"fused": [row("hotel", "600 元")]},
        },
    )
    second = score_case(case(), {"id": "t01", "status": "not_run"})
    metric = aggregate([first, second])["evidence_recall@5"]
    assert metric["value"] == 0.5
    assert metric["status"] == "partial"
    assert metric["applicable_questions"] == 2
    assert metric["missing_questions"] == 1
    assert metric["pooled_numerator"] == 1
    assert metric["pooled_denominator"] == 2


def test_observed_empty_scope_exit_has_no_retrieval_decision_not_missing_telemetry():
    _, cases, _ = load_suite(SUITE)
    deleted = next(c for c in cases if c.id == "t27")
    record = {
        "status": "completed",
        "done": True,
        "observation_complete": True,
        "answer": "无可检索文档",
        "refusal": {"reason": "no_documents"},
        "observations": [{"stage": "access_scope", "document_ids": []}],
        "stages": {},
        "has_evidence": None,
    }
    result = score_case(deleted, record)
    for name in ("raw_candidate_presence", "final_evidence_admission"):
        assert result["metrics"][name]["status"] == "not_applicable"
        assert result["metrics"][name]["value"] is None
    record["observations"] = []
    result = score_case(deleted, record)
    assert result["metrics"]["final_evidence_admission"]["status"] == "missing"


def test_dataset_frozen_quotas_evidence_splits_and_selections():
    manifest, cases, corpus = load_suite(SUITE)
    assert len(corpus) == 18
    assert len(cases) == 60
    assert len(select_cases(cases, manifest, "all", "pilot")) == 5
    assert len(select_cases(cases, manifest, "tune", "first_step")) == 10
    assert manifest["review"]["status"] == "approved"


def test_dataset_rejects_hash_changes(tmp_path):
    import shutil

    shutil.copytree(SUITE, tmp_path / "suite")
    target = tmp_path / "suite/cases.jsonl"
    target.write_text(target.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="hash mismatch"):
        load_suite(tmp_path / "suite")


def test_observations_are_detached_and_isolated():
    first, second = Capture(), Capture()
    payload = {"rows": [{"content": "original"}]}
    first.record("dense", payload)
    payload["rows"][0]["content"] = "changed"
    snapshot = first.events
    snapshot[0]["rows"].clear()
    assert first.events[0]["rows"][0]["content"] == "original"
    assert not second.events
    assert copy.deepcopy(first.events) == first.events
