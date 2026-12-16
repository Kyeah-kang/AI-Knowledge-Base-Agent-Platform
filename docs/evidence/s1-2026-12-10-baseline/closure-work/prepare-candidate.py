"""Offline analysis of one rerank limit candidate. No inference or DB writes.

Run from backend. Prior answers are cost proxies only, never candidate results.
"""

import json
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from scripts.rag_eval.attempts import fingerprint, latest, run_metadata
from scripts.rag_eval.dataset import digest, load_suite
from scripts.rag_eval.isolation import activate, load_profile
from scripts.rag_eval.reports import write_json
from scripts.rag_eval.scoring import aggregate, retrieval_scores


def cost(body, quote):
    size = len(json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode())
    bound = size + quote["token_bound"]["framing_tokens"]
    rates = quote["models"][body["model"]]
    return (Decimal(bound) * Decimal(rates["input_per_million"])
            + Decimal(body.get("max_tokens", 0)) * Decimal(rates["output_per_million"])) / 1000000


def main():
    out = Path("data/eval/runs/real-baseline-2026-12-10")
    evidence = Path(__file__).resolve().parent
    profile = load_profile(Path("data/eval/isolated.local.json"))
    activate(profile, "real")
    from app.rag.retriever import Retriever
    from app.services.chat_service import ChatService
    from scripts.rag_eval.judge import judge_messages
    from scripts.rag_eval.records import actual_visible_context
    from scripts.rag_eval.runner import effective_config

    frozen = run_metadata(out)
    current = effective_config("real")
    assert all(current[k] == frozen["config"][k] for k in current)
    candidate_config = json.loads(json.dumps(frozen["config"]))
    candidate_config["retrieval"]["RERANK_FINAL_TOP_K"] = 2
    # Secrets stay in the ignored local file. Exported effective config is sanitized.
    profile["env"]["RERANK_FINAL_TOP_K"] = "2"
    local = Path("data/eval/isolated.candidate.local.json")
    if not local.exists():
        write_json(local, profile)
    else:
        assert json.loads(local.read_text(encoding="utf-8")) == profile
    _, cases, _ = load_suite(Path("data/eval/v1"))
    quote = json.loads(Path("data/eval/pricing.local.json").read_text(encoding="utf-8"))
    ledger = json.loads(Path("data/eval/budget.local.json").read_text(encoding="utf-8"))
    used = sum(Decimal(e["occupied_cny"]) for e in ledger["entries"])
    service = ChatService.__new__(ChatService)
    service.observer = None
    items, rows = [], []
    answer_cost = judge_cost = Decimal(0)
    for case in [c for c in cases if c.split == "tune"]:
        record = latest(out, "records", case.id)
        # RERANK_FINAL_TOP_K is a prefix limit AFTER pointwise reranking. Existing
        # order/scores can be reused for component analysis, never new answers.
        final = record.get("stages", {}).get("final", [])[:2]
        visible = []
        proxy = {**record}
        if record.get("messages"):
            context = Retriever._format_context(None, final)
            citations = record["citations"][:2]
            system = service._build_rag_system_prompt(context, None, citations)
            messages = [{"role": "system", "content": system},
                        {"role": "user", "content": case.question}]
            # Capture guard text from the system used by the real builder.
            start, end = system.index("<knowledge>"), system.index("</knowledge>")
            guard = system[start:end + len("</knowledge>")]
            visible = actual_visible_context(messages, {"guarded": guard}, citations)
            proxy.update(messages=messages, visible_context=visible, citations=citations)
            body = {"model": "deepseek-flash", "messages": messages, "stream": True,
                    "max_tokens": 4096, "temperature": 0.7,
                    "thinking": {"type": "disabled"}}
            answer_cost += cost(body, quote)
        jbody = {"model": "deepseek-flash", "messages": judge_messages(case, proxy),
                 "max_tokens": 4096, "temperature": 0,
                 "response_format": {"type": "json_object"},
                 "thinking": {"type": "disabled"}}
        judge_cost += cost(jbody, quote)
        metrics = retrieval_scores(case, record.get("stages", {}).get("fused", []),
                                   visible, record.get("indexed"))
        items.append({"metrics": metrics})
        rows.append({"id": case.id, "evidence_units": len(case.evidence),
                     "retained_sources": [r["source"] for r in final],
                     "context_coverage": metrics["context_coverage"],
                     "baseline_context_chars": sum(len(r["content"]) for r in record["visible_context"]),
                     "proxy_context_chars": sum(len(r["content"]) for r in visible)})
    data = {
        "status": "proposal_only_requires_quality_target_and_paid_approval",
        "single_factor": {"RERANK_FINAL_TOP_K": {"before": 8, "after": 2}},
        "baseline_config_sha256": fingerprint(frozen["config"]),
        "candidate_config_sha256": fingerprint(candidate_config),
        "baseline_report_sha256": digest(out / "report.json"),
        "effective_config": candidate_config,
        "component_replay_metrics": aggregate(items),
        "case_analysis": rows,
        "cost_proxy": {"tune_answer_cny": str(answer_cost), "tune_judge_cny": str(judge_cost),
                       "tune_total_cny": str(answer_cost + judge_cost),
                       "same_mix_60_cny": str((answer_cost + judge_cost) * 2),
                       "basis": "candidate context prefix + prior baseline answer text + full output caps; NOT an upper bound or a candidate evaluation"},
        "planned_requests_no_retry_max": {"index_embedding": 18, "query_embedding": 50,
                                           "answer": 50, "judge": 60},
        "request_caps": {"input_tokens": 65536, "answer_output_tokens": 4096,
                         "judge_output_tokens": 4096, "deepseek_single_attempt_max_cny": "0.16384"},
        "uncapped_110_paid_requests_envelope_cny": "18.0224",
        "budget": {"occupied_cny": str(used), "total_remaining_cny": str(Decimal(10)-used),
                   "candidate_limit_cny": "5", "total_limit_cny": "10",
                   "additional_spend_hard_cap_cny": str(min(Decimal(5),Decimal(10)-used)),
                   "ledger": "backend/data/eval/budget.local.json",
                   "completion_guaranteed": False,
                   "stop_rule": "Reserve every outbound attempt including Judge/retries; stop before candidate CNY5 or total CNY10; unknown usage remains occupied"},
        "restrictions": ["No holdout outputs observed or used in selecting this factor",
                         "Component replay cannot prove semantic quality or new retrieval determinism",
                         "Tune30 must pass frozen targets before holdout30",
                         "No budget reset, no lowered thresholds, no mixed-config final60"],
    }
    write_json(evidence / "candidate-preflight-proposal.json", data)
    print(json.dumps({k:data[k] for k in ["single_factor","cost_proxy","budget"]}))


if __name__ == "__main__":
    main()
