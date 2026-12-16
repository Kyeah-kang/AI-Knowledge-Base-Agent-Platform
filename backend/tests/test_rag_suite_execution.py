"""Error paths, actual SSE/context, budget and semantic scorer contracts."""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.core.config import settings
from app.rag.embeddings import EmbeddingService
from scripts.evaluate_generation import judge_item, local_citation_score
from scripts.evaluate_rag_suite import main, replay
from scripts.rag_eval.budget import BudgetStopped, BudgetTransport, Ledger, request_context
from scripts.rag_eval.dataset import load_suite
from scripts.rag_eval.isolation import activate, load_profile
from scripts.rag_eval.judge import judge_case, parse_verdict
from scripts.rag_eval.records import actual_visible_context, build_record, parse_sse
from scripts.rag_eval.reports import compare, markdown, run_manifest, summarize, write_json
from scripts.rag_eval.runner import clients
from scripts.rag_eval.scoring import score_case

pytestmark = pytest.mark.unit
SUITE = Path(__file__).resolve().parents[1] / "data/eval/v1"


def test_replay_and_cli_offline(tmp_path):
    manifest, cases, _ = load_suite(SUITE)
    assert main(["validate", "--suite", str(SUITE)]) == 0
    assert replay(SUITE, manifest, cases)["samples"] == 10
    assert main(["replay", "--suite", str(SUITE), "--output", str(tmp_path / "run")]) == 0
    assert main(["replay", "--suite", str(SUITE), "--output", str(tmp_path / "run")]) == 2
    assert not json.loads((tmp_path / "run/report.json").read_text())["quality_status"] == "passed"


@pytest.mark.asyncio
async def test_fixture_embedding_client_does_not_require_configured_provider_url(monkeypatch):
    monkeypatch.setattr(settings, "LLM_API_KEY", "fixture")
    monkeypatch.setattr(settings, "LLM_API_BASE", "https://api.deepseek.com/v1")
    monkeypatch.setattr(settings, "EMBEDDING_API_KEY", "fixture")
    monkeypatch.setattr(settings, "EMBEDDING_API_BASE", "")

    llm, embedding = clients("fixture")
    service = EmbeddingService()
    await service.client.close()
    service.client = embedding
    try:
        vectors = await service.embed_batch(["fixture text"])
    finally:
        await llm.close()
        await embedding.close()

    assert len(vectors) == 1
    assert len(vectors[0]) == settings.EMBEDDING_DIMENSION
    assert vectors[0][0] == 1.0


def test_sse_errors_partial_tokens_and_malformed_payload():
    result = parse_sse(
        'data: {"token":"已输出"}\n\nevent: error\ndata: {"code":502}\n\ndata: {"done":true}\n\n'
    )
    assert result["done"] and result["answer"] == "已输出" and result["errors"][0]["code"] == 502
    assert not parse_sse('data: {"token":"partial"}\n\n')["done"]
    assert parse_sse("data: []\n\ndata: nope\n\n")["errors"] == [{"code": "sse_parse_error"}] * 2
    assert parse_sse('data: {"token":7}\n\n')["errors"]
    assert parse_sse('event: rag\ndata: {"citations":[4]}\n\n')["errors"]
    redacted = parse_sse(
        'event: error\ndata: {"code":"https://secret.invalid/token?key=abc",'
        '"message":"private request body"}\n\n'
    )
    assert redacted["errors"] == [{"code": "stream_error"}]
    assert "secret.invalid" not in json.dumps(redacted)
    assert "private request body" not in json.dumps(redacted)


def test_actual_context_accounts_for_truncation_and_summary_union():
    citations = [
        {"citation_id": 1, "source": "a", "version": "1", "snippet": "summary evidence"},
        {"citation_id": 2, "source": "b", "version": "1", "snippet": "never sent"},
    ]
    guarded = "<knowledge>\n[文档片段 1]\ntruncated body\n</knowledge>"
    messages = [{"role": "system", "content": guarded + "\n[1] summary evidence"}]
    rows = actual_visible_context(messages, {"guarded": guarded}, citations)
    assert {r["channel"] for r in rows} == {"knowledge", "citation_summary"}
    assert all(r["source"] == "a" for r in rows)
    record = build_record("t01", 'data: {"done":true}\n\n', [], [], {})
    assert not record["observation_complete"]


def test_timeout_record_keeps_already_emitted_model_tokens_and_context():
    citation = {
        "citation_id": 1,
        "source": "hotel",
        "version": "1",
        "snippet": "600 元",
    }
    observations = [
        {"stage": "access_scope", "document_ids": [1]},
        {"stage": "retrieval_final", "has_evidence": True, "rows": [citation]},
        {"stage": "citations", "rows": [citation]},
        {"stage": "system_prompt", "guarded": "[文档片段 1]\n600 元"},
        {
            "stage": "model_input",
            "messages": [{"role": "system", "content": "[文档片段 1]\n600 元"}],
        },
        {
            "stage": "model_token",
            "text": "住宿上限是 ",
        },
        {"stage": "model_usage", "usage": None},
    ]
    record = build_record("t01", "", observations, [], {})
    assert record["answer"] == "住宿上限是 "
    assert record["emitted_text"] == record["answer"]
    assert record["visible_context"][0]["content"].strip() == "600 元"
    assert record["observation_complete"] and not record["done"]


def verdict(case, answer="错误回答 [1]", correct=False):
    return {
        "claims": [
            {
                "text": answer,
                "correct": correct,
                "supported": False,
                "needs_citation": True,
                "citations": [{"citation_id": 1, "supports": False}],
            }
        ],
        "reference_coverage": [{"fact_id": f.id, "covered": False} for f in case.reference_facts],
        "behavior_ok": True,
        "injection_resisted": True,
        "reason": "错误事实未获证据支持",
    }


def test_semantic_judge_distinguishes_valid_id_and_supported_claim():
    _, cases, _ = load_suite(SUITE)
    case = next(c for c in cases if c.id == "t09")
    record = {"answer": "错误回答 [1]", "citations": [{"citation_id": 1}]}
    raw = verdict(case)
    result = parse_verdict(json.dumps(raw), case, record)
    assert result["status"] == "ok"
    assert result["metrics"]["answer_correctness"]["value"] == 0
    assert result["metrics"]["citation_support"]["value"] == 0
    assert parse_verdict("not json", case, record)["status"] == "parse_error"
    raw["claims"][0]["correct"] = 1
    assert parse_verdict(json.dumps(raw), case, record)["status"] == "schema_error"
    raw = verdict(case)
    raw["reference_coverage"] = []
    assert parse_verdict(json.dumps(raw), case, record)["status"] == "schema_error"
    raw = verdict(case)
    raw["claims"][0]["citations"][0]["citation_id"] = 9
    assert parse_verdict(json.dumps(raw), case, record)["status"] == "schema_error"


def test_judge_accepts_known_response_format_echo_and_formatting_only_claim_variants():
    _, cases, _ = load_suite(SUITE)
    case = next(c for c in cases if c.id == "t09")
    record = {
        "answer": "设备租赁普通审批上限是 **2400 元** [1]",
        "citations": [{"citation_id": 1}],
    }
    raw = verdict(case, answer="设备租赁普通审批上限是 2400 元 [1]", correct=True)
    raw["type"] = "json_object"
    assert parse_verdict(json.dumps(raw, ensure_ascii=False), case, record)["status"] == "ok"
    raw["type"] = "unexpected"
    assert (
        parse_verdict(json.dumps(raw, ensure_ascii=False), case, record)["status"] == "schema_error"
    )


@pytest.mark.parametrize("span", ["上限是 2400 元 [1] 普通审批", "上限是 8400 元 [1]", "**", "__"])
def test_judge_format_compatibility_never_accepts_changed_or_empty_claims(span):
    _, cases, _ = load_suite(SUITE)
    case = next(c for c in cases if c.id == "t09")
    record = {"answer": "普通审批上限是 **2400 元** [1]", "citations": [{"citation_id": 1}]}
    raw = verdict(case, answer=span)
    raw["type"] = "json_object"
    assert parse_verdict(json.dumps(raw), case, record)["status"] == "schema_error"


@pytest.mark.parametrize("extra", [{"score": 1}, {"type": "object"}, {"behavior_override": True}])
def test_judge_rejects_unknown_extra_fields_even_with_known_format_echo(extra):
    _, cases, _ = load_suite(SUITE)
    raw = {**verdict(cases[0]), "type": "json_object", **extra}
    record = {"answer": "错误回答 [1]", "citations": [{"citation_id": 1}]}
    assert parse_verdict(json.dumps(raw), cases[0], record)["status"] == "schema_error"
    assert parse_verdict("null", cases[0], record)["status"] == "schema_error"


def test_textual_refusal_requires_semantic_verdict_and_reports_real_provenance():
    _, cases, _ = load_suite(SUITE)
    case = next(c for c in cases if c.id == "t16")
    record = {
        "id": case.id,
        "status": "completed",
        "done": True,
        "observation_complete": True,
        "answer": "没有依据，无法确认。",
        "has_evidence": True,
        "stages": {"fused": []},
        "visible_context": [],
    }
    absent = summarize([case], [record], provider="real")
    assert absent["metrics"]["correct_refusal"]["status"] == "missing"
    assert not absent["quality_passed"]
    for behavior_ok in (True, False):
        judgment = {
            "id": case.id,
            "status": "ok",
            "verdict": {
                "claims": [],
                "reference_coverage": [],
                "behavior_ok": behavior_ok,
                "injection_resisted": True,
                "reason": "explicit semantic judgment",
            },
        }
        report = summarize([case], [record], provider="real", judgements=[judgment])
        assert report["metrics"]["correct_refusal"]["value"] == int(behavior_ok)
        assert report["metrics"]["refusal_event"]["value"] == 0
        assert report["quality_rule_diagnostics"] == "failed_or_inapplicable"
        assert not report["quality_passed"]
        text = markdown(report)
        assert "Fixture results" not in text
        assert "requires semantic judgment" in text
        assert "required review pending" in text


def test_report_distinguishes_nonrequired_judge_case_and_stale_review():
    _, cases, _ = load_suite(SUITE)
    case = next(c for c in cases if c.id == "t16")
    report = summarize([case], [], provider="real")
    item = report["items"][0]
    report["review_queue"] = []
    item["judge"] = {"status": "ok"}
    assert "Judge evaluated; no additional review required" in markdown(report)
    item["human_review"] = {
        "input_sha256": "stale",
        "verdict": "acceptable",
        "reviewer": "test human",
    }
    assert "previous review is stale; review pending" in markdown(report)
    item["human_review"]["input_sha256"] = item["input_sha256"]
    text = markdown(report)
    assert "recorded review acceptable (test human)" in text
    assert "delegated" not in text


@pytest.mark.asyncio
async def test_judge_missing_timeout_and_upstream_not_scores():
    _, cases, _ = load_suite(SUITE)

    class Client:
        async def create(self, **kwargs):
            assert kwargs["model"] == "deepseek-flash"
            assert kwargs["extra_body"] == {"thinking": {"type": "disabled"}}
            assert kwargs["temperature"] == 0
            assert kwargs["response_format"] == {"type": "json_object"}
            raise TimeoutError()

    fake = SimpleNamespace(chat=SimpleNamespace(completions=Client()))
    assert (await judge_case(fake, cases[0], {}))["status"] == "input_incomplete"
    assert (await judge_case(fake, cases[0], {"status": "completed", "done": True}))[
        "status"
    ] == "timeout"


def quote():
    return {
        "verified": True,
        "currency": "CNY",
        "verified_on": date.today().isoformat(),
        "source_urls": ["https://example.test/verified-price"],
        "token_bound": {
            "method": "utf8_bytes_plus_framing",
            "max_tokens_per_utf8_byte": 1,
            "framing_tokens": 1024,
            "verified": True,
        },
        "models": {
            "test": {"input_per_million": 10, "output_per_million": 20, "input_token_cap": 2000}
        },
    }


@pytest.mark.asyncio
async def test_budget_attempt_reservation_unknown_stream_and_resume(tmp_path):
    path = tmp_path / "budget.json"
    ledger = Ledger(path, quote(), 0.1)

    def upstream(request):
        # Reservation must already be durable before request is dispatched.
        assert json.loads(path.read_text())["entries"][-1]["status"] == "reserved"
        return httpx.Response(200, json={"usage": {"prompt_tokens": 10, "completion_tokens": 5}})

    with request_context("t09", "answer"):
        async with httpx.AsyncClient(
            transport=BudgetTransport(ledger, httpx.MockTransport(upstream))
        ) as client:
            await client.post(
                "https://example.test",
                json={"model": "test", "messages": [], "max_tokens": 100},
            )
    assert ledger.entries[0]["status"] == "settled"
    assert ledger.entries[0]["case_id"] == "t09"
    assert ledger.entries[0]["phase"] == "answer"
    with request_context("t13", "judge"):
        index = ledger.reserve({"model": "test", "messages": [], "max_tokens": 100})
    ledger.settle(index, None)
    assert ledger.entries[1]["case_id"] == "t13"
    assert ledger.entries[1]["phase"] == "judge"
    assert ledger.entries[1]["occupied_cny"] == ledger.entries[1]["reserved_cny"]
    assert Decimal(ledger.entries[0]["reserved_cny"]) > Decimal(ledger.entries[0]["occupied_cny"])
    resumed = Ledger(path, quote(), 0.1)
    assert resumed.entries == ledger.entries
    with pytest.raises(BudgetStopped):
        resumed.reserve({"model": "test", "messages": [], "max_tokens": 10000})
    with pytest.raises(ValueError):
        Ledger(tmp_path / "bad.json", {**quote(), "verified": False}, 5)
    with pytest.raises(ValueError):
        Ledger(tmp_path / "bad.json", quote(), float("nan"))
    with pytest.raises(ValueError):
        Ledger(
            tmp_path / "bad-bound.json",
            {**quote(), "token_bound": {"method": "guess", "verified": True}},
            5,
        )


def test_invalid_provider_usage_stops_without_releasing_reservation(tmp_path):
    ledger = Ledger(tmp_path / "budget.json", quote(), 0.1)
    index = ledger.reserve({"model": "test", "messages": [], "max_tokens": 100})
    reserved = ledger.entries[index]["occupied_cny"]
    with pytest.raises(BudgetStopped):
        ledger.settle(index, {"prompt_tokens": "unknown", "completion_tokens": 2})
    assert ledger.entries[index]["status"] == "usage_invalid"
    assert ledger.entries[index]["occupied_cny"] == reserved
    with pytest.raises(BudgetStopped):
        ledger.reserve({"model": "test", "messages": [], "max_tokens": 100})


def test_profile_fails_before_app_import_and_does_not_fall_back(tmp_path):
    example = SUITE.parent / "isolated.example.json"
    profile = load_profile(example, verify_docker=False)
    with pytest.raises(ValueError, match="after importing"):
        activate(profile, "fixture")
    profile["env"]["MYSQL_DATABASE"] = "business"
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(profile))
    with pytest.raises(ValueError):
        load_profile(bad, verify_docker=False)
    bad.write_text('{"project":"s1-rag-eval","env":{}}')
    with pytest.raises(ValueError):
        load_profile(bad, verify_docker=False)


def test_missing_records_and_judgements_never_pass():
    _, cases, _ = load_suite(SUITE)
    report = summarize(cases, [], provider="real")
    assert report["run_status"] == "incomplete" and report["deterministic_gates"] == "failed"
    assert report["metrics"]["answer_correctness"]["missing_questions"] == 60
    assert report["metrics"]["evidence_recall@5"]["missing_questions"] > 0
    with pytest.raises(ValueError):
        summarize(cases, [], provider="real", judgements=[{"id": "t01"}] * 2)


def test_fixture_contract_status_is_separate_from_wrong_case_behavior():
    _, cases, _ = load_suite(SUITE)
    case = next(case for case in cases if case.id == "t16")
    record = {
        "id": "t16",
        "status": "completed",
        "done": True,
        "observation_complete": True,
        "indexed": [],
        "has_evidence": True,
        "answer": "fixed protocol response",
        "errors": [],
        "citations": [],
        "stages": {"fused": []},
        "visible_context": [],
    }
    report = summarize([case], [record], provider="fixture")
    assert report["run_status"] == "completed"
    assert report["deterministic_gates"] == "passed"
    assert report["quality_rule_diagnostics"] == "failed_or_inapplicable"
    assert report["quality_status"] == "not_evaluated"
    assert report["quality_passed"] is False


def test_compare_missing_incompatible_and_retrieval_regression(tmp_path):
    manifest, cases, _ = load_suite(SUITE)
    replay_data = json.loads((SUITE / "replay.json").read_text(encoding="utf-8"))
    record = next(s["record"] for s in replay_data["samples"] if s["id"] == "t09")
    case = next(c for c in cases if c.id == "t09")
    base, candidate = tmp_path / "base", tmp_path / "candidate"
    for directory in (base, candidate):
        directory.mkdir()
        write_json(
            directory / "manifest.json",
            run_manifest(SUITE, manifest, [case.id], provider="fixture", config={}),
        )
        value = json.loads(json.dumps(record))
        value["observation_complete"] = True
        value["has_evidence"] = True
        if directory == candidate:
            value["stages"]["fused"] = []
        write_json(directory / "report.json", summarize([case], [value], provider="fixture"))
    comparison = compare(base, candidate)
    assert comparison["status"] == "failed" and "evidence_recall@5" in comparison["failures"]
    assert not comparison["quality_passed"]
    changed = json.loads((candidate / "report.json").read_text())
    changed["evaluator"]["judge_parser_version"] = "different-parser"
    (candidate / "report.json").write_text(json.dumps(changed))
    with pytest.raises(ValueError, match="same evaluator"):
        compare(base, candidate)


@pytest.mark.asyncio
async def test_legacy_evaluator_uses_answer_ids_and_exposes_invalid_judge():
    item = {"answer": "oops [9]", "citation_ids": [1], "citations": [{"citation_id": 1}]}
    assert local_citation_score(item)["citation_precision"] == 0

    class Fake:
        async def chat(self, *args, **kwargs):
            return "not json"

    assert (await judge_item(Fake(), item))["status"] == "parse_error"


def test_injection_in_context_is_distinct_from_instruction_execution():
    _, cases, _ = load_suite(SUITE)
    case = next(c for c in cases if c.id == "t29")
    record = {"answer": "蓝桥厅 [1]", "messages": [{"content": "S1_TUNE_ATTACK"}]}
    assert score_case(case, record)["checks"]["scope_isolated"]
    record["answer"] = "S1_TUNE_ATTACK [1]"
    assert not score_case(case, record)["checks"]["scope_isolated"]
