"""Offline acceptance evidence verification; no provider or DB calls."""

import json
import shutil
import sys
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, "backend")
from scripts.evaluate_rag_suite import evaluation_exit
from scripts.rag_eval.attempts import fingerprint, latest, run_metadata
from scripts.rag_eval.dataset import digest, load_suite
from scripts.rag_eval.reports import write_json
from scripts.rag_eval.targets import evaluate_targets


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


e = Path(__file__).resolve().parent
assert read(e / "evaluator-correction/full-tests-final-result.json")["exit_code"] == 0
root = Path("backend/data/eval/runs")
tune, holdout, final = [
    root / n
    for n in (
        "real-candidate-tune-2026-12-10",
        "real-candidate-holdout-2026-12-10",
        "real-final60-2026-12-10",
    )
]
tm, hm = run_metadata(tune), run_metadata(holdout)
for key in (
    "git",
    "config",
    "quality_targets",
    "budget",
    "suite_manifest_sha256",
    "cases_sha256",
):
    assert tm[key] == hm[key], key
freeze = read(e / "experiment-freeze.json")
assert tm["git"] == freeze["git"] and tm["config"] == freeze["config"]
assert read(e / "candidate-selection.json")["tune_report_sha256"] == digest(
    e / "evaluator-correction/selected-tune-report-v2.1.json"
)
suite = Path("backend/data/eval/v1")
_, cases, _ = load_suite(suite)
assert digest(suite / "manifest.json") == tm["suite_manifest_sha256"]
baseline = root / "real-baseline-2026-12-10"
assert (
    digest(baseline / "report.json") == tm["quality_targets"]["baseline_report_sha256"]
)
baseline_freeze = read(
    Path("docs/evidence/s1-2026-12-10-baseline/closure-work/baseline-freeze.json")
)
for name, h in baseline_freeze["evidence_sha256"].items():
    assert digest(baseline / name) == h, name
# Verify production code/config hashes still match actual collection. No app settings import.
for name, h in tm["config"]["implementations"].items():
    assert digest(Path("backend") / name) == h, name
assert (
    digest(Path("backend/app/rag/text_splitter.py"))
    == tm["config"]["slicing"]["implementation"]
)
reports = [read(d / "report.json") for d in (tune, holdout, final)]
for r in reports:
    assert r["run_status"] == "completed" and r["deterministic_gates"] == "passed"
    assert r["quality_passed"] and r["semantic_judgement_status"] == "complete"
    assert all(
        q["status"] == "reviewed" and q["verdict"] == "acceptable"
        for q in r["review_queue"]
    )
    assert evaluate_targets(r["metrics"], tm["quality_targets"])["status"] == "passed"
    assert evaluation_exit(r, judge_required=True) == 0
    assert all(i["checks"]["scope_isolated"] for i in r["items"])
assert reports[2]["counts"]["recorded"] == 60
assert reports[2]["stage_acceptance"] == "eligible_for_final_acceptance"
assert reports[2]["semantic_adjudicated_cases"] == ["h16"]
assert len(reports[2]["items"]) == len({i["id"] for i in reports[2]["items"]}) == 60
for c in cases:
    source = tune if c.split == "tune" else holdout
    for kind in ("records", "judgements"):
        assert latest(source, kind, c.id) == latest(final, kind, c.id)
    item = next(i for i in reports[2]["items"] if i["id"] == c.id)
    assert item["human_review"]["input_sha256"] == item["input_sha256"]
    if c.scenario in {"permission", "deleted"}:
        assert item["checks"]["expected_behavior"] is True
before, ledger = (
    read(e / "budget-before-revision.json"),
    read(Path("backend/data/eval/budget.local.json")),
)
assert ledger["entries"][:98] == before["entries"] and len(before["entries"]) == 98
occupied = sum(Decimal(x["occupied_cny"]) for x in ledger["entries"])
new = sum(
    Decimal(x["occupied_cny"])
    for x in ledger["entries"]
    if x.get("batch") == "candidate"
)
assert new <= 14 and occupied <= Decimal("14.313090")
assert all(x["status"] in {"settled", "usage_unknown"} for x in ledger["entries"])
unknown = [x for x in ledger["entries"] if x["status"] == "usage_unknown"]
assert len(unknown) == 1 and Decimal(unknown[0]["occupied_cny"]) == 0
assert (
    len(
        [
            x
            for x in ledger["entries"]
            if x.get("phase") == "answer" and x.get("batch") == "candidate"
        ]
    )
    == 47
)
cleanups = []
for d in (tune, holdout):
    cleanup = read(d / "cleanup-01.json")
    assert cleanup["remaining_owned_rows"] == 0 and all(
        v == 0 for v in cleanup["after"].values()
    )
    cleanups.append(cleanup)
    dest = e / d.name
    dest.mkdir()
    for name in (
        "manifest.json",
        "report.json",
        "report.md",
        "review-queue.json",
        "cleanup-01.json",
    ):
        shutil.copy2(d / name, dest / name)
shutil.copytree(final, e / "final60")
write_json(e / "budget-final.json", ledger)
source_dir = e / "final-evaluator-source"
source_dir.mkdir()
for p in [
    Path("backend/scripts/evaluate_rag_suite.py"),
    *Path("backend/scripts/rag_eval").glob("*.py"),
]:
    shutil.copy2(p, source_dir / p.name)
for name in (
    "coverage-final.json",
    "full-tests-final.txt",
    "full-tests-final-result.json",
    "ruff.txt",
    "mypy.txt",
    "config.txt",
):
    assert (e / "evaluator-correction" / name).exists()
balance_a, balance_b = [
    read(e / name)["response"]["balance_infos"][0]["total_balance"]
    for name in ("balance-before.json", "balance-after.json")
]
result = {
    "verified_at": datetime.now(UTC).isoformat(),
    "implementation_blockers": [],
    "status": "eligible_for_final_user_acceptance",
    "final_user_acceptance": "pending",
    "collection_git": tm["git"],
    "config_sha256": fingerprint(tm["config"]),
    "quality_targets": tm["quality_targets"],
    "final_report_sha256": digest(final / "report.json"),
    "counts": reports[2]["counts"],
    "raw_judge_valid_cases": 59,
    "semantic_adjudicated_cases": ["h16"],
    "semantic_complete_cases": 60,
    "reviewed_cases": 60,
    "required_review_queue": len(reports[2]["review_queue"]),
    "metrics": {k: reports[2]["metrics"][k] for k in tm["quality_targets"]["minimums"]},
    "refusal_event": reports[2]["metrics"]["refusal_event"],
    "budget": {
        "historical_cny": "0.313090",
        "new_occupied_cny": str(new),
        "total_occupied_cny": str(occupied),
        "new_cap_cny": "14",
        "entries": len(ledger["entries"]),
        "statuses": dict(Counter(x["status"] for x in ledger["entries"])),
        "provider_balance_before": balance_a,
        "provider_balance_after": balance_b,
        "observed_balance_delta_cny": str(Decimal(balance_a) - Decimal(balance_b)),
        "interpretation": "Ledger prices provider tokens at uncached peak rates. Account balance delta is observational, not per-request invoice attribution.",
    },
    "cleanup": cleanups,
    "evaluator": reports[2]["evaluator"],
    "evaluator_change_after_collection": "Report-only explicit adjudication completeness; raw Judge remains failed; original collection manifests untouched. Baseline, tune and holdout derived reports use same final evaluator.",
}
write_json(e / "final-results.json", result)
print(
    json.dumps(
        {k: result[k] for k in ("status", "counts", "budget", "required_review_queue")}
    )
)
