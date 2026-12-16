"""One-time authorized freeze, after offline checks. Run from repository root."""

import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, "backend")
from scripts.rag_eval.attempts import fingerprint
from scripts.rag_eval.budget import Ledger
from scripts.rag_eval.dataset import digest, load_suite
from scripts.rag_eval.reports import git_state, write_json
from scripts.rag_eval.targets import validate_targets


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


evidence = Path(__file__).resolve().parent
for name in ("ruff", "mypy", "config", "full-tests"):
    assert read(evidence / (name + "-result.json"))["exit_code"] == 0
assert git_state()["branch"] == "future"
manifest, cases, _ = load_suite(Path("backend/data/eval/v1"))
assert len(cases) == 60 and manifest["review"]["status"] == "approved"
now = datetime.now(timezone(timedelta(hours=8))).isoformat()
balance = read(evidence / "balance-before.json")
assert balance["status_code"] == 200 and balance["response"]["is_available"]
infos = [i for i in balance["response"]["balance_infos"] if i["currency"] == "CNY"]
assert len(infos) == 1
additional = min(Decimal(14), Decimal(infos[0]["total_balance"]))
assert additional > 0
ledger_path = Path("backend/data/eval/budget.local.json")
before = read(ledger_path)
occupied = sum(Decimal(e["occupied_cny"]) for e in before["entries"])
assert len(before["entries"]) == 98 and occupied == Decimal("0.313090")
assert not any(e.get("batch") == "candidate" for e in before["entries"])
authorization = {
    "confirmed_by": "user",
    "confirmed_at": now,
    "authorization": "User approved the S1 evaluation and budget plan; original authorization wording is retained only in local private evidence.",
    "additional_limit_cny": str(additional),
    "historical_occupied_cny": str(occupied),
    "balance_evidence_sha256": digest(evidence / "balance-before.json"),
    "pricing_page_sha256": digest(evidence / "pricing-page.html"),
    "price_check": "Official page still lists uncached peak input CNY2/million and output CNY8/million; existing verified quote remains within seven days.",
}
write_json(evidence / "authorization.json", authorization)
allocation = {
    "baseline": before["batch_limits_cny"]["baseline"],
    "candidate": str(additional),
    "total": str(occupied + additional),
    "confirmed_by": "user",
    "confirmed_at": now,
    "authorization": authorization["authorization"],
    "previous_ledger_sha256": hashlib.sha256(ledger_path.read_bytes()).hexdigest(),
}
ledger = Ledger(ledger_path, before["quote"], 5, batch="candidate")
ledger.revise_allocation(allocation, evidence)
assert ledger.entries == before["entries"]
write_json(Path("backend/data/eval/pricing.final.local.json"), ledger.quote)
proposal = read(
    Path(
        "docs/evidence/s1-2026-12-10-baseline/closure-work/quality-targets-proposal.json"
    )
)
baseline = Path("backend/data/eval/runs/real-baseline-2026-12-10/report.json")
assert digest(baseline) == proposal["baseline_report_sha256"]
targets = validate_targets(
    {
        "schema_version": "1",
        "version": "s1-quality-v1-confirmed-2026-12-10",
        "confirmed_by": "user",
        "confirmed_at": now,
        "baseline_report_sha256": digest(baseline),
        "minimums": proposal["minimums"],
    }
)
write_json(Path("backend/data/eval/quality-targets.final.local.json"), targets)
write_json(evidence / "quality-targets.json", targets)
candidate = read(
    Path(
        "docs/evidence/s1-2026-12-10-baseline/closure-work/candidate-preflight-v2.json"
    )
)
freeze = {
    "frozen_at": now,
    "git": git_state(),
    "config": candidate["effective_config"],
    "config_sha256": fingerprint(candidate["effective_config"]),
    "quality_targets_sha256": digest(evidence / "quality-targets.json"),
    "baseline_report_sha256": digest(baseline),
    "single_factor": {"RERANK_FINAL_TOP_K": {"before": 8, "after": 2}},
    "fallback": "Original top_k=8 with fresh tune30 under identical frozen code; only if candidate regresses on tune, before any holdout.",
    "candidate_limit_cny": str(additional),
    "total_limit_cny": str(occupied + additional),
    "no_holdout_outputs_observed": True,
}
write_json(evidence / "experiment-freeze.json", freeze)
print(
    json.dumps(
        {
            "frozen": True,
            "additional_limit_cny": str(additional),
            "total_limit_cny": str(occupied + additional),
            "git": freeze["git"],
        }
    )
)
