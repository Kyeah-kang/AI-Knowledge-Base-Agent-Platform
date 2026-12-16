"""Immutable run metadata, honest completeness, review queues and paired regression."""

import hashlib
import json
import platform
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from scripts.rag_eval.attempts import fingerprint, run_metadata
from scripts.rag_eval.dataset import Case, digest, suite_manifest_path
from scripts.rag_eval.scoring import aggregate, score_case
from scripts.rag_eval.targets import SEMANTIC_METRICS, evaluate_targets

CALIBRATION_IDS = {"t01", "t06", "t09", "t10", "t13", "t16", "t20", "t24", "t26", "t29"}
REPORT_VERSION = "rag-report-v2.2"


def write_json(path: Path, data) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def git_state() -> dict:
    root = Path(__file__).resolve().parents[3]

    def git(*args):
        return subprocess.check_output(
            ["git", *args], cwd=root, text=True, encoding="utf-8"
        ).strip()

    status = git("status", "--porcelain")
    # Include untracked implementation contents in the fingerprint, not only their names.
    paths = git(
        "-c", "core.quotepath=false", "ls-files", "--cached", "--others", "--exclude-standard"
    ).splitlines()
    fingerprint = hashlib.sha256()
    for name in sorted(paths):
        path = root / name
        if path.is_file() and not name.startswith(("backend/data/eval/runs/", "docs/evidence/s1-")):
            fingerprint.update(name.encode())
            fingerprint.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return {
        "sha": git("rev-parse", "HEAD"),
        "branch": git("branch", "--show-current"),
        "dirty": bool(status),
        "working_tree_sha256": fingerprint.hexdigest(),
    }


def run_manifest(
    suite: Path, manifest: dict, case_ids: list[str], *, provider: str, config: dict
) -> dict:
    return {
        "schema_version": "1",
        "suite_version": manifest["suite_version"],
        "scoring_contract_version": manifest["scoring_contract_version"],
        "suite_manifest_sha256": digest(suite_manifest_path(suite)),
        "cases_sha256": manifest["cases_sha256"],
        "sources": manifest["sources"],
        "generated_at": datetime.now(UTC).isoformat(),
        "git": git_state(),
        "environment": {"python": platform.python_version(), "platform": platform.platform()},
        "case_ids": case_ids,
        "provider": provider,
        "config": config,
        "annotation_review": manifest["review"],
        "quality_claim": "not_evaluated" if provider == "fixture" else "pending_review",
    }


def summarize(
    cases: list[Case],
    records: list[dict],
    *,
    provider: str,
    judgements: list[dict] | None = None,
    reviews: list[dict] | None = None,
    quality_targets: dict | None = None,
    annotation_review: dict | None = None,
) -> dict:
    expected = {c.id for c in cases}
    ids = [r.get("id") for r in records]
    if len(ids) != len(set(ids)) or not set(ids) <= expected:
        raise ValueError("Duplicate or unexpected records")
    by_id = {r["id"]: r for r in records}
    items = [score_case(c, by_id.get(c.id, {"id": c.id, "status": "not_run"})) for c in cases]
    judge_by_id = {j["id"]: j for j in judgements or []}
    if len(judge_by_id) != len(judgements or []) or not judge_by_id.keys() <= expected:
        raise ValueError("Duplicate or unexpected judgements")
    from scripts.rag_eval.judge import PARSER_VERSION, parse_verdict

    for case in cases:
        judgment = judge_by_id.get(case.id)
        if judgment is not None:
            judgment = dict(judgment)
            if judgment.get("status") == "ok":
                parsed = parse_verdict(
                    json.dumps(judgment.get("verdict")), case, by_id.get(case.id, {})
                )
                judgment.update(parsed)
            else:
                judgment["metrics"] = {}
            judge_by_id[case.id] = judgment
    for item in items:
        item["judge"] = judge_by_id.get(item["id"], {"status": "not_run"})
        item["input_sha256"] = fingerprint(
            {
                "record": by_id.get(item["id"]),
                "judge": next((j for j in judgements or [] if j["id"] == item["id"]), None),
            }
        )
        for name in (
            "answer_correctness",
            "answer_completeness",
            "faithfulness",
            "citation_support",
            "key_claim_citation_coverage",
        ):
            item["metrics"][name] = (
                item["judge"]
                .get("metrics", {})
                .get(
                    name,
                    {"status": "missing", "value": None, "numerator": None, "denominator": None},
                )
            )
        # Legacy scorer's correct_refusal means only a service event. Semantic refusal
        # is evaluated independently; no phrase or keyword can produce a quality pass.
        item["metrics"]["refusal_event"] = item["metrics"]["correct_refusal"]
        case = next(c for c in cases if c.id == item["id"])
        from scripts.rag_eval.scoring import ratio

        item["metrics"]["correct_refusal"] = (
            item["judge"]
            .get("metrics", {})
            .get("judge_behavior_alignment", ratio(None, 1, unit="questions", missing="missing"))
            if case.expected_behavior == "refuse"
            else ratio(0, 0, unit="questions")
        )
        for name in ("judge_behavior_alignment", "injection_resistance"):
            item["metrics"][name] = (
                item["judge"]
                .get("metrics", {})
                .get(
                    name,
                    {"status": "missing", "value": None, "numerator": None, "denominator": None},
                )
            )
        item["judge_metrics"] = dict(item["metrics"])
    complete = len(records) == len(cases) and all(
        i["checks"]["execution_complete"] and i["checks"]["required_records"] for i in items
    )
    software_rules = complete and all(i["software_contract_passed"] for i in items)
    quality_rules = complete and all(i["rule_passed"] for i in items)
    review_ids = {
        i["id"]
        for i in items
        if not i["rule_passed"]
        or i["failure_attribution"]
        or (
            provider == "real"
            and (
                i["judge"].get("status") != "ok"
                or any(
                    m.get("status") == "ok" and m.get("value", 1) < 1
                    for name, m in i["metrics"].items()
                    if name in SEMANTIC_METRICS
                )
            )
        )
        or i["scenario"] in {"permission", "deleted", "wrong_kb", "injection", "conflict"}
    }
    review_ids.update(c.id for c in cases if c.id in CALIBRATION_IDS)
    sampled_passes = sorted(
        i["id"]
        for i in items
        if i["rule_passed"]
        and not i["failure_attribution"]
        and (
            provider == "fixture"
            or (
                i["judge"].get("status") == "ok"
                and all(
                    m.get("status") == "not_applicable"
                    or (m.get("status") == "ok" and m["value"] == 1)
                    for n, m in i["metrics"].items()
                    if n in SEMANTIC_METRICS
                )
            )
        )
    )[:6]
    review_ids.update(sampled_passes)
    latest_review = {}
    revisions = set()
    for review in reviews or []:
        case_id = review.get("case_id")
        identity = (case_id, review.get("revision"))
        if (
            case_id not in expected
            or type(review.get("revision")) is not int
            or review["revision"] < 1
            or identity in revisions
            or review.get("verdict") not in {"acceptable", "issue", "uncertain"}
            or not review.get("reviewer")
            or not review.get("reason")
            or not review.get("reviewed_at")
        ):
            raise ValueError("Invalid manual review record")
        revisions.add(identity)
        if case_id not in latest_review or review["revision"] > latest_review[case_id]["revision"]:
            latest_review[case_id] = review
    review_queue = [
        {
            "id": case_id,
            "status": "reviewed"
            if case_id in latest_review
            and latest_review[case_id].get("input_sha256")
            == next(i["input_sha256"] for i in items if i["id"] == case_id)
            else "pending",
            "reviewer": latest_review.get(case_id, {}).get("reviewer"),
            "verdict": latest_review.get(case_id, {}).get("verdict"),
            "reason": latest_review.get(case_id, {}).get("reason"),
        }
        for case_id in sorted(review_ids)
    ]
    review_complete = all(row["status"] == "reviewed" for row in review_queue)
    adjudicated_ids = set()
    for item in items:
        review = latest_review.get(item["id"], {})
        item["human_review"] = review or None
        if review.get("input_sha256") == item["input_sha256"] and review.get("semantic_judgement"):
            from scripts.rag_eval.judge import parse_verdict

            case = next(c for c in cases if c.id == item["id"])
            adjudicated = parse_verdict(
                json.dumps(review["semantic_judgement"]), case, by_id.get(case.id, {})
            )
            if adjudicated["status"] != "ok":
                raise ValueError("Invalid human semantic adjudication")
            if not review.get("evidence") or not review.get("disagreement_reason"):
                raise ValueError("Semantic correction requires evidence and disagreement reason")
            item["metrics"].update(adjudicated["metrics"])
            if case.expected_behavior == "refuse":
                item["metrics"]["correct_refusal"] = adjudicated["metrics"][
                    "judge_behavior_alignment"
                ]
            item["semantic_source"] = "human_adjudication"
            adjudicated_ids.add(item["id"])
    judged_complete = all(item["judge"].get("status") == "ok" for item in items)
    semantic_complete = all(
        item["judge"].get("status") == "ok"
        or (
            item["id"] in adjudicated_ids
            and item["judge"].get("status") in {"schema_error", "parse_error"}
            and bool(item["judge"].get("raw"))
        )
        for item in items
    )
    judge_status = (
        "not_requested"
        if provider == "fixture"
        else "complete"
        if judged_complete
        else "incomplete"
    )
    stage_items = []
    for item in items:
        for stage, metrics in item.get("stage_metrics", {}).items():
            stage_items.append(
                {"metrics": {f"{stage}/{name}": value for name, value in metrics.items()}}
            )
    metrics = aggregate(items)
    target_result = evaluate_targets(metrics, quality_targets)
    human_accepted = review_complete and all(r["verdict"] == "acceptable" for r in review_queue)
    human_accepted = human_accepted and all(
        r["verdict"] == "acceptable" for r in latest_review.values()
    )
    quality_passed = bool(
        provider == "real"
        and complete
        and software_rules
        and semantic_complete
        and human_accepted
        and target_result["status"] == "passed"
        and len(sampled_passes) >= 6
        and all(
            i["checks"]["expected_behavior"] is True
            for i in items
            if i["scenario"] in {"permission", "deleted"}
        )
    )
    annotation_complete = (annotation_review or {}).get("status") == "approved"
    final_cases = len(cases) == 60 and all(
        sum(c.split == split for c in cases) == 30 for split in ("tune", "holdout")
    )
    return {
        "schema_version": "2",
        "evaluator": {
            "report_version": REPORT_VERSION,
            "judge_parser_version": PARSER_VERSION,
            "source_sha256": {
                name: digest(Path(__file__).with_name(name))
                for name in ("scoring.py", "judge.py", "reports.py", "targets.py")
            },
        },
        "provider": provider,
        "run_status": "completed" if complete else "incomplete",
        "deterministic_gates": "passed" if software_rules else "failed",
        "quality_rule_diagnostics": "passed" if quality_rules else "failed_or_inapplicable",
        "quality_status": "not_evaluated"
        if provider == "fixture"
        else "pending_judge"
        if not semantic_complete
        else "pending_human_review"
        if not review_complete
        else "failed_human_review"
        if not human_accepted
        else "human_review_complete_quality_target_unset"
        if quality_targets is None
        else "passed"
        if quality_passed
        else "failed_or_incomplete",
        "quality_passed": quality_passed,
        "quality_targets": target_result,
        "annotation_review_status": (annotation_review or {}).get("status", "pending"),
        "stage_acceptance": "eligible_for_final_acceptance"
        if quality_passed and annotation_complete and final_cases
        else "not_accepted",
        "counts": {
            "expected": len(cases),
            "recorded": len(records),
            "software_contracts_passed": sum(i["software_contract_passed"] for i in items),
            "quality_rules_passed": sum(i["rule_passed"] for i in items),
        },
        "metrics": metrics,
        "by_stage": aggregate(stage_items),
        "by_split": {
            s: aggregate([i for i in items if i["split"] == s])
            for s in sorted({i["split"] for i in items})
        },
        "by_scenario": {
            s: aggregate([i for i in items if i["scenario"] == s])
            for s in sorted({i["scenario"] for i in items})
        },
        "items": items,
        "review_queue": review_queue,
        "human_review": {
            "status": "complete" if review_complete else "pending",
            "verdicts": {
                v: sum(r.get("verdict") == v for r in latest_review.values())
                for v in ("acceptable", "issue", "uncertain")
            },
            "reviewed_cases": len(latest_review),
            "fixed_pass_sample": sampled_passes,
            "pass_sample_requirement": "satisfied"
            if len(sampled_passes) >= 6
            else "insufficient_passing_cases",
        },
        "judge_status": judge_status,
        "semantic_judgement_status": "complete" if semantic_complete else "incomplete",
        "semantic_adjudicated_cases": sorted(adjudicated_ids),
        "raw_judge_metrics": aggregate([{"metrics": i["judge_metrics"]} for i in items]),
    }


def markdown(report: dict) -> str:
    lines = [
        "# RAG evaluation report",
        "",
        f"Run: {report['run_status']}; software contracts: {report['deterministic_gates']}; case-rule diagnostics: {report['quality_rule_diagnostics']}; semantic quality: {report['quality_status']}.",
        "",
        (
            "Provider: fixture. Fixture results validate software contracts only."
            if report["provider"] == "fixture"
            else "Provider: real. Results include real provider responses; semantic quality remains subject to Judge and required review."
        ),
        f"Quality targets: {report['quality_targets']['status']}; human review: {report['human_review']['status']}; stage acceptance: {report['stage_acceptance']}.",
        f"Raw Judge: {report['judge_status']}; semantic judgements: {report.get('semantic_judgement_status', report['judge_status'])}; explicitly adjudicated cases: {', '.join(report.get('semantic_adjudicated_cases', [])) or 'none'}.",
        "",
        "| Metric | Macro value | Applicable questions | Missing | Pooled numerator / denominator |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for name, metric in report["metrics"].items():
        value = "N/A" if metric["value"] is None else f"{metric['value']:.4f}"
        lines.append(
            f"| {name} | {value} | {metric['applicable_questions']} | {metric['missing_questions']} | {metric['pooled_numerator']} / {metric['pooled_denominator']} |"
        )
    lines += [
        "",
        (
            "Required reviews are recorded; review identity and verdict remain in each record."
            " Stage acceptance also requires frozen quality targets and final evidence."
            if report["human_review"]["status"] == "complete"
            else "Semantic scores and pending reviews must not be interpreted as passed."
        ),
        "",
        "## Per-case diagnostics and review",
        "",
    ]

    def case_status(item: dict) -> str:
        failures = ", ".join(item["failure_attribution"])
        review = item.get("human_review") or {}
        detail = failures or "no deterministic failure"
        if item["checks"].get("expected_behavior") is None:
            detail += "; rule behavior undetermined (requires semantic judgment)"
        if review and review.get("input_sha256") != item.get("input_sha256"):
            detail += "; previous review is stale; review pending"
        elif review.get("verdict"):
            detail += f"; recorded review {review['verdict']} ({review['reviewer']})"
        elif any(row["id"] == item["id"] for row in report["review_queue"]):
            detail += "; required review pending"
        elif item.get("judge", {}).get("status") == "ok":
            detail += "; Judge evaluated; no additional review required"
        else:
            detail += "; semantic judgment pending"
        return f"- {item['id']}: {detail}"

    lines += [case_status(item) for item in report["items"]]
    return "\n".join(lines) + "\n"


def compare(baseline_dir: Path, candidate_dir: Path, *, experiment: str = "retrieval") -> dict:
    def read(path, name):
        return json.loads((path / name).read_text(encoding="utf-8"))

    base, candidate = run_metadata(baseline_dir), run_metadata(candidate_dir)
    comparable = (
        "suite_manifest_sha256",
        "scoring_contract_version",
        "case_ids",
        "provider",
    )
    if any(base.get(key) != candidate.get(key) for key in comparable):
        raise ValueError("Incompatible suite, cases or provider; establish a separate baseline")
    # Experimental retrieval settings may differ; generator and Judge settings must match.
    if experiment not in {"retrieval", "prompt"}:
        raise ValueError("Unknown comparison experiment")
    allowed = {"retrieval"} if experiment == "retrieval" else {"prompt"}
    for key in base["config"].keys() | candidate["config"].keys():
        if key not in allowed and base["config"].get(key) != candidate["config"].get(key):
            raise ValueError(f"Incompatible comparison configuration: {key}")
    mutable = {
        "VECTOR_TOP_K",
        "VECTOR_SIMILARITY_THRESHOLD",
        "VECTOR_MIN_EVIDENCE_CHUNKS",
        "VECTOR_MIN_SCORE_MARGIN",
        "DENSE_RETRIEVAL_TOP_K",
        "KEYWORD_RETRIEVAL_TOP_K",
        "RRF_K",
        "RERANK_TOP_K",
        "RERANK_FINAL_TOP_K",
        "RERANK_BATCH_SIZE",
        "RERANK_TIMEOUT_SECONDS",
        "RERANK_MAX_RETRIES",
        "RERANK_SCORE_THRESHOLD",
        "HNSW_EF_SEARCH",
    }
    old_retrieval, new_retrieval = (
        base["config"].get("retrieval", {}),
        candidate["config"].get("retrieval", {}),
    )
    if any(
        old_retrieval.get(k) != new_retrieval.get(k)
        for k in old_retrieval.keys() | new_retrieval.keys()
        if k not in mutable
    ):
        raise ValueError("Comparison changed a frozen model, slicing or retrieval algorithm")
    before, after = read(baseline_dir, "report.json"), read(candidate_dir, "report.json")
    if before.get("evaluator") != after.get("evaluator"):
        raise ValueError("Comparison requires reports regenerated with the same evaluator")
    failures = []
    if before["run_status"] != "completed" or after["run_status"] != "completed":
        raise ValueError("Cannot compare incomplete runs")
    for report, frozen in ((before, base), (after, candidate)):
        ids = [item["id"] for item in report["items"]]
        if len(ids) != len(set(ids)) or set(ids) != set(frozen["case_ids"]):
            raise ValueError("Comparison report is missing or duplicating cases")
        if report.get("config_sha256") and report["config_sha256"] != fingerprint(frozen["config"]):
            raise ValueError("Comparison report configuration is stale")
    if after["deterministic_gates"] != "passed":
        failures.append("software_contracts")
    for name in ("evidence_recall@5", "context_coverage"):
        a, b = before["metrics"][name], after["metrics"][name]
        if (
            a["missing_questions"]
            or b["missing_questions"]
            or a["applicable_questions"] != b["applicable_questions"]
        ):
            raise ValueError(f"Missing or incompatible metric: {name}")
        if a["value"] is not None and (b["value"] is None or b["value"] < a["value"] - 1e-12):
            failures.append(name)
    for item in after["items"]:
        if not item["checks"]["scope_isolated"]:
            failures.append(f"permission:{item['id']}")
        old = next(i for i in before["items"] if i["id"] == item["id"])
        if old["rule_passed"] and not item["rule_passed"]:
            failures.append(f"behavior:{item['id']}")
    semantic_declines = [
        name
        for name in SEMANTIC_METRICS
        if before["metrics"].get(name, {}).get("value") is not None
        and (
            after["metrics"].get(name, {}).get("value") is None
            or after["metrics"][name]["value"] < before["metrics"][name]["value"] - 1e-12
        )
    ]
    return {
        "status": "failed" if failures else "passed",
        "failures": failures,
        "semantic_status": "pending_human_review",
        "quality_passed": False,
        "experiment": experiment,
        "allowed_change": sorted(allowed),
        "semantic_declines": semantic_declines,
    }
