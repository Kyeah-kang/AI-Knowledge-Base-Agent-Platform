"""Read-only S1 delivery check. No provider calls, DB imports or artifact writes."""

import json
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from scripts.evaluate_rag_suite import evaluation_exit
from scripts.rag_eval.attempts import fingerprint, latest, run_metadata
from scripts.rag_eval.dataset import digest, load_suite, suite_manifest_path
from scripts.rag_eval.reports import compare, summarize
from scripts.rag_eval.targets import evaluate_targets


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def read_line(line):
    return json.loads(line)


def contains_private_evidence_key(value):
    private_keys = {
        "authorization_quote",
        "provider_balance_before",
        "provider_balance_after",
        "observed_balance_delta_cny",
    }
    if isinstance(value, dict):
        return any(
            key in private_keys or contains_private_evidence_key(item)
            for key, item in value.items()
        )
    if isinstance(value, list):
        return any(contains_private_evidence_key(item) for item in value)
    return False


def main():
    evidence = Path(__file__).resolve().parent
    delivery = read(evidence / "delivery-manifest.json")
    for name, expected in delivery["files_sha256"].items():
        path = (ROOT / name).resolve()
        assert path.is_relative_to(ROOT) and path.is_file(), (
            f"Missing or unsafe path: {name}"
        )
        assert digest(path) == expected, f"Hash changed: {name}"

    suite = ROOT / "backend/data/eval/v1"
    _, cases, _ = load_suite(suite)
    final = evidence / "final60"
    frozen = run_metadata(final)
    assert set(frozen["case_ids"]) == {c.id for c in cases}
    tune = run_metadata(evidence / "real-candidate-tune-2026-12-10")
    holdout = run_metadata(evidence / "real-candidate-holdout-2026-12-10")
    for key in (
        "git",
        "config",
        "quality_targets",
        "budget",
        "suite_manifest_sha256",
        "cases_sha256",
    ):
        assert tune[key] == holdout[key] == frozen[key], f"Mixed split metadata: {key}"
    freeze = read(evidence / "experiment-freeze.json")
    assert frozen["git"] == freeze["git"] and frozen["config"] == freeze["config"]
    public_suite_manifest = suite_manifest_path(suite)
    assert public_suite_manifest.name == "manifest.public.json"
    assert (
        read(public_suite_manifest)["source_manifest_sha256"]
        == frozen["suite_manifest_sha256"]
    )
    post_archive = read(evidence / "post-archive-changes.json")
    assert post_archive["schema_version"] == 1
    declared = {item["implementation"]: item for item in post_archive["changes"]}
    assert len(declared) == len(post_archive["changes"])
    actual_differences = {}
    for name, expected in frozen["config"]["implementations"].items():
        actual = digest(ROOT / "backend" / name)
        if actual != expected:
            actual_differences[name] = actual
    assert set(actual_differences) == set(declared), (
        "Implementation differences do not match post-archive record"
    )
    for name, actual in actual_differences.items():
        change = declared[name]
        assert change["frozen_sha256"] == frozen["config"]["implementations"][name]
        assert change["current_sha256"] == actual
        assert change["reason"].strip()

    public_artifacts = [
        ROOT / "docs/reviews/s1-rag-v1-2026-12-09/decisions.public.json",
        ROOT / "backend/data/eval/v1/manifest.public.json",
        ROOT / "docs/evidence/s1-2026-12-10-final/budget-after-revision.public.json",
        ROOT / "docs/evidence/s1-2026-12-10-final/budget-final.public.json",
        ROOT / "docs/evidence/s1-2026-12-10-final/tune-usage/budget-before-reconciliation.public.json",
        ROOT / "docs/evidence/s1-2026-12-10-final/tune-usage/budget-after-reconciliation.public.json",
        ROOT / "docs/evidence/s1-2026-12-10-final/holdout-usage/budget-before-reconciliation.public.json",
        ROOT / "docs/evidence/s1-2026-12-10-final/holdout-usage/budget-after-reconciliation.public.json",
        ROOT / "docs/evidence/s1-2026-12-10-final/final60/manifest.public.json",
        ROOT / "docs/evidence/s1-2026-12-10-final/baseline-with-final-evaluator/manifest.public.json",
        ROOT / "docs/evidence/s1-2026-12-10-final/real-candidate-tune-2026-12-10/manifest.public.json",
        ROOT / "docs/evidence/s1-2026-12-10-final/real-candidate-holdout-2026-12-10/manifest.public.json",
        ROOT / "docs/evidence/s1-2026-12-10-final/evaluator-correction/before.public.json",
    ]
    public_artifacts.extend(
        sorted(
            (ROOT / "docs/evidence/s1-2026-12-10-final/baseline-with-final-evaluator/extensions").glob(
                "*.public.json"
            )
        )
    )
    public_artifacts.extend(
        [ROOT / "docs/reviews/s1-rag-v1-2026-12-09/review-log.public.jsonl"]
    )
    for artifact in public_artifacts:
        if artifact.suffix == ".jsonl":
            values = [read_line(line) for line in artifact.read_text(encoding="utf-8").splitlines() if line]
            assert not any(contains_private_evidence_key(value) for value in values)
        else:
            assert not contains_private_evidence_key(read(artifact)), (
                f"Private authorization or account field in public artifact: {artifact}"
            )
    for name in delivery["files_sha256"]:
        artifact = ROOT / name
        if artifact.suffix.lower() not in {".json", ".jsonl"}:
            continue
        if artifact.suffix.lower() == ".jsonl":
            values = [read_line(line) for line in artifact.read_text(encoding="utf-8").splitlines() if line]
        else:
            values = [read(artifact)]
        assert not any(contains_private_evidence_key(value) for value in values), (
            f"Private field in delivery artifact: {name}"
        )

    records = [latest(final, "records", c.id) for c in cases]
    judges = [latest(final, "judgements", c.id) for c in cases]
    reviews = [read(path) for path in sorted((final / "reviews").glob("*.json"))]
    assert all(records) and all(judges)
    for record, judge in zip(records, judges, strict=True):
        assert judge["record_sha256"] == fingerprint(record), (
            f"Stale Judge: {record['id']}"
        )
    computed = summarize(
        cases,
        records,
        provider="real",
        judgements=judges,
        reviews=reviews,
        quality_targets=frozen["quality_targets"],
        annotation_review=frozen["annotation_review"],
    )
    stored = read(final / "report.json")
    for key, value in computed.items():
        if key != "evaluator":
            assert stored[key] == value, f"Derived report does not reproduce: {key}"
    assert stored["evaluator"]["report_version"] == computed["evaluator"]["report_version"]
    assert stored["evaluator"]["judge_parser_version"] == computed["evaluator"]["judge_parser_version"]
    frozen_evaluator_hashes = stored["evaluator"]["source_sha256"]
    current_evaluator_hashes = computed["evaluator"]["source_sha256"]
    derived_sources = {
        Path(item["source"]).name: item
        for item in post_archive.get("derived_artifact_sources", [])
    }
    assert set(frozen_evaluator_hashes) == set(current_evaluator_hashes)
    for name, actual in current_evaluator_hashes.items():
        if frozen_evaluator_hashes[name] == actual:
            assert name not in derived_sources
            continue
        change = derived_sources[name]
        assert change["frozen_sha256"] == frozen_evaluator_hashes[name]
        assert change["current_sha256"] == actual
        assert change["reason"].strip()
    assert {
        name for name in derived_sources if frozen_evaluator_hashes[name] != current_evaluator_hashes[name]
    } == {
        name for name in frozen_evaluator_hashes if frozen_evaluator_hashes[name] != current_evaluator_hashes[name]
    }
    assert computed["stage_acceptance"] == "eligible_for_final_acceptance"
    assert (
        computed["judge_status"] == "incomplete"
    )  # h16 raw Judge never became a success.
    assert computed["semantic_judgement_status"] == "complete"
    assert computed["semantic_adjudicated_cases"] == ["h16"]
    assert (
        computed["counts"]["recorded"]
        == computed["counts"]["software_contracts_passed"]
        == 60
    )
    assert evaluation_exit(computed, judge_required=True) == 0
    assert computed["human_review"]["reviewed_cases"] == 60
    assert all(row["status"] == "reviewed" for row in computed["review_queue"])
    for metrics in (computed["metrics"], *computed["by_split"].values()):
        assert (
            evaluate_targets(metrics, frozen["quality_targets"])["status"] == "passed"
        )
    for case, item in zip(cases, computed["items"], strict=True):
        assert item["id"] == case.id and item["checks"]["scope_isolated"]
        assert item["human_review"]["input_sha256"] == item["input_sha256"]
        if case.scenario in {"permission", "deleted"}:
            assert item["checks"]["expected_behavior"] is True

    paired = compare(
        evidence / "baseline-with-final-evaluator",
        evidence / "real-candidate-tune-2026-12-10",
    )
    assert paired == read(evidence / "baseline-candidate-final-evaluator-compare.json")
    assert paired["status"] == "passed" and not paired["semantic_declines"]
    assert (
        digest(evidence / "evaluator-correction/selected-tune-report-v2.1.json")
        == read(evidence / "candidate-selection.json")["tune_report_sha256"]
    )
    before, ledger = (
        read(evidence / "budget-before-revision.json"),
        read(evidence / "budget-final.json"),
    )
    assert ledger["entries"][:98] == before["entries"] and len(ledger["entries"]) == 275
    occupied = sum(Decimal(row["occupied_cny"]) for row in ledger["entries"])
    additional = sum(
        Decimal(row["occupied_cny"])
        for row in ledger["entries"]
        if row.get("batch") == "candidate"
    )
    assert occupied == Decimal("0.716510") and additional == Decimal("0.403420") <= 14
    assert occupied <= Decimal(ledger["total_limit_cny"])
    unknown = [row for row in ledger["entries"] if row["status"] == "usage_unknown"]
    assert len(unknown) == 1 and Decimal(unknown[0]["occupied_cny"]) == 0
    assert all(
        row["status"] in {"settled", "usage_unknown"} for row in ledger["entries"]
    )
    for directory in (
        "real-candidate-tune-2026-12-10",
        "real-candidate-holdout-2026-12-10",
    ):
        cleanup = read(evidence / directory / "cleanup-01.json")
        assert cleanup["remaining_owned_rows"] == 0 and all(
            v == 0 for v in cleanup["after"].values()
        )
    test = read(evidence / "evaluator-correction/full-tests-final-result.json")
    coverage = read(evidence / "evaluator-correction/coverage-final.json")
    assert test["exit_code"] == 0 and coverage["totals"]["percent_covered"] >= 65
    assert "523 passed, 1 skipped" in (
        evidence / "evaluator-correction/full-tests-final.txt"
    ).read_text(encoding="utf-8")
    print(
        json.dumps(
            {
                "status": "passed",
                "hashed_files": len(delivery["files_sha256"]),
                "cases": 60,
                "required_review_queue": len(computed["review_queue"]),
                "raw_judge_valid": 59,
                "semantic_complete": 60,
                "additional_cost_cny": str(additional),
                "final_user_acceptance": "pending",
                "provider_calls": 0,
                "database_access": False,
                "post_archive_changes": len(post_archive["changes"]) + len(post_archive.get("derived_artifact_sources", [])),
                "public_artifacts_checked": len(public_artifacts),
            }
        )
    )


if __name__ == "__main__":
    main()
