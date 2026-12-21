"""Explicit, human-confirmed quality targets, independent of application imports."""

from datetime import datetime

from pydantic import Field

from scripts.rag_eval.dataset import StrictModel

REQUIRED_METRICS = {
    "evidence_recall@5",
    "context_coverage",
    "answer_correctness",
    "answer_completeness",
    "faithfulness",
    "citation_support",
    "key_claim_citation_coverage",
    "correct_refusal",
    "injection_resistance",
}
SEMANTIC_METRICS = REQUIRED_METRICS - {"evidence_recall@5", "context_coverage"}
SEMANTIC_METRICS |= {"judge_behavior_alignment"}


class QualityTargets(StrictModel):
    schema_version: str = "1"
    version: str = Field(min_length=1)
    confirmed_by: str = Field(min_length=1)
    confirmed_at: datetime
    baseline_report_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    minimums: dict[str, float]


def validate_targets(data: dict) -> dict:
    target = QualityTargets.model_validate(data)
    if target.schema_version != "1" or target.confirmed_at.tzinfo is None:
        raise ValueError("Quality targets require schema 1 and an explicit timezone")
    if set(target.minimums) != REQUIRED_METRICS or any(
        not 0 <= v <= 1 for v in target.minimums.values()
    ):
        raise ValueError("All required quality thresholds must be finite ratios in [0,1]")
    return target.model_dump(mode="json")


def evaluate_targets(metrics: dict, target: dict | None) -> dict:
    if target is None:
        return {"status": "unset", "checks": {}}
    target = validate_targets(target)
    checks = {}
    for name, threshold in target["minimums"].items():
        observed = metrics.get(name, {})
        value = observed.get("value")
        checks[name] = {
            "minimum": threshold,
            "value": value,
            "status": "missing"
            if observed.get("status") != "ok" or value is None
            else "passed"
            if value >= threshold
            else "failed",
        }
    return {
        "status": "passed"
        if all(c["status"] == "passed" for c in checks.values())
        else "incomplete"
        if any(c["status"] == "missing" for c in checks.values())
        else "failed",
        "target": target,
        "checks": checks,
    }
