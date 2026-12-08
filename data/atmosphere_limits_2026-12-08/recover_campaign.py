"""Recover a stopped campaign into a fresh directory, preserving original bytes.

The operator must stop the source process before using --source-inactive; this
tool does not guess process identities. A before/after byte inventory detects
changes during the snapshot, but does not replace that operational condition.

prepare copies execution evidence and reserves missing attempt numbers with
explicit recovery records, without inventing a solver failure or completion.
assemble requires every task result and rebuilds derived artifacts in a fresh
directory using the unchanged runner, with numerical execution prohibited.
Unindexed result files require a separate audit and are never relabelled here.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from labs.concave.advanced import artifacts, study
from labs.concave.advanced.settings import Experiment
from labs.concave.advanced.validate_coupled import metrics
from research_tools.atmosphere_observations import read_json

RUNNER_PATH = Path(__file__).with_name("run_campaign.py")
SCHEMA = "keum.atmosphere-campaign-recovery.v1"
MISSING_ATTEMPT_SCHEMA = "keum.atmosphere-campaign-unfinalized-attempt.v1"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@lru_cache(maxsize=1)
def runner():
    spec = importlib.util.spec_from_file_location("keum_frozen_atmosphere_campaign", RUNNER_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def inventory(directory):
    files = {}
    for path in sorted(directory.rglob("*")):
        require(not path.is_symlink(), "Symbolic links are not allowed in a campaign snapshot: " + str(path))
        if path.is_dir():
            continue
        require(path.is_file(), "Unsupported non-file campaign entry: " + str(path))
        raw = path.read_bytes()
        files[path.relative_to(directory).as_posix()] = {
            "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}
    return files


def audit(source):
    """Verify indexed evidence; do not infer missing task records or timings."""
    before = inventory(source)
    plan, _ = read_json(source / "plan.json")
    runner().check(plan)
    tasks = plan.get("tasks")
    require(isinstance(tasks, dict) and bool(tasks), "Campaign tasks are missing")
    records, progress_attempts, present_attempts = {}, {}, {}
    for name, task in tasks.items():
        require(isinstance(name, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,127}", name)
                and task.get("id") == name, "Invalid task identifier")
        kind, parameters = task.get("kind"), task.get("parameters")
        require(kind in {"experiment", "components"} and isinstance(parameters, dict), "Invalid task contract")
        require(task.get("parameters_sha256") == study.canonical_sha256({"kind": kind, "parameters": parameters}),
                "Task parameter hash does not match the plan")
        if kind == "experiment":
            require(Experiment.from_dict(parameters).to_dict() == parameters, "Task parameters are not normalized")
        record_path, result_path = source / "records" / (name + ".json"), source / "results" / (name + ".json")
        if not record_path.exists():
            require(not result_path.exists(),
                    "Unindexed result requires an explicit recovery audit; no task completion or wall time will be invented: " + name)
            continue
        record, _ = read_json(record_path)
        require(record.get("task") == name and record.get("status") == "completed",
                "Task record is not a completed record for its declared task")
        require(record.get("source_binding_sha256") == plan["source_binding"]["sha256"], "Task source binding differs")
        require(record.get("result_path") == "results/" + name + ".json", "Unexpected task result path")
        require(result_path.is_file() and digest(result_path) == record.get("result_sha256"), "Task result bytes changed")
        require(record.get("bytes") == result_path.stat().st_size, "Task result size changed")
        elapsed = record.get("wall_seconds")
        require(not isinstance(elapsed, bool) and isinstance(elapsed, (int, float))
                and math.isfinite(elapsed) and elapsed >= 0, "Invalid recorded task wall time")
        require(type(record.get("attempt")) is int and 1 <= record["attempt"] <= 999, "Invalid task attempt number")
        result, _ = read_json(result_path)
        if kind == "experiment":
            artifacts.validate_experiment(result, expected_binding=plan["source_binding"], expected_parameters=parameters)
            require(study.canonical_sha256(record.get("metrics")) == study.canonical_sha256(metrics(result)),
                    "Task summary metrics differ from the stored result")
        else:
            artifacts.validate_components(result, expected_binding=plan["source_binding"])
            require(result.get("parameters") == parameters, "Component parameters differ from the plan")
        records[name] = record
    for relative in before:
        parts = Path(relative).parts
        if parts[0] in {"records", "results"} and relative.endswith(".json"):
            require(len(parts) == 2 and Path(relative).stem in tasks, "Unrecognized execution evidence: " + relative)
        if len(parts) == 1 and relative.startswith("attempt-") and relative.endswith(".json"):
            match = re.fullmatch(r"attempt-([0-9]{3})\.json", relative)
            require(match is not None and int(match.group(1)) > 0, "Invalid attempt filename")
            value, _ = read_json(source / relative)
            require(value.get("plan_sha256") == plan["plan_sha256"], "Attempt belongs to another campaign")
            # A recovery record deliberately leaves the unknown failures null.
            require(isinstance(value.get("failures"), dict) or (
                value.get("schema") == MISSING_ATTEMPT_SCHEMA and value.get("failures") is None
                and value.get("solver_failure_claimed") is False), "Invalid attempt history")
            present_attempts[int(match.group(1))] = relative
        if parts[0] == "progress" and relative.endswith(".jsonl"):
            require(len(parts) == 2, "Unexpected nested progress log")
            match = re.fullmatch(r"(.+)-attempt-([0-9]{3})\.jsonl", parts[1])
            require(match is not None and match.group(1) in tasks and int(match.group(2)) > 0,
                    "Invalid progress filename")
            progress_attempts.setdefault(int(match.group(2)), []).append(relative)
    observed_attempts = set(present_attempts) | set(progress_attempts) | {r["attempt"] for r in records.values()}
    highest = max(observed_attempts, default=0)
    require(before == inventory(source), "Source changed during audit; stop its process before recovery")
    return {"plan": plan, "records": records, "files": before,
            "present_attempts": present_attempts, "progress_attempts": progress_attempts,
            "highest_observed_attempt": highest,
            "missing_attempts": [n for n in range(1, highest + 1) if n not in present_attempts]}


def copy_new(source, destination, expected):
    raw = source.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == expected["sha256"] and len(raw) == expected["bytes"],
            "Source bytes changed before copying: " + str(source))
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("xb") as stream:
        stream.write(raw)
    require(digest(destination) == expected["sha256"], "Copied bytes failed verification")


def prepare(source, destination, *, source_inactive=False, require_complete=False):
    require(source_inactive, "Stop the source process first, then explicitly pass --source-inactive; no PID is inferred")
    source, destination = Path(source).resolve(), Path(destination).resolve()
    require(source.is_dir(), "Source campaign directory does not exist")
    require(destination.is_relative_to(ROOT / "build") and not destination.exists(), "Use a fresh output directory inside build/")
    require(not destination.is_relative_to(source) and not source.is_relative_to(destination),
            "Source and recovery output must not contain one another")
    checked = audit(source)
    plan, records, files = checked["plan"], checked["records"], checked["files"]
    if require_complete:
        require(set(records) == set(plan["tasks"]), "Assembly requires every indexed task; run missing tasks in a prepared directory first")
    destination.mkdir(parents=True)
    archive = destination / "recovery" / "original"
    active_files = []
    for relative, expected in files.items():
        copy_new(source / relative, archive / relative, expected)
        top = Path(relative).parts[0]
        if relative == "plan.json" or top in {"results", "records", "progress"} or re.fullmatch(r"attempt-[0-9]{3}\.json", relative):
            copy_new(archive / relative, destination / relative, expected)
            active_files.append(relative)
    require(files == inventory(source), "Source changed during snapshot; this incomplete output must not be used")
    recovery_records = {}
    for attempt in checked["missing_attempts"]:
        evidence = checked["progress_attempts"].get(attempt, []) + [
            "records/" + name + ".json" for name, record in records.items() if record["attempt"] == attempt]
        record = {
            "schema": MISSING_ATTEMPT_SCHEMA, "status": "recovery_record_for_missing_attempt_summary",
            "plan_sha256": plan["plan_sha256"], "attempt": attempt, "recorded_at_utc": now(),
            "finished_at_utc": None, "failures": None, "solver_failure_claimed": False,
            "completed_tasks": sorted(name for name, value in records.items() if value["attempt"] <= attempt),
            "source_evidence": {name: files[name] for name in sorted(evidence)},
            "reason": "Original final attempt summary is absent; cause and unrecorded task outcomes are unknown. This reserves numbering without inventing solver failures.",
        }
        filename = f"attempt-{attempt:03d}.json"
        study._write_new(destination / filename, record)
        recovery_records[filename] = digest(destination / filename)
    runner().check(plan)
    manifest = {
        "schema": SCHEMA, "status": "prepared", "created_at_utc": now(),
        "source_directory": str(source), "output_directory": str(destination),
        "source_declared_inactive_by_operator": True, "process_identity_inferred": False,
        "source_before_after_inventory_equal": True, "source_files": files,
        "source_inventory_sha256": study.canonical_sha256(files),
        "archive_directory": "recovery/original", "active_byte_copies": active_files,
        "recovery_attempt_records_sha256": recovery_records,
        "next_runner_attempt": checked["highest_observed_attempt"] + 1,
        "plan_sha256": plan["plan_sha256"], "plan_bytes_sha256": files["plan.json"]["sha256"],
        "frozen_runner_sha256": plan["runner_sha256"], "recovery_helper_sha256": digest(__file__),
        "indexed_completed_tasks": sorted(records), "pending_tasks": sorted(set(plan["tasks"]) - set(records)),
        "solver_executed": False, "original_bytes_modified": False,
        "scope": "All original bytes are archived; only execution evidence is copied to the clean work root. Partial derived outputs stay in the archive.",
    }
    manifest["manifest_sha256"] = study.canonical_sha256(manifest)
    study._write_new(destination / "recovery" / "manifest.json", manifest)
    return checked, manifest


@contextmanager
def prohibit_solver():
    def forbidden(*args, **kwargs):
        raise RuntimeError("Numerical execution is prohibited during recovery assembly")
    module = runner()
    old_runner, old_worker = module.run_experiment, study._execute_variant
    module.run_experiment = study._execute_variant = forbidden
    try:
        yield
    finally:
        module.run_experiment, study._execute_variant = old_runner, old_worker


def assemble(source, destination, *, source_inactive=False):
    checked, manifest = prepare(source, destination, source_inactive=source_inactive, require_complete=True)
    destination = Path(destination).resolve()
    try:
        with prohibit_solver():
            runner().assemble(destination, checked["plan"], checked["records"])
        require(checked["files"] == inventory(Path(source).resolve()), "Original source changed during postprocessing")
        outcome = {"schema": SCHEMA, "status": "assembled", "finished_at_utc": now(),
                   "snapshot_manifest_sha256": manifest["manifest_sha256"],
                   "completion_sha256": digest(destination / "completion.json"),
                   "solver_executed": False, "original_bytes_modified": False}
        study._write_new(destination / "recovery" / "postprocessing.json", outcome)
        return outcome
    except Exception as error:
        study._write_new(destination / "recovery" / "postprocessing-failure.json", {
            "schema": SCHEMA, "status": "postprocessing_failed", "at_utc": now(),
            "error": {"type": type(error).__name__, "message": str(error)},
            "original_bytes_modified": False,
            "scope": "Original evidence remains in place and in recovery/original; use another fresh directory for a new assembly attempt"})
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "assemble"))
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source-inactive", action="store_true", help="Operator confirms the source process has stopped")
    args = parser.parse_args(argv)
    try:
        if args.action == "prepare":
            _, outcome = prepare(args.source, args.output, source_inactive=args.source_inactive)
        else:
            outcome = assemble(args.source, args.output, source_inactive=args.source_inactive)
        print(json.dumps({key: outcome[key] for key in ("status", "solver_executed", "original_bytes_modified")}))
        return 0
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
        print("Campaign recovery rejected: " + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
