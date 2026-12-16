"""Append-only retries; legacy first attempts remain readable in their original paths."""

import hashlib
import json
from pathlib import Path


def fingerprint(value) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def latest(out: Path, kind: str, case_id: str) -> dict | None:
    original = out / kind / (case_id + ".json")
    retries = sorted((out / "attempts" / kind / case_id).glob("*.json"))
    path = retries[-1] if retries else original
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def append(out: Path, kind: str, case_id: str, value: dict) -> None:
    from scripts.rag_eval.reports import write_json

    original = out / kind / (case_id + ".json")
    original.parent.mkdir(parents=True, exist_ok=True)
    if not original.exists():
        write_json(original, value)
        return
    directory = out / "attempts" / kind / case_id
    directory.mkdir(parents=True, exist_ok=True)
    revision = max((int(p.stem) for p in directory.glob("*.json")), default=1) + 1
    write_json(directory / f"{revision:04d}.json", value)


def reusable(record: dict | None) -> bool:
    return bool(
        record
        and record.get("status") == "completed"
        and record.get("done") is True
        and record.get("observation_complete") is True
        and not record.get("errors")
    )


def run_metadata(out: Path) -> dict:
    public_manifest = out / "manifest.public.json"
    manifest_path = public_manifest if public_manifest.is_file() else out / "manifest.json"
    initial = json.loads(manifest_path.read_text(encoding="utf-8"))
    current = initial
    extensions = out / "extensions"
    public_extensions = sorted(extensions.glob("*.public.json"))
    paths = public_extensions or sorted(extensions.glob("*.json"))
    for path in paths:
        extension = json.loads(path.read_text(encoding="utf-8"))
        if extension["previous_manifest_sha256"] != fingerprint(current):
            raise ValueError("Run selection history hash mismatch")
        following = extension["manifest"]
        if not set(current["case_ids"]) < set(following["case_ids"]):
            raise ValueError("Run extension must preserve previous cases")
        if any(current.get(k) != following.get(k) for k in current if k not in {"case_ids"}):
            raise ValueError("Run extension changed frozen metadata")
        current = following
    return current
