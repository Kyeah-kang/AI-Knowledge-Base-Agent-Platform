"""Read actual answers, visible evidence and current Judge; never approves anything."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "backend"))
from scripts.rag_eval.attempts import fingerprint, latest
from scripts.rag_eval.dataset import load_suite

sys.stdout.reconfigure(encoding="utf-8")
p = argparse.ArgumentParser()
p.add_argument("run", type=Path)
p.add_argument("ids", nargs="*")
p.add_argument("--contexts", action="store_true")
a = p.parse_args()
_, cases, _ = load_suite(Path("backend/data/eval/v1"))
contexts = {}
for c in cases:
    if a.ids and c.id not in a.ids:
        continue
    r = latest(a.run, "records", c.id)
    if r is None:
        continue
    j = latest(a.run, "judgements", c.id)
    refs = []
    for row in r.get("visible_context", []):
        h = fingerprint(row)
        contexts[h] = row
        refs.append(h)
    result = {
        "case": c.model_dump(),
        "status": r["status"],
        "answer": r["answer"],
        "refusal_event": r.get("refusal"),
        "citations": [
            {k: x.get(k) for k in ("citation_id", "source", "version", "document_id")}
            for x in r.get("citations", [])
        ],
        "contexts": refs,
        "access": [
            o
            for o in r.get("observations", [])
            if o.get("stage") in {"access_scope", "access_denied", "refusal"}
        ],
        "judge": {
            k: j.get(k)
            for k in ("status", "error", "verdict", "extra_errors", "omissions")
        }
        if j
        else None,
    }
    print(json.dumps(result, ensure_ascii=False))
if a.contexts:
    for h, row in contexts.items():
        print(
            json.dumps(
                {
                    "context_sha256": h,
                    "visible_context": {
                        k: row.get(k)
                        for k in ("source", "citation_id", "channel", "content")
                    },
                },
                ensure_ascii=False,
            )
        )
