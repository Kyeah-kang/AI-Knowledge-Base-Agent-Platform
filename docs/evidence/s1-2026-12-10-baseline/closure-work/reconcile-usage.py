"""Reconcile retained provider usage only after exact outbound-body hash matching.

Offline; no requests, DB access, ledger reset or discarded reservations.
Run from backend. A full ledger snapshot and per-entry evidence precede mutation.
"""

import argparse
import hashlib
import json
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from scripts.rag_eval.budget import Ledger
from scripts.rag_eval.dataset import digest, load_suite
from scripts.rag_eval.judge import judge_messages
from scripts.rag_eval.reports import write_json


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def request_hash(body):
    serialized = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
    return hashlib.sha256(serialized).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, default=Path("data/eval/runs/real-baseline-2026-12-10"))
    parser.add_argument("--budget-batch", choices=["baseline", "candidate"], default="baseline")
    parser.add_argument("--evidence-dir", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    path = Path("data/eval/budget.local.json")
    out = args.run
    evidence = args.evidence_dir
    evidence.mkdir(parents=True, exist_ok=True)
    before = read(path)
    _, cases, _ = load_suite(Path("data/eval/v1"))
    case_map = {c.id: c for c in cases}
    plan = []
    for case_id, case in case_map.items():
        rp = out / "records" / (case_id + ".json")
        if not rp.exists():
            continue
        record = read(rp)
        judges = [out / "judgements" / (case_id + ".json")]
        judges += sorted((out / "attempts/judgements" / case_id).glob("*.json"))
        entries = [(i, e) for i, e in enumerate(before["entries"])
                   if e.get("case_id") == case_id and e.get("phase") == "judge"
                   and e.get("run_id") == str(out.resolve())]
        assert len(judges) == len(entries)
        for jp, (index, entry) in zip(judges, entries, strict=True):
            judgment = read(jp)
            body = {"messages": judge_messages(case, record), "model": judgment["model"],
                    "max_tokens": judgment["max_tokens"], "response_format": {"type": "json_object"},
                    "temperature": judgment["temperature"], "thinking": {"type": "disabled"}}
            assert request_hash(body) == entry["request_sha256"], (case_id, str(jp))
            if entry["status"] == "usage_unknown" and judgment.get("usage"):
                plan.append({"index": index, "usage": judgment["usage"],
                             "evidence_path": str(jp), "evidence_sha256": digest(jp),
                             "request_sha256": entry["request_sha256"]})
        answers = [(i, e) for i, e in enumerate(before["entries"])
                   if e.get("case_id") == case_id and e.get("phase") == "answer"
                   and e.get("run_id") == str(out.resolve())]
        usage = [e["usage"] for e in record.get("observations", [])
                 if e.get("stage") == "model_usage" and e.get("usage")]
        if len(answers) == 1 and len(usage) == 1:
            index, entry = answers[0]
            body = {"messages": record["messages"], "model": "deepseek-flash", "max_tokens": 4096,
                    "stream": True, "temperature": 0.7, "thinking": {"type": "disabled"}}
            assert request_hash(body) == entry["request_sha256"], case_id
            if entry["status"] == "usage_unknown":
                plan.append({"index": index, "usage": usage[0],
                             "evidence_path": str(rp), "evidence_sha256": digest(rp),
                             "request_sha256": entry["request_sha256"]})
    if not plan:
        print("No further matching unknown usage to reconcile")
        return
    # Validate all bounds before any mutation.
    for row in plan:
        entry, usage = before["entries"][row["index"]], row["usage"]
        assert type(usage["prompt_tokens"]) is int and type(usage["completion_tokens"]) is int
        assert 0 <= usage["prompt_tokens"] <= entry["input_bound"]
        assert 0 <= usage["completion_tokens"] <= entry["output_cap"]
    write_json(evidence / "budget-before-reconciliation.json", before)
    write_json(evidence / "usage-reconciliation-plan.json", plan)
    limit = float(before["batch_limits_cny"][args.budget_batch])
    ledger = Ledger(path, before["quote"], limit, batch=args.budget_batch)
    for row in plan:
        with ledger.locked():
            entry = ledger.entries[row["index"]]
            assert entry["request_sha256"] == row["request_sha256"]
            assert entry["status"] == "usage_unknown"
            ledger._settle(row["index"], row["usage"])
    after = read(path)
    assert len(before["entries"]) == len(after["entries"])
    result = {"reconciled_entries": len(plan), "all_entry_count": len(after["entries"]),
              "before_occupied_cny": str(sum(Decimal(e["occupied_cny"]) for e in before["entries"])),
              "after_occupied_cny": str(sum(Decimal(e["occupied_cny"]) for e in after["entries"])),
              "remaining_unknown": sum(e["status"] == "usage_unknown" for e in after["entries"]),
              "interpretation": "Provider-reported tokens priced at verified uncached peak rates; not supplier invoice. Remaining unknown usage retains original reservation.",
              "ledger_sha256": digest(path)}
    write_json(evidence / "budget-after-reconciliation.json", after)
    write_json(evidence / "usage-reconciliation-result.json", result)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
