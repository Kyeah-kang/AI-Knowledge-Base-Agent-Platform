"""Versioned S1 CLI. validate/replay/report/compare never import app settings."""

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.rag_eval.attempts import append, fingerprint, latest, reusable, run_metadata  # noqa: E402
from scripts.rag_eval.dataset import load_suite, select_cases, suite_manifest_path  # noqa: E402
from scripts.rag_eval.reports import compare, markdown, run_manifest, summarize, write_json  # noqa: E402
from scripts.rag_eval.targets import validate_targets  # noqa: E402


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def evaluation_exit(report, *, judge_required=False):
    if report["run_status"] != "completed" or (
        judge_required
        and report.get("semantic_judgement_status", report["judge_status"]) != "complete"
    ):
        return 2
    if report["deterministic_gates"] != "passed":
        return 1
    if report["quality_targets"]["status"] != "unset":
        if (
            report["quality_status"] in {"pending_judge", "pending_human_review"}
            or report["quality_targets"]["status"] == "incomplete"
        ):
            return 2
        return 0 if report["quality_passed"] else 1
    return 0 if report["quality_rule_diagnostics"] == "passed" else 1


def artifacts(out, suite, cases, provider, quality_targets=None):
    expected = {c.id for c in cases}
    for kind in ("records", "judgements"):
        if any(p.stem not in expected for p in (out / kind).glob("*.json")):
            raise ValueError("Unexpected stored record or judgement")
    records = [value for c in cases if (value := latest(out, "records", c.id)) is not None]
    judgements = [value for c in cases if (value := latest(out, "judgements", c.id)) is not None]
    for judgement in judgements:
        record = next((r for r in records if r["id"] == judgement["id"]), None)
        if judgement.get("record_sha256") and judgement["record_sha256"] != fingerprint(record):
            judgement.update(status="stale_input", metrics={})
    reviews = (
        [read_json(path) for path in sorted((out / "reviews").glob("*.json"))]
        if (out / "reviews").exists()
        else []
    )
    frozen = run_metadata(out)
    if (
        quality_targets
        and frozen.get("quality_targets")
        and quality_targets != frozen["quality_targets"]
    ):
        raise ValueError("Frozen experiment targets cannot change")
    targets = quality_targets or frozen.get("quality_targets")
    if targets:
        target_hash = fingerprint(targets)
        target_path = out / ("quality-targets-" + target_hash + ".json")
        if not target_path.exists():
            write_json(target_path, targets)
    report = summarize(
        cases,
        records,
        provider=provider,
        judgements=judgements,
        reviews=reviews,
        quality_targets=targets,
        annotation_review=frozen.get("annotation_review"),
    )
    report["attempt_history"] = [
        str(p.relative_to(out)).replace("\\", "/")
        for p in sorted((out / "attempts").rglob("*.json"))
    ]
    report["config_sha256"] = fingerprint(frozen["config"])
    if (
        not frozen.get("quality_targets")
        or frozen.get("holdout_exposure") != "selected_with_frozen_config"
    ):
        report["stage_acceptance"] = "not_accepted"
    # Derived files are rebuilt atomically; immutable manifest/records are never overwritten.
    for name, value in (("report.json", report), ("review-queue.json", report["review_queue"])):
        temporary = out / (name + ".tmp")
        temporary.write_text(
            json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        temporary.replace(out / name)
    temporary = out / "report.md.tmp"
    temporary.write_text(markdown(report), encoding="utf-8")
    temporary.replace(out / "report.md")
    return report


def replay(suite, manifest, cases, output=None):
    from scripts.rag_eval.scoring import score_case

    fixture = read_json(suite / "replay.json")
    selected = {c.id: c for c in cases}
    records = []
    for sample in fixture["samples"]:
        result = score_case(selected[sample["id"]], sample["record"])
        for metric, expected in sample["expected_metrics"].items():
            actual = result["metrics"][metric]["value"]
            if actual != expected:
                raise ValueError(f"Replay mismatch {sample['id']}/{metric}: {actual} != {expected}")
        for check, expected in sample["expected_checks"].items():
            if result["checks"][check] != expected:
                raise ValueError(f"Replay mismatch {sample['id']}/{check}")
        records.append(sample["record"])
    if output:
        output.mkdir(parents=True, exist_ok=False)
        (output / "records").mkdir()
        write_json(
            output / "manifest.json",
            run_manifest(
                suite,
                manifest,
                [r["id"] for r in records],
                provider="fixture",
                config={"entrypoint": "fixed_trajectory_replay"},
            ),
        )
        for record in records:
            write_json(output / "records" / (record["id"] + ".json"), record)
        artifacts(output, suite, [selected[r["id"]] for r in records], "fixture")
    return {"status": "passed", "samples": len(records), "quality_status": "not_evaluated"}


async def run_online(args, suite, manifest, cases):
    from scripts.rag_eval.budget import Ledger, request_context
    from scripts.rag_eval.isolation import activate, load_profile
    from scripts.rag_eval.records import build_record

    profile = load_profile(args.profile_file)
    activate(profile, args.provider)
    # Only after explicit isolation validation may these modules import app/settings.
    from app.core.observation import Capture
    from app.core.redis_client import redis_manager
    from app.database.session import mysql_engine, pg_engine
    from scripts.rag_eval.judge import MODEL, PROMPT_VERSION, judge_case
    from scripts.rag_eval.runner import clients, effective_config, execute_case, seed

    config = effective_config(args.provider)
    config["judge"] = (
        {
            "model": MODEL,
            "prompt_version": PROMPT_VERSION,
            "temperature": 0,
            "cache": False,
            "system": __import__("scripts.rag_eval.judge", fromlist=["SYSTEM"]).SYSTEM,
            "thinking": "disabled",
            "max_tokens": 4096,
        }
        if args.judge == "same-model"
        else None
    )
    config["isolation"] = {
        k: str(v)
        for k, v in profile["env"].items()
        if k.endswith(("_HOST", "_PORT", "_DATABASE", "_DB"))
    }
    out = args.output
    ledger = None
    if args.provider == "real":
        if manifest["review"]["status"] != "approved":
            raise ValueError("Real execution requires human-approved annotations")
        if not args.budget_batch:
            raise ValueError("Real execution requires --budget-batch baseline or candidate")
        if not args.pricing_quote or not args.pricing_quote.is_file():
            raise ValueError(
                "Real execution requires a recently verified --pricing-quote; no call was made"
            )
        ledger_path = Path(__file__).resolve().parents[1] / "data/eval/budget.local.json"
        ledger = Ledger(
            ledger_path,
            read_json(args.pricing_quote),
            args.max_cost_cny,
            batch=args.budget_batch,
            run_id=str(out.resolve()),
        )
    if args.resume:
        existing = run_metadata(out)
        current = run_manifest(
            suite, manifest, [c.id for c in cases], provider=args.provider, config=config
        )
        current["quality_targets"] = read_targets(args)
        if existing.get("budget") != (
            {"path": str(ledger.path.resolve()), "batch": args.budget_batch} if ledger else None
        ):
            raise ValueError("Resume mismatch: shared budget")
        for key in (
            "suite_manifest_sha256",
            "cases_sha256",
            "provider",
            "config",
            "git",
            "quality_targets",
        ):
            if existing.get(key) != current.get(key):
                raise ValueError(f"Resume mismatch: {key}")
        if existing["case_ids"] != current["case_ids"]:
            if not args.extend or not set(existing["case_ids"]) < set(current["case_ids"]):
                raise ValueError("Changed cases require an explicit superset --extend")
            if {c.split for c in cases} != {
                next(c.split for c in load_suite(suite)[1] if c.id == existing["case_ids"][0])
            }:
                raise ValueError("Extend one split only; holdout requires its own frozen run")
            directory = out / "extensions"
            directory.mkdir(exist_ok=True)
            extension = {**existing, "case_ids": current["case_ids"]}
            write_json(
                directory / f"{len(list(directory.glob('*.json'))) + 1:04d}.json",
                {"previous_manifest_sha256": fingerprint(existing), "manifest": extension},
            )
    else:
        if args.budget_batch == "candidate" and not read_targets(args):
            raise ValueError("Candidate experiments require previously confirmed --quality-targets")
        if args.budget_batch == "candidate":
            target = read_targets(args)
            from scripts.rag_eval.dataset import digest

            if (
                not args.baseline_run
                or digest(args.baseline_run / "report.json") != target["baseline_report_sha256"]
            ):
                raise ValueError("Candidate targets must reference the exact --baseline-run report")
            baseline = read_json(args.baseline_run / "report.json")
            baseline_manifest = run_metadata(args.baseline_run)
            if (
                baseline.get("provider") != "real"
                or baseline.get("run_status") != "completed"
                or baseline.get("judge_status") != "complete"
                or baseline.get("human_review", {}).get("status") != "complete"
                or set(baseline_manifest["case_ids"])
                != {c.id for c in load_suite(suite)[1] if c.split == "tune"}
            ):
                raise ValueError("Targets require a complete real tune-30 baseline")
            if datetime.fromisoformat(target["confirmed_at"]) > datetime.now(UTC):
                raise ValueError("Quality targets cannot be confirmed in the future")
        out.mkdir(parents=True, exist_ok=False)
        (out / "records").mkdir()
        (out / "judgements").mkdir()
        frozen = run_manifest(
            suite, manifest, [c.id for c in cases], provider=args.provider, config=config
        )
        frozen["quality_targets"] = read_targets(args)
        frozen["budget"] = (
            {"path": str(ledger.path.resolve()), "batch": args.budget_batch} if ledger else None
        )
        frozen["holdout_exposure"] = (
            "selected_with_frozen_config"
            if any(c.split == "holdout" for c in cases)
            else "not_accessed"
        )
        write_json(out / "manifest.json", frozen)
    if ledger:
        with ledger.locked():
            ledger.persist()
    llm, embedding = clients(args.provider, ledger)
    stopped = None
    try:
        state = await seed(suite, manifest, cases, out, embedding)
        for case in cases:
            record = latest(out, "records", case.id)
            input_hash = fingerprint(
                {"case": case.model_dump(), "config": config, "sources": manifest["sources"]}
            )
            if (
                record
                and record.get("evaluation_input_sha256")
                and record["evaluation_input_sha256"] != input_hash
            ):
                raise ValueError("Recorded evaluation input changed; create a new experiment")
            if (
                record
                and args.provider == "real"
                and record.get("evaluation_input_sha256") != input_hash
            ):
                raise ValueError(
                    "Legacy records lack a verified input hash and cannot be reused for paid execution"
                )
            if record is None or (args.retry_failed and not reusable(record)):
                capture = Capture()
                try:
                    record = await asyncio.wait_for(
                        execute_case(case, state, capture, llm, embedding), timeout=300
                    )
                except Exception as exc:
                    case_config = state["cases"][case.id]
                    partial = build_record(
                        case.id,
                        "",
                        capture.events,
                        [
                            row
                            for row in state["indexed"]
                            if row["source"] in case_config["sources"]
                        ],
                        {int(k): v for k, v in state["source_map"].items()},
                    )
                    record = {
                        **partial,
                        "status": "timeout" if isinstance(exc, TimeoutError) else "runtime_error",
                        "done": False,
                        "errors": [{"code": type(exc).__name__}],
                        "observation_complete": False,
                    }
                record["evaluation_input_sha256"] = input_hash
                append(out, "records", case.id, record)
                print(json.dumps({"id": case.id, "status": record["status"]}), flush=True)
            if ledger and any(
                e["status"] in {"usage_exceeded_bound", "usage_invalid"}
                or (e["status"] == "budget_stopped" and e.get("batch") == args.budget_batch)
                for e in ledger.entries
            ):
                stopped = "budget_stopped"
                break
            previous_judge = latest(out, "judgements", case.id)
            stale_judge = previous_judge and previous_judge.get("record_sha256") != fingerprint(
                record
            )
            if args.judge == "same-model" and (
                previous_judge is None
                or stale_judge
                or (args.retry_failed and previous_judge["status"] != "ok")
            ):
                with request_context(case.id, "judge"):
                    judgment = await judge_case(llm, case, record)
                append(
                    out, "judgements", case.id, {**judgment, "record_sha256": fingerprint(record)}
                )
    except Exception as exc:
        stopped = type(exc).__name__
    finally:
        await llm.close()
        await embedding.close()
        await redis_manager.close()
        await mysql_engine.dispose()
        await pg_engine.dispose()
    report = artifacts(out, suite, cases, args.provider)
    if stopped:
        write_json(
            out / ("stop-" + str(len(list(out.glob("stop-*.json")))) + ".json"), {"status": stopped}
        )
    judge_incomplete = args.judge == "same-model" and any(
        i["judge"]["status"] != "ok" for i in report["items"]
    )
    if stopped or judge_incomplete or report["run_status"] != "completed":
        return 2
    return evaluation_exit(report, judge_required=args.judge == "same-model")


async def judge_existing(args, suite, manifest, cases):
    from scripts.rag_eval.budget import Ledger, request_context
    from scripts.rag_eval.isolation import activate, load_profile

    frozen = run_metadata(args.output)
    if frozen["provider"] != "real" or frozen["suite_manifest_sha256"] != __import__(
        "scripts.rag_eval.dataset", fromlist=["digest"]
    ).digest(suite_manifest_path(suite)):
        raise ValueError("Judge requires matching real-provider run")
    activate(load_profile(args.profile_file), "real")
    from scripts.rag_eval.judge import judge_case
    from scripts.rag_eval.runner import clients, effective_config

    current_config = effective_config("real")
    if any(current_config.get(k) != frozen["config"].get(k) for k in current_config):
        raise ValueError("Judge requires the original provider and execution configuration")
    if not frozen["config"].get("judge"):
        raise ValueError("Judge must have been declared before the experiment")
    from scripts.rag_eval.judge import MODEL, PROMPT_VERSION, SYSTEM

    if frozen["config"]["judge"] != {
        "model": MODEL,
        "prompt_version": PROMPT_VERSION,
        "temperature": 0,
        "cache": False,
        "system": SYSTEM,
        "thinking": "disabled",
        "max_tokens": 4096,
    }:
        raise ValueError("Judge contract changed; create a new experiment")

    budget = frozen.get("budget") or {}
    budget_path = Path(__file__).resolve().parents[1] / "data/eval/budget.local.json"
    if budget.get("path") != str(budget_path.resolve()) or not budget_path.is_file():
        raise ValueError("Existing run budget ledger is required to share the original cost cap")
    ledger = Ledger(
        budget_path,
        read_json(args.pricing_quote),
        args.max_cost_cny,
        batch=budget["batch"],
        run_id=str(args.output.resolve()),
    )
    llm, embedding = clients("real", ledger)
    try:
        for case in cases:
            prior = latest(args.output, "judgements", case.id)
            record = latest(args.output, "records", case.id)
            if (
                prior is None
                or (prior.get("record_sha256") and prior["record_sha256"] != fingerprint(record))
                or (args.retry_failed and prior["status"] != "ok")
            ):
                with request_context(case.id, "judge"):
                    judgment = await judge_case(llm, case, record or {})
                append(
                    args.output,
                    "judgements",
                    case.id,
                    {**judgment, "record_sha256": fingerprint(record)},
                )
    finally:
        await llm.close()
        await embedding.close()
    report = artifacts(args.output, suite, cases, "real")
    return 2 if any(i["judge"]["status"] != "ok" for i in report["items"]) else 0


def read_targets(args):
    path = getattr(args, "quality_targets", None)
    return validate_targets(read_json(path)) if path else None


def combine_runs(args, suite, manifest, cases):
    """Offline union of tune30 and holdout30; never mixes configurations."""
    import shutil

    from scripts.rag_eval.dataset import digest

    if len(args.run) != 2:
        raise ValueError("Combine requires exactly tune30 and holdout30 runs")
    runs = [run_metadata(path) for path in args.run]
    for frozen in runs:
        if frozen["suite_manifest_sha256"] != digest(suite_manifest_path(suite)):
            raise ValueError("Combine suite mismatch")
        if len(frozen["case_ids"]) != 30:
            raise ValueError("Each combined run must contain thirty cases")
    for key in ("config", "provider", "quality_targets", "git", "annotation_review", "budget"):
        if runs[0].get(key) != runs[1].get(key):
            # The ledger path and batch are identical for the candidate's two splits.
            raise ValueError(f"Combine frozen metadata mismatch: {key}")
    ids = [case_id for frozen in runs for case_id in frozen["case_ids"]]
    if len(set(ids)) != 60 or set(ids) != {c.id for c in cases}:
        raise ValueError("Combine must cover sixty distinct cases")
    if not any(r.get("holdout_exposure") == "selected_with_frozen_config" for r in runs):
        raise ValueError("Holdout exposure history is required")
    for directory, frozen in zip(args.run, runs, strict=True):
        report = artifacts(
            directory, suite, [c for c in cases if c.id in frozen["case_ids"]], frozen["provider"]
        )
        if report["run_status"] != "completed":
            raise ValueError("Cannot combine incomplete runs")
    args.output.mkdir(parents=True, exist_ok=False)
    for directory in args.run:
        for kind in ("records", "judgements", "attempts", "reviews"):
            if (directory / kind).exists():
                shutil.copytree(directory / kind, args.output / kind, dirs_exist_ok=True)
    frozen = {
        **runs[0],
        "case_ids": [c.id for c in cases],
        "holdout_exposure": "selected_with_frozen_config",
        "combined_from": [
            {
                "path": str(directory.resolve()),
                "manifest_sha256": fingerprint(run),
                "report_sha256": digest(directory / "report.json"),
            }
            for directory, run in zip(args.run, runs, strict=True)
        ],
    }
    write_json(args.output / "manifest.json", frozen)
    report = artifacts(args.output, suite, cases, frozen["provider"])
    print(
        json.dumps({"status": "combined", "cases": 60, "quality_status": report["quality_status"]})
    )
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("validate", "replay", "run", "judge", "report", "review", "annotation-pack"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--suite", type=Path, default=Path("data/eval/v1"))
        if name == "replay":
            cmd.add_argument("--output", type=Path)
        if name in {"run", "judge", "report", "review", "annotation-pack"}:
            cmd.add_argument("--output", type=Path, required=True)
        if name in {"run", "judge"}:
            cmd.add_argument("--profile", choices=["isolated"], default="isolated")
            cmd.add_argument(
                "--profile-file", type=Path, default=Path("data/eval/isolated.local.json")
            )
            cmd.add_argument("--pricing-quote", type=Path)
            cmd.add_argument("--max-cost-cny", type=float, default=5)
            cmd.add_argument("--retry-failed", action="store_true")
        if name in {"run", "report"}:
            cmd.add_argument("--quality-targets", type=Path)
        if name == "run":
            cmd.add_argument("--provider", choices=["fixture", "real"], required=True)
            cmd.add_argument("--split", choices=["tune", "holdout", "all"], default="tune")
            cmd.add_argument("--case-set")
            cmd.add_argument("--judge", choices=["none", "same-model"], default="none")
            cmd.add_argument("--resume", action="store_true")
            cmd.add_argument("--extend", action="store_true")
            cmd.add_argument("--holdout-ready", action="store_true")
            cmd.add_argument("--budget-batch", choices=["baseline", "candidate"])
            cmd.add_argument("--baseline-run", type=Path)
        if name == "review":
            cmd.add_argument("--case-id", required=True)
            cmd.add_argument("--reviewer", required=True)
            cmd.add_argument(
                "--verdict", choices=["acceptable", "issue", "uncertain"], required=True
            )
            cmd.add_argument("--reason", required=True)
            cmd.add_argument("--semantic-verdict", type=Path)
            cmd.add_argument("--evidence")
            cmd.add_argument("--disagreement-reason")
    cmp = sub.add_parser("compare")
    cmp.add_argument("--baseline", type=Path, required=True)
    cmp.add_argument("--candidate", type=Path, required=True)
    cmp.add_argument("--experiment", choices=["retrieval", "prompt"], default="retrieval")
    combined = sub.add_parser("combine")
    combined.add_argument("--suite", type=Path, default=Path("data/eval/v1"))
    combined.add_argument("--run", type=Path, action="append", required=True)
    combined.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "compare":
            result = compare(args.baseline, args.candidate, experiment=args.experiment)
            print(json.dumps(result, ensure_ascii=False))
            return 0 if result["status"] == "passed" else 1
        suite = args.suite.resolve()
        manifest, cases, _ = load_suite(suite)
        if args.command == "combine":
            return combine_runs(args, suite, manifest, cases)
        if args.command == "annotation-pack":
            from scripts.rag_eval.annotation import generate_pack

            print(json.dumps(generate_pack(suite, args.output), ensure_ascii=False))
            return 0
        if args.command == "validate":
            print(
                json.dumps(
                    {
                        "status": "passed",
                        "cases": len(cases),
                        "sources": len(manifest["sources"]),
                        "human_annotation_review": manifest["review"]["status"],
                    }
                )
            )
            return 0
        if args.command == "replay":
            print(json.dumps(replay(suite, manifest, cases, args.output)))
            return 0
        if args.command == "run":
            if (args.retry_failed or args.extend) and not args.resume:
                raise ValueError("--retry-failed and --extend require --resume")
            selected = select_cases(cases, manifest, args.split, args.case_set)
            if any(c.split == "holdout" for c in selected) and not args.holdout_ready:
                raise ValueError(
                    "Holdout execution requires --holdout-ready after the configuration has been frozen"
                )
            if args.provider == "fixture" and args.judge != "none":
                raise ValueError("Fixture provider cannot produce semantic Judge scores")
            return asyncio.run(run_online(args, suite, manifest, selected))
        frozen = run_metadata(args.output)
        from scripts.rag_eval.dataset import digest

        if frozen["suite_manifest_sha256"] != digest(suite_manifest_path(suite)):
            raise ValueError("Run and suite hashes differ")
        selected = [c for c in cases if c.id in frozen["case_ids"]]
        if len(selected) != len(frozen["case_ids"]):
            raise ValueError("Run contains duplicate or unknown cases")
        if args.command == "judge":
            if args.pricing_quote is None:
                raise ValueError("Judge requires an explicit verified pricing quote")
            return asyncio.run(judge_existing(args, suite, manifest, selected))
        if args.command == "review":
            if (
                args.case_id not in frozen["case_ids"]
                or not (args.output / "records" / (args.case_id + ".json")).is_file()
            ):
                raise ValueError("Review case must be part of a recorded run")
            target_dir = args.output / "reviews"
            target_dir.mkdir(exist_ok=True)
            revisions = [
                int(path.stem.split(".")[-1])
                for path in target_dir.glob(args.case_id + ".*.json")
                if path.stem.split(".")[-1].isdigit()
            ]
            revision = max(revisions, default=0) + 1
            review = {
                "case_id": args.case_id,
                "revision": revision,
                "reviewer": args.reviewer,
                "verdict": args.verdict,
                "reason": args.reason,
                "reviewed_at": datetime.now(UTC).isoformat(),
                "reviewer_supplied": True,
                "input_sha256": fingerprint(
                    {
                        "record": latest(args.output, "records", args.case_id),
                        "judge": latest(args.output, "judgements", args.case_id),
                    }
                ),
            }
            if args.semantic_verdict:
                from scripts.rag_eval.judge import parse_verdict

                semantic = read_json(args.semantic_verdict)
                case = next(c for c in selected if c.id == args.case_id)
                if (
                    parse_verdict(
                        json.dumps(semantic), case, latest(args.output, "records", case.id)
                    )["status"]
                    != "ok"
                    or not args.evidence
                    or not args.disagreement_reason
                ):
                    raise ValueError(
                        "Human semantic correction requires a valid verdict, evidence and disagreement reason"
                    )
                review.update(
                    semantic_judgement=semantic,
                    evidence=args.evidence,
                    disagreement_reason=args.disagreement_reason,
                )
            write_json(target_dir / f"{args.case_id}.{revision:02d}.json", review)
            report = artifacts(args.output, suite, selected, frozen["provider"])
            print(
                json.dumps(
                    {
                        "status": "review_recorded",
                        "review": review,
                        "human_review_status": report["quality_status"],
                    },
                    ensure_ascii=False,
                )
            )
            return 0
        report = artifacts(args.output, suite, selected, frozen["provider"], read_targets(args))
        if (
            args.command == "report"
            and frozen.get("config", {}).get("judge")
            and report["judge_status"] != "complete"
        ):
            return 2
        return evaluation_exit(report, judge_required=bool(frozen.get("config", {}).get("judge")))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(
            json.dumps(
                {"status": "configuration_or_incomplete", "error": str(exc)}, ensure_ascii=False
            )
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
