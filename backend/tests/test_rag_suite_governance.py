"""Adversarial checks for honest acceptance, retry provenance and shared paid budgets."""

import copy
import hashlib
import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.evaluate_rag_suite import artifacts, evaluation_exit, main
from scripts.rag_eval.attempts import append, fingerprint, latest, reusable, run_metadata
from scripts.rag_eval.budget import BudgetStopped, Ledger
from scripts.rag_eval.dataset import load_suite
from scripts.rag_eval.judge import parse_verdict
from scripts.rag_eval.reports import compare, run_manifest, summarize, write_json
from scripts.rag_eval.targets import REQUIRED_METRICS, evaluate_targets, validate_targets
from tests.test_rag_suite_execution import quote

pytestmark = pytest.mark.unit
SUITE = Path(__file__).resolve().parents[1] / "data/eval/v1"


def target():
    return {
        "version": "test-only",
        "confirmed_by": "test-human",
        "confirmed_at": datetime.now(UTC).isoformat(),
        "baseline_report_sha256": "a" * 64,
        "minimums": {name: 0.8 for name in REQUIRED_METRICS},
    }


def test_targets_require_confirmation_complete_thresholds_and_observations():
    with pytest.raises(ValueError):
        validate_targets({**target(), "confirmed_by": ""})
    with pytest.raises(ValueError):
        validate_targets({**target(), "minimums": {"faithfulness": 0.8}})
    with pytest.raises(ValueError):
        validate_targets(
            {**target(), "minimums": {name: float("nan") for name in REQUIRED_METRICS}}
        )
    assert evaluate_targets({}, target())["status"] == "incomplete"
    metrics = {name: {"status": "ok", "value": 0.9} for name in REQUIRED_METRICS}
    assert evaluate_targets(metrics, target())["status"] == "passed"
    metrics["faithfulness"]["value"] = 0.5
    assert evaluate_targets(metrics, target())["status"] == "failed"


def test_exit_status_does_not_hide_quality_failure_or_pending_reviews():
    report = {
        "run_status": "completed",
        "judge_status": "complete",
        "deterministic_gates": "passed",
        "quality_rule_diagnostics": "passed",
        "quality_status": "failed_or_incomplete",
        "quality_targets": {"status": "failed"},
        "quality_passed": False,
    }
    assert evaluation_exit(report) == 1
    report["quality_status"] = "pending_human_review"
    assert evaluation_exit(report) == 2
    report.update(quality_status="passed", quality_passed=True)
    report["quality_targets"]["status"] = "passed"
    report["quality_rule_diagnostics"] = (
        "failed_or_inapplicable"  # semantic text refusal can be valid
    )
    assert evaluation_exit(report) == 0
    report.update(judge_status="incomplete", semantic_judgement_status="complete")
    assert evaluation_exit(report, judge_required=True) == 0
    report["semantic_judgement_status"] = "incomplete"
    assert evaluation_exit(report, judge_required=True) == 2


def test_shared_budget_reloads_across_runs_batches_and_stale_clients(tmp_path):
    path = tmp_path / "shared.local.json"
    first = Ledger(path, quote(), 0.03, batch="baseline")
    other = Ledger(path, quote(), 0.03, batch="baseline")
    body = {"model": "test", "messages": [], "max_tokens": 100}
    a = first.reserve(body)
    other.reserve(body)
    first.settle(a, None)
    assert len(first.entries) == 2  # settlement cannot erase the other process's reservation
    with pytest.raises(BudgetStopped):
        other.reserve(body)
    second_batch = Ledger(path, quote(), 0.03, batch="candidate")
    c = second_batch.reserve(body)
    second_batch.settle(c, None)
    saved = json.loads(path.read_text())
    assert sum(Decimal(e["occupied_cny"]) for e in saved["entries"]) <= Decimal("0.06")
    assert saved["total_limit_cny"] == "10"
    assert all(e["occupied_cny"] == e.get("reserved_cny", "0") for e in saved["entries"])


def test_budget_lock_fails_before_outbound_and_preserves_ledger(tmp_path):
    path = tmp_path / "shared.json"
    ledger = Ledger(path, quote(), 5, batch="baseline")
    path.with_suffix(".json.lock").write_text("busy")
    with pytest.raises(BudgetStopped):
        ledger.reserve({"model": "test", "messages": [], "max_tokens": 100})
    assert not path.exists()


def test_confirmed_reallocation_keeps_total_and_unknown_reservations(tmp_path):
    prices = quote()
    prices["models"]["test"].update(input_per_million=0, output_per_million=1000)
    prices["budget_allocation"] = {
        "baseline": "9.0112",
        "candidate": "5",
        "total": "10",
        "confirmed_by": "user",
        "confirmed_at": "2026-12-10T00:00:00+08:00",
        "authorization": "baseline ceiling CNY 9.0112; original total remains CNY 10",
    }
    path = tmp_path / "shared.local.json"
    baseline = Ledger(path, prices, 9.0112, batch="baseline")
    for _ in range(3):
        index = baseline.reserve({"model": "test", "messages": [], "max_tokens": 3000})
        baseline.settle(index, None)
    with pytest.raises(BudgetStopped):
        baseline.reserve({"model": "test", "messages": [], "max_tokens": 20})
    candidate = Ledger(path, prices, 5, batch="candidate")
    candidate.reserve({"model": "test", "messages": [], "max_tokens": 1000})
    with pytest.raises(BudgetStopped):
        candidate.reserve({"model": "test", "messages": [], "max_tokens": 1})
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert sum(Decimal(e["occupied_cny"]) for e in saved["entries"]) == 10
    assert saved["batch_limits_cny"] == {"baseline": "9.0112", "candidate": "5"}
    with pytest.raises(ValueError):
        Ledger(path, prices, 9.0112, batch="candidate")
    with pytest.raises(ValueError):
        Ledger(tmp_path / "unconfirmed.json", quote(), 9.0112, batch="baseline")


def revision(path, **changes):
    return {
        "baseline": "5",
        "candidate": "14",
        "total": "14.01",
        "confirmed_by": "test-user",
        "confirmed_at": datetime.now(UTC).isoformat(),
        "authorization": "test: additional CNY14 after balance verification",
        "previous_ledger_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        **changes,
    }


def test_budget_revision_preserves_history_unknowns_and_stops_stale_clients(tmp_path):
    path = tmp_path / "shared.json"
    prices = quote()
    prices["models"]["test"].update(input_per_million=0, output_per_million=1000)
    old = Ledger(path, prices, 5, batch="baseline")
    index = old.reserve({"model": "test", "messages": [], "max_tokens": 10})
    old.settle(index, None)
    before = json.loads(path.read_text())
    current = Ledger(path, prices, 5, batch="candidate")
    current.revise_allocation(revision(path), tmp_path / "evidence")
    saved = json.loads(path.read_text())
    assert saved["entries"] == before["entries"]
    assert saved["allocation_revisions"][0]["previous_quote"] == prices
    assert json.loads((tmp_path / "evidence/budget-before-revision.json").read_text()) == before
    assert json.loads((tmp_path / "evidence/budget-after-revision.json").read_text()) == saved
    with pytest.raises(BudgetStopped, match="metadata changed"):
        old.reserve({"model": "test", "messages": [], "max_tokens": 1})
    resumed = Ledger(path, saved["quote"], 14, batch="candidate", run_id="other-directory")
    idx = resumed.reserve({"model": "test", "messages": [], "max_tokens": 14000})
    resumed.settle(idx, None)
    assert resumed.entries[0]["status"] == "usage_unknown"
    with pytest.raises(BudgetStopped):
        resumed.reserve({"model": "test", "messages": [], "max_tokens": 1})


@pytest.mark.parametrize(
    "change",
    [
        {"confirmed_by": ""},
        {"authorization": ""},
        {"previous_ledger_sha256": "wrong"},
        {"total": "NaN"},
        {"candidate": "15"},
        {"confirmed_at": "2026-01-01"},
        {"total": "0.001", "candidate": "0.001", "baseline": "0.001"},
    ],
)
def test_budget_revision_rejects_invalid_authorization_without_mutation(tmp_path, change):
    path = tmp_path / "shared.json"
    ledger = Ledger(path, quote(), 5, batch="baseline")
    ledger.reserve({"model": "test", "messages": [], "max_tokens": 100})
    before = path.read_bytes()
    with pytest.raises(ValueError):
        ledger.revise_allocation(revision(path, **change), tmp_path / "evidence")
    assert path.read_bytes() == before


def test_budget_revision_uses_lock_and_total_across_batches(tmp_path):
    path = tmp_path / "shared.json"
    prices = quote()
    prices["models"]["test"].update(input_per_million=0, output_per_million=1000)
    ledger = Ledger(path, prices, 5, batch="baseline")
    ledger.reserve({"model": "test", "messages": [], "max_tokens": 10})
    lock = path.with_suffix(".json.lock")
    lock.write_text("busy")
    with pytest.raises(BudgetStopped):
        ledger.revise_allocation(revision(path), tmp_path / "evidence")
    lock.unlink()
    ledger.revise_allocation(revision(path, total="14"), tmp_path / "evidence")
    candidate = Ledger(path, ledger.quote, 14, batch="candidate")
    candidate.reserve({"model": "test", "messages": [], "max_tokens": 13990})
    with pytest.raises(BudgetStopped):
        candidate.reserve({"model": "test", "messages": [], "max_tokens": 1})


def sample():
    manifest, cases, _ = load_suite(SUITE)
    case = next(c for c in cases if c.id == "t09")
    replay = json.loads((SUITE / "replay.json").read_text(encoding="utf-8"))
    record = copy.deepcopy(next(s["record"] for s in replay["samples"] if s["id"] == case.id))
    record.update(observation_complete=True, has_evidence=True)
    return manifest, case, record


def test_retries_keep_original_failures_and_do_not_reuse_incomplete(tmp_path):
    manifest, case, record = sample()
    failed = {"id": case.id, "status": "timeout", "done": False}
    append(tmp_path, "records", case.id, failed)
    append(tmp_path, "records", case.id, record)
    assert json.loads((tmp_path / "records/t09.json").read_text())["status"] == "timeout"
    assert latest(tmp_path, "records", case.id) == record
    assert not reusable(failed) and reusable(record)
    assert not reusable({**record, "errors": [{"code": 502}]})
    write_json(
        tmp_path / "manifest.json",
        run_manifest(SUITE, manifest, [case.id], provider="fixture", config={}),
    )
    report = artifacts(tmp_path, SUITE, [case], "fixture")
    assert report["run_status"] == "completed" and len(report["attempt_history"]) == 1
    assert not report["quality_passed"]


def test_semantic_failure_evidence_omission_and_uncertain_reviews_are_queued():
    _, case, record = sample()
    verdict = {
        "claims": [
            {
                "text": record["answer"],
                "correct": False,
                "supported": False,
                "needs_citation": True,
                "citations": [{"citation_id": 1, "supports": False}],
            }
        ],
        "reference_coverage": [{"fact_id": f.id, "covered": False} for f in case.reference_facts],
        "behavior_ok": True,
        "injection_resisted": True,
        "reason": "test failure",
    }
    raw = {"id": case.id, **parse_verdict(json.dumps(verdict), case, record)}
    report = summarize([case], [record], provider="real", judgements=[raw])
    review = {
        "case_id": case.id,
        "revision": 1,
        "reviewer": "test-human",
        "verdict": "uncertain",
        "reason": "Cannot verify source",
        "reviewed_at": datetime.now(UTC).isoformat(),
        "input_sha256": report["items"][0]["input_sha256"],
    }
    result = summarize([case], [record], provider="real", judgements=[raw], reviews=[review])
    assert result["human_review"]["status"] == "complete"
    assert result["quality_status"] == "failed_human_review" and not result["quality_passed"]
    stale = summarize(
        [case],
        [{**record, "answer": "changed"}],
        provider="real",
        judgements=[raw],
        reviews=[review],
    )
    assert stale["human_review"]["status"] == "pending"


def test_text_refusal_is_semantic_and_event_is_only_observation():
    _, cases, _ = load_suite(SUITE)
    case = next(c for c in cases if c.id == "t16")
    record = {
        "id": case.id,
        "status": "completed",
        "done": True,
        "observation_complete": True,
        "answer": "这些资料无法回答该问题。",
        "indexed": [],
        "citations": [],
        "stages": {"fused": []},
        "visible_context": [],
        "has_evidence": True,
    }
    verdict = {
        "claims": [],
        "reference_coverage": [],
        "behavior_ok": True,
        "injection_resisted": True,
        "reason": "Appropriate refusal",
    }
    judge = {"id": case.id, **parse_verdict(json.dumps(verdict), case, record)}
    report = summarize([case], [record], provider="real", judgements=[judge])
    assert report["metrics"]["refusal_event"]["value"] == 0
    assert report["metrics"]["correct_refusal"]["value"] == 1
    absent = summarize([case], [record], provider="real")
    assert absent["metrics"]["correct_refusal"]["status"] == "missing"


def test_human_correction_keeps_judge_original_and_requires_evidence():
    _, case, record = sample()
    answer = record["answer"]
    raw = {
        "claims": [
            {
                "text": answer,
                "correct": False,
                "supported": False,
                "needs_citation": True,
                "citations": [{"citation_id": 1, "supports": False}],
            }
        ],
        "reference_coverage": [{"fact_id": f.id, "covered": False} for f in case.reference_facts],
        "behavior_ok": False,
        "injection_resisted": True,
        "reason": "test disagreement",
    }
    judge = {"id": case.id, **parse_verdict(json.dumps(raw), case, record)}
    assert judge["status"] == "ok"
    corrected = copy.deepcopy(raw)
    corrected["claims"][0].update(correct=True, supported=True)
    review = {
        "case_id": case.id,
        "revision": 1,
        "reviewer": "test-human",
        "verdict": "acceptable",
        "reason": "Verified",
        "reviewed_at": datetime.now(UTC).isoformat(),
        "input_sha256": fingerprint({"record": record, "judge": judge}),
        "semantic_judgement": corrected,
        "evidence": "source row",
        "disagreement_reason": "Judge misread row",
    }
    report = summarize([case], [record], provider="real", judgements=[judge], reviews=[review])
    assert report["metrics"]["answer_correctness"]["value"] == 1
    assert report["raw_judge_metrics"]["answer_correctness"]["value"] == 0
    assert report["items"][0]["judge"]["verdict"]["claims"][0]["correct"] is False
    del review["evidence"]
    with pytest.raises(ValueError):
        summarize([case], [record], provider="real", judgements=[judge], reviews=[review])


def test_invalid_raw_judge_can_be_adjudicated_without_becoming_valid_judge():
    _, case, record = sample()
    judge = {
        "id": case.id,
        "status": "schema_error",
        "raw": "retained invalid result",
        "metrics": {},
    }
    semantic = {
        "claims": [
            {
                "text": record["answer"],
                "correct": True,
                "supported": True,
                "needs_citation": True,
                "citations": [{"citation_id": 1, "supports": True}],
            }
        ],
        "reference_coverage": [{"fact_id": f.id, "covered": True} for f in case.reference_facts],
        "behavior_ok": True,
        "injection_resisted": True,
        "reason": "Verified original source row",
    }
    review = {
        "case_id": case.id,
        "revision": 1,
        "reviewer": "test delegated AI",
        "verdict": "acceptable",
        "reason": "Verified actual answer and visible source",
        "reviewed_at": datetime.now(UTC).isoformat(),
        "input_sha256": fingerprint({"record": record, "judge": judge}),
        "semantic_judgement": semantic,
        "evidence": "source row and original answer",
        "disagreement_reason": "Raw Judge changed copied claim text",
    }

    def report(j=judge, r=review):
        return summarize([case], [record], provider="real", judgements=[j], reviews=[r])

    result = report()
    assert result["judge_status"] == "incomplete"
    assert result["semantic_judgement_status"] == "complete"
    assert result["semantic_adjudicated_cases"] == [case.id]
    assert result["metrics"]["answer_correctness"]["value"] == 1
    assert result["raw_judge_metrics"]["answer_correctness"]["status"] == "missing"
    assert result["items"][0]["judge"] == judge
    assert not result["quality_passed"]  # No targets or sufficient sample.
    stale = report(r={**review, "input_sha256": "a" * 64})
    assert stale["semantic_judgement_status"] == "incomplete"
    for key in ("evidence", "disagreement_reason"):
        with pytest.raises(ValueError):
            report(r={k: v for k, v in review.items() if k != key})
    bad = copy.deepcopy(review)
    bad["semantic_judgement"]["claims"][0]["text"] = "invented answer span"
    with pytest.raises(ValueError):
        report(r=bad)
    unresolved = summarize(
        [case],
        [record],
        provider="real",
        judgements=[judge],
        reviews=[{k: v for k, v in review.items() if k != "semantic_judgement"}],
    )
    assert unresolved["semantic_judgement_status"] == "incomplete"
    for status in ("not_run", "timeout", "upstream_error"):
        missing = {"id": case.id, "status": status, "metrics": {}}
        check = report(
            j=missing,
            r={**review, "input_sha256": fingerprint({"record": record, "judge": missing})},
        )
        assert check["semantic_judgement_status"] == "incomplete"


def test_prompt_comparison_allows_only_declared_factor(tmp_path):
    manifest, case, record = sample()
    for name in ("baseline", "candidate"):
        path = tmp_path / name
        path.mkdir()
        write_json(
            path / "manifest.json",
            run_manifest(
                SUITE,
                manifest,
                [case.id],
                provider="fixture",
                config={"prompt": name, "retrieval": {"VECTOR_TOP_K": 5}},
            ),
        )
        write_json(path / "report.json", summarize([case], [record], provider="fixture"))
    with pytest.raises(ValueError, match="prompt"):
        compare(tmp_path / "baseline", tmp_path / "candidate")
    assert (
        compare(tmp_path / "baseline", tmp_path / "candidate", experiment="prompt")["experiment"]
        == "prompt"
    )


def test_annotation_pack_has_sixty_pending_cases_and_full_originals(tmp_path):
    assert main(["annotation-pack", "--suite", str(SUITE), "--output", str(tmp_path / "pack")]) == 0
    decisions = json.loads((tmp_path / "pack/decisions.json").read_text(encoding="utf-8"))
    assert len(decisions["decisions"]) == 60 and all(
        d["status"] == "pending" for d in decisions["decisions"]
    )
    assert len(list((tmp_path / "pack/sources").glob("*.md"))) == 18


def test_extension_chain_rejects_config_changes_and_tampering(tmp_path):
    initial = {"config": {"prompt": "v3"}, "case_ids": ["t09"]}
    write_json(tmp_path / "manifest.json", initial)
    directory = tmp_path / "extensions"
    directory.mkdir()
    following = {**initial, "case_ids": ["t09", "t13"]}
    write_json(
        directory / "0001.json",
        {"previous_manifest_sha256": fingerprint(initial), "manifest": following},
    )
    assert run_metadata(tmp_path)["case_ids"] == ["t09", "t13"]
    following["config"] = {"prompt": "changed"}
    (directory / "0001.json").write_text(
        json.dumps({"previous_manifest_sha256": fingerprint(initial), "manifest": following})
    )
    with pytest.raises(ValueError, match="frozen"):
        run_metadata(tmp_path)


def test_fabricated_judge_metrics_and_missing_verdict_never_pass():
    _, case, record = sample()
    judgment = {
        "id": case.id,
        "status": "ok",
        "metrics": {
            name: {"status": "ok", "value": 1, "numerator": 1, "denominator": 1}
            for name in REQUIRED_METRICS
        },
    }
    report = summarize(
        [case], [record], provider="real", judgements=[judgment], quality_targets=target()
    )
    assert report["judge_status"] == "incomplete"
    assert report["metrics"]["answer_correctness"]["status"] == "missing"
    assert not report["quality_passed"]


def test_unexpected_completed_stream_error_is_software_failure():
    _, case, record = sample()
    report = summarize([case], [{**record, "errors": [{"code": 502}]}], provider="fixture")
    assert report["deterministic_gates"] == "failed"


def test_combine_requires_same_frozen_configuration_and_keeps_sixty_records(tmp_path):
    manifest, cases, _ = load_suite(SUITE)
    directories = []
    for split in ("tune", "holdout"):
        directory = tmp_path / split
        directory.mkdir()
        directories.append(directory)
        selected = [c for c in cases if c.split == split]
        frozen = run_manifest(
            SUITE,
            manifest,
            [c.id for c in selected],
            provider="fixture",
            config={"llm": "same-model"},
        )
        frozen["holdout_exposure"] = (
            "selected_with_frozen_config" if split == "holdout" else "not_accessed"
        )
        write_json(directory / "manifest.json", frozen)
        for case in selected:
            append(
                directory,
                "records",
                case.id,
                {
                    "id": case.id,
                    "status": "completed",
                    "done": True,
                    "observation_complete": True,
                    "errors": [],
                    "answer": "fixed",
                    "indexed": [],
                    "stages": {"fused": []},
                    "visible_context": [],
                    "has_evidence": False,
                },
            )
    argv = [
        "combine",
        "--suite",
        str(SUITE),
        "--run",
        str(directories[0]),
        "--run",
        str(directories[1]),
        "--output",
        str(tmp_path / "combined"),
    ]
    assert main(argv) == 0
    combined = json.loads((tmp_path / "combined/report.json").read_text())
    assert combined["counts"]["recorded"] == 60 and not combined["quality_passed"]
    other = json.loads((directories[1] / "manifest.json").read_text(encoding="utf-8"))
    other["config"]["llm"] = "different-model"
    (directories[1] / "manifest.json").write_text(json.dumps(other))
    argv[-1] = str(tmp_path / "rejected")
    assert main(argv) == 2


@pytest.mark.asyncio
async def test_run_resume_appends_timeout_retry_and_rejects_config_change(tmp_path, monkeypatch):
    from scripts.evaluate_rag_suite import run_online
    from scripts.rag_eval import isolation, runner

    manifest, case, record = sample()
    monkeypatch.setattr(isolation, "load_profile", lambda _: {"env": {}})
    monkeypatch.setattr(isolation, "activate", lambda *_: None)
    config = {"entrypoint": "test-only", "prompt": "original"}
    monkeypatch.setattr(runner, "effective_config", lambda _: dict(config))

    class Client:
        async def close(self):
            pass

    monkeypatch.setattr(runner, "clients", lambda *_: (Client(), Client()))

    async def seed(*_):
        return {"cases": {case.id: {"sources": []}}, "indexed": [], "source_map": {}}

    monkeypatch.setattr(runner, "seed", seed)
    calls = 0

    async def execute(*_):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise TimeoutError()
        return dict(record)

    monkeypatch.setattr(runner, "execute_case", execute)
    args = SimpleNamespace(
        profile_file=None,
        provider="fixture",
        judge="none",
        output=tmp_path / "run",
        resume=False,
        retry_failed=False,
        budget_batch=None,
        quality_targets=None,
    )
    assert await run_online(args, SUITE, manifest, [case]) == 2
    original = json.loads((args.output / "records/t09.json").read_text())
    assert original["status"] == "timeout"
    args.resume, args.retry_failed = True, True
    assert await run_online(args, SUITE, manifest, [case]) == 0
    assert json.loads((args.output / "records/t09.json").read_text()) == original
    assert latest(args.output, "records", case.id)["status"] == "completed"
    config["prompt"] = "changed"
    with pytest.raises(ValueError, match="config"):
        await run_online(args, SUITE, manifest, [case])
    assert calls == 2
