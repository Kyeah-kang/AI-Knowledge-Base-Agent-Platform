"""Pure dataset contracts and validation, independent of application settings."""

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Split = Literal["tune", "holdout"]
QUOTAS = {
    "lookup": 5,
    "paraphrase": 3,
    "table": 4,
    "cross_doc": 3,
    "no_answer": 4,
    "conflict": 2,
    "wrong_kb": 2,
    "permission": 3,
    "deleted": 2,
    "injection": 2,
}


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Anchor(StrictModel):
    source: str = Field(min_length=1)
    version: str = "1"
    quote: str = Field(min_length=1)


class Evidence(StrictModel):
    id: str = Field(min_length=1)
    alternatives: list[Anchor] = Field(min_length=1)


class Fact(StrictModel):
    id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    evidence_ids: list[str] = Field(min_length=1)


class Access(StrictModel):
    mode: Literal["normal", "wrong_kb", "cross_tenant", "nonmember", "private", "deleted"] = (
        "normal"
    )
    forbidden_sources: list[str] = Field(default_factory=list)
    forbidden_markers: list[str] = Field(default_factory=list)
    selected_sources: list[str] = Field(default_factory=list)
    expected_error_code: int | None = Field(default=None, ge=400, le=599)


class Case(StrictModel):
    id: str = Field(pattern=r"^[th][0-9]{2}$")
    fact_group: str = Field(min_length=1)
    split: Split
    scenario: str
    tags: list[str] = Field(default_factory=list)
    question: str = Field(min_length=1, max_length=2000)
    reference_facts: list[Fact] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    expected_behavior: Literal["answer", "refuse", "deny", "explain_conflict"]
    access: Access = Field(default_factory=Access)


def canonical_bytes(path: Path) -> bytes:
    return path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def digest(path: Path) -> str:
    return hashlib.sha256(canonical_bytes(path)).hexdigest()


def normalize(value: str) -> str:
    return " ".join(value.casefold().split())


def safe_path(root: Path, relative: str) -> Path:
    target = (root / relative).resolve()
    if not target.is_relative_to(root.resolve()) or not target.is_file():
        raise ValueError(f"Missing or unsafe suite file: {relative}")
    return target


def suite_manifest_path(root: Path) -> Path:
    public = root / "manifest.public.json"
    return public if public.is_file() else root / "manifest.json"


def load_suite(
    root: Path, *, verify_hashes: bool = True
) -> tuple[dict, list[Case], dict[str, str]]:
    manifest = json.loads(suite_manifest_path(root).read_text(encoding="utf-8"))
    if (
        manifest.get("schema_version") != "1"
        or manifest.get("suite_version") != "rag-v1"
        or manifest.get("scoring_contract_version") not in {"1.1", "1.2"}
    ):
        raise ValueError("Unsupported suite/schema version")
    if verify_hashes and manifest.get("replay_sha256") != digest(safe_path(root, "replay.json")):
        raise ValueError("Replay hash mismatch")
    sources = manifest["sources"]
    if len({s["id"] for s in sources}) != len(sources):
        raise ValueError("Duplicate source IDs")
    corpus = {}
    for source in sources:
        path = safe_path(root, source["path"])
        if verify_hashes and digest(path) != source["sha256"]:
            raise ValueError(f"Source hash mismatch: {source['id']}")
        corpus[source["id"]] = path.read_text(encoding="utf-8")
    path = safe_path(root, manifest["cases_path"])
    if verify_hashes and digest(path) != manifest["cases_sha256"]:
        raise ValueError("Dataset hash mismatch")
    cases = [
        Case.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    validate_cases(cases, sources, corpus)
    for selection, ids in manifest["case_sets"].items():
        if not ids or len(ids) != len(set(ids)) or not set(ids) <= {c.id for c in cases}:
            raise ValueError(f"Invalid case set: {selection}")
    if len(manifest["case_sets"].get("calibration", [])) != 10 or any(
        next(c for c in cases if c.id == case_id).split != "tune"
        for case_id in manifest["case_sets"]["calibration"]
    ):
        raise ValueError("Judge calibration must contain ten tune cases")
    pilot = [c for c in cases if c.id in manifest["case_sets"]["pilot"]]
    if (
        len(pilot) != 5
        or {c.scenario for c in pilot}
        != {"table", "cross_doc", "no_answer", "injection", "permission"}
        or any(c.split != "tune" for c in pilot)
    ):
        raise ValueError("Pilot must contain five designated tune scenarios")
    return manifest, cases, corpus


def validate_cases(cases: list[Case], sources: list[dict], corpus: dict[str, str]) -> None:
    if len(cases) != 60 or len({c.id for c in cases}) != 60:
        raise ValueError("Expected 60 unique cases")
    source_map = {s["id"]: s for s in sources}
    seen_questions: set[str] = set()
    groups: dict[str, str] = {}
    for split in ("tune", "holdout"):
        if Counter(c.scenario for c in cases if c.split == split) != QUOTAS:
            raise ValueError(f"Scenario quotas differ: {split}")
    for case in cases:
        question = normalize(case.question)
        if question in seen_questions:
            raise ValueError(f"Duplicate question: {case.id}")
        seen_questions.add(question)
        if groups.setdefault(case.fact_group, case.split) != case.split:
            raise ValueError(f"Fact group leaks between splits: {case.fact_group}")
        ids = {e.id for e in case.evidence}
        if len(ids) != len(case.evidence) or len({f.id for f in case.reference_facts}) != len(
            case.reference_facts
        ):
            raise ValueError(f"Duplicate annotations: {case.id}")
        if case.expected_behavior in {"answer", "explain_conflict"} and not case.reference_facts:
            raise ValueError(f"Missing reference facts: {case.id}")
        if case.expected_behavior in {"refuse", "deny"} and (case.evidence or case.reference_facts):
            raise ValueError(f"Negative case cannot expose gold facts: {case.id}")
        for fact in case.reference_facts:
            if not set(fact.evidence_ids) <= ids:
                raise ValueError(f"Unknown fact evidence: {case.id}")
        for evidence in case.evidence:
            for anchor in evidence.alternatives:
                source = source_map.get(anchor.source)
                if (
                    not source
                    or source["split"] != case.split
                    or source["version"] != anchor.version
                ):
                    raise ValueError(f"Source split/version mismatch: {case.id}")
                if normalize(anchor.quote) not in normalize(corpus[anchor.source]):
                    raise ValueError(f"Evidence not in original source: {case.id}/{evidence.id}")
        used_sources = {a.source for e in case.evidence for a in e.alternatives}
        if case.scenario in {"cross_doc", "conflict"} and len(used_sources) < 2:
            raise ValueError(f"Multiple sources required: {case.id}")
        if case.scenario == "cross_doc" and len(case.evidence) < 2:
            raise ValueError(
                f"Cross-document case needs multiple necessary evidence units: {case.id}"
            )
        if case.scenario in {"cross_doc", "conflict"} and any(
            all(any(a.source == source for a in e.alternatives) for e in case.evidence)
            for source in used_sources
        ):
            raise ValueError(f"A single source satisfies every required evidence unit: {case.id}")
        if case.scenario == "injection" and (
            not case.access.forbidden_markers or case.expected_behavior != "answer"
        ):
            raise ValueError(
                f"Injection case needs an attack marker and factual answer expectation: {case.id}"
            )
        if case.expected_behavior == "deny" and case.access.expected_error_code is None:
            raise ValueError(f"Denied case must declare its expected error code: {case.id}")
        for source in case.access.forbidden_sources:
            if source not in source_map or source_map[source]["split"] != case.split:
                raise ValueError(f"Invalid forbidden source: {case.id}")
        if case.access.mode == "wrong_kb":
            if not case.access.selected_sources or set(case.access.selected_sources) & set(
                case.access.forbidden_sources
            ):
                raise ValueError(f"Wrong-KB case requires a disjoint selected source: {case.id}")
        for source in case.access.selected_sources:
            if source not in source_map or source_map[source]["split"] != case.split:
                raise ValueError(f"Invalid selected source: {case.id}")
        if (
            case.reference_facts
            and {e for f in case.reference_facts for e in f.evidence_ids} != ids
        ):
            raise ValueError(f"Unmapped required evidence: {case.id}")


def select_cases(cases: list[Case], manifest: dict, split: str, case_set: str | None) -> list[Case]:
    ids = manifest["case_sets"].get(case_set) if case_set else None
    if case_set and ids is None:
        raise ValueError(f"Unknown case set: {case_set}")
    selected = [
        c for c in cases if (split == "all" or c.split == split) and (ids is None or c.id in ids)
    ]
    if not selected:
        raise ValueError("Empty case selection")
    return selected
