"""Record explicit Codex decisions after inspecting answers and actual evidence."""

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "backend"))
from scripts.evaluate_rag_suite import artifacts
from scripts.rag_eval.attempts import fingerprint, latest, run_metadata
from scripts.rag_eval.dataset import digest, load_suite
from scripts.rag_eval.reports import write_json

p = argparse.ArgumentParser()
p.add_argument("run", type=Path)
p.add_argument("decisions", type=Path)
a = p.parse_args()
decisions = json.loads(a.decisions.read_text(encoding="utf-8"))
frozen = run_metadata(a.run)
_, cases, _ = load_suite(Path("backend/data/eval/v1"))
cases = [c for c in cases if c.id in frozen["case_ids"]]
assert set(decisions) <= {c.id for c in cases}
(a.run / "reviews").mkdir(exist_ok=True)
for case_id, decision in decisions.items():
    assert decision["verdict"] in {"acceptable", "issue", "uncertain"}
    assert decision["reason"]
    r, j = latest(a.run, "records", case_id), latest(a.run, "judgements", case_id)
    assert r and j
    existing = list((a.run / "reviews").glob(case_id + ".*.json"))
    rev = max((int(x.stem.split(".")[-1]) for x in existing), default=0) + 1
    review = {
        "case_id": case_id,
        "revision": rev,
        "reviewer": "Codex (user-delegated AI reviewer)",
        "reviewer_type": "user_delegated_ai",
        "reviewer_supplied": True,
        "reviewed_at": datetime.now(UTC).isoformat(),
        "input_sha256": fingerprint({"record": r, "judge": j}),
        "evidence": {
            "record_fingerprint": fingerprint(r),
            "judge_fingerprint": fingerprint(j),
            "visible_context_sha256": fingerprint(r.get("visible_context")),
            "citations": [
                {k: c.get(k) for k in ("citation_id", "source", "version")}
                for c in r.get("citations", [])
            ],
            "access_observations": [
                o
                for o in r.get("observations", [])
                if o.get("stage") in {"access_scope", "access_denied"}
            ],
            "decision_file_sha256": digest(a.decisions),
        },
        **decision,
    }
    write_json(a.run / "reviews" / f"{case_id}.{rev:02d}.json", review)
report = artifacts(a.run, Path("backend/data/eval/v1"), cases, "real")
print(
    json.dumps(
        {
            k: report[k]
            for k in ("counts", "quality_status", "human_review", "stage_acceptance")
        }
    )
)
