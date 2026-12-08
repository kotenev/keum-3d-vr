#!/usr/bin/env python3
"""Run one separately preregistered KEUM v11 paired block, or audit all six.

This ancillary harness imports the unchanged original driver from the frozen
candidate checkout. It never rewrites its constants, plan, source or auditor.
The original sixty-attempt same-host experiment remains a different experiment.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ORIGINAL_DRIVER_SHA = "b2cb8739385e9c08f91a8d50bab2871afdb344985f2f7acec0986b7e9c23d669"
ORIGINAL_PLAN_SHA = "ff22d0021277aab6f64e88d0b3dfd12eeedb6533c0226368d2e1cbf0c3b82c55"
BASELINE = "9cc4f8b27161720d45e0638bfa0546e776990767"
CANDIDATE = "2c006819d2adb93c87b1c84e4ff1c40c4566c1c9"
CANDIDATE_TREE = "3db73cfa386279a8bec07f582da6627d51cac0be"
FREEZE_SHA = "2bae15be649083a49bb3ea15e3c485c43479eeb5afe41e2d37391b0abb235383"
SCHEMA = "keum.selector-paired-block-plan.v2"
MANIFEST_PATHS = frozenset({
    "experiments/selector_v11_blocked/driver.py",
    "experiments/selector_v11_blocked/test_driver.py",
    "experiments/selector_v11_blocked/README.md",
    "experiments/selector_v11_blocked/plan.json",
    ".github/workflows/selector-v11-blocked.yml",
})


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def canonical(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def read(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, "Duplicate JSON key: " + key)
            result[key] = value
        return result
    return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=unique,
                      parse_constant=lambda value: (_ for _ in ()).throw(ValueError("Nonfinite JSON: " + value)))


def load_original(candidate):
    filename = candidate / "scripts/selector_v11_repeats.py"
    require(sha(filename) == ORIGINAL_DRIVER_SHA, "Unregistered original driver bytes")
    spec = importlib.util.spec_from_file_location("selector_v11_original_immutable_driver", filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    require(module.ROOT == candidate and module.PLAN_SHA256 == ORIGINAL_PLAN_SHA,
            "Original driver must come from the frozen candidate checkout")
    return module


def validate_plan(plan, original, d):
    d.validate_plan(original)
    require(plan.get("schema") == SCHEMA, "Unknown paired-block plan")
    require(plan.get("original_plan_replaced") is False and
            plan.get("equivalent_to_original_same_host_experiment") is False,
            "The paired-block experiment must not claim to replace the original experiment")
    binding = plan["original_plan"]
    require(binding["canonical_sha256"] == ORIGINAL_PLAN_SHA == d.protocol.canonical_sha(original),
            "Original plan identity changed")
    require(plan["source"]["baseline_commit"] == BASELINE and
            plan["source"]["candidate_commit"] == CANDIDATE and
            plan["source"]["candidate_tree"] == CANDIDATE_TREE and
            plan["source"]["selector_freeze_sha256"] == FREEZE_SHA,
            "Unregistered source or selector freeze")
    controls = plan["execution"]
    require(controls == {
        "blocks": 6, "attempts_per_block": 10, "max_parallel_blocks": 6,
        "runner_label": "ubuntu-latest", "job_timeout_minutes": 350,
        "driver_timeout_minutes": 320, "setup_timeout_minutes": 20,
        "evidence_reserve_minutes": 10,
        "driver_timeout_rule": "min_320_minutes_or_remaining_350_minute_job_minus_10_minute_evidence_reserve",
        "allowed_workflow_run_attempt": 1, "allowed_workflow_run_number": 1,
        "same_host_scope": "all_ten_attempts_within_each_block",
        "cross_block_chronology_required": False, "automatic_retries": 0,
        "resume_supported": False, "quality_failures": "retain_and_continue",
        "interruption_or_control_drift": "retain_and_stop_this_block_incomplete",
        "matrix_fail_fast": False,
    }, "Execution controls changed")
    require(len(plan["blocks"]) == 6 and [b["block"] for b in plan["blocks"]] == list(range(1, 7)),
            "All six paired blocks are required exactly once")
    for block in plan["blocks"]:
        expected = [s for s in original["schedule"] if s["repeat"] == block["block"]]
        require(block["schedule"] == expected and len(expected) == 10,
                "Within-block order, cohort or arm changed")
        require(Counter((s["suite"], s["arm"]) for s in expected) ==
                Counter((n, a) for n in original["suites"] for a in ("baseline", "candidate")),
                "A block must contain one complete pair for every original suite")
    require(plan.get("new_bilingual_holdout_evaluated") is False and
            plan.get("independent_human_validation") is False,
            "Unreviewed holdout or human validation must not be claimed")


def verify_manifest(root, manifest):
    require(manifest.get("schema") == "keum.selector-paired-block-harness-manifest.v2",
            "Unknown harness manifest")
    require(set(manifest["files_sha256"]) == MANIFEST_PATHS, "Incomplete harness manifest")
    for name, expected in manifest["files_sha256"].items():
        filename = root / name
        require(filename.resolve().is_relative_to(root.resolve()) and not filename.is_symlink(),
                "Unsafe harness path")
        require(sha(filename) == expected, "Preregistered harness bytes changed: " + name)


def github_identity(plan, env=None):
    env = os.environ if env is None else env
    require(env.get("GITHUB_ACTIONS") == "true", "Live paired-block execution requires GitHub Actions provenance")
    require(env.get("RUNNER_OS") == "Linux" and env.get("RUNNER_ARCH") == "X64",
            "The registered host class is Linux x64")
    require(env.get("GITHUB_RUN_ATTEMPT") == "1", "Workflow reruns are not registered attempts")
    require(env.get("GITHUB_RUN_NUMBER") == "1", "A replacement workflow run is not registered")
    require(env.get("GITHUB_EVENT_NAME") == "push" and
            env.get("GITHUB_REF") == "refs/heads/" + plan["orchestration_branch"],
            "This experiment runs only on its unique preregistered push branch")
    require(env.get("GITHUB_REPOSITORY") == "kotenev/keum-3d-vr" and
            env.get("GITHUB_WORKFLOW_REF") == "kotenev/keum-3d-vr/.github/workflows/selector-v11-blocked.yml@" +
            "refs/heads/" + plan["orchestration_branch"] and
            env.get("GITHUB_WORKFLOW_SHA") == env.get("GITHUB_SHA"),
            "Unexpected repository or workflow identity")
    require(re.fullmatch(r"[0-9]+", env.get("GITHUB_RUN_ID", "")) is not None and
            re.fullmatch(r"[0-9a-f]{40}", env.get("GITHUB_SHA", "")) is not None,
            "Missing workflow run/commit identity")
    names = ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_RUN_NUMBER", "GITHUB_SHA",
             "GITHUB_REF", "GITHUB_EVENT_NAME", "GITHUB_WORKFLOW_REF", "GITHUB_WORKFLOW_SHA",
             "GITHUB_REPOSITORY", "GITHUB_JOB", "RUNNER_NAME", "RUNNER_OS", "RUNNER_ARCH",
             "ImageOS", "ImageVersion", "ImageRelease")
    return {name: env.get(name) for name in names}


def series_registration(plan, manifest, harness, manifest_path, plan_path):
    """Called in the no-inference registration job before the six matrix jobs."""
    verify_manifest(harness, manifest)
    github = github_identity(plan)
    observed = subprocess.check_output(["git", "-C", str(harness), "rev-parse", "HEAD"], text=True).strip()
    require(observed == github["GITHUB_SHA"], "Registration checkout differs from the event SHA")
    from datetime import datetime, timezone
    return {"schema": "keum.selector-paired-block-series-registration.v2",
            "registered_at": datetime.now(timezone.utc).isoformat(),
            "plan_sha256": canonical(plan), "plan_file_sha256": sha(plan_path),
            "manifest_file_sha256": sha(manifest_path), "harness_files_sha256": manifest["files_sha256"],
            "orchestration_commit": observed,
            "orchestration_tree": subprocess.check_output(
                ["git", "-C", str(harness), "rev-parse", "HEAD^{tree}"], text=True).strip(),
            "github": github, "model_inference_performed": False,
            "original_same_host_experiment_fulfilled": False}


def check_series_registration(plan, manifest, series, manifest_path, plan_path, github):
    require(series["schema"] == "keum.selector-paired-block-series-registration.v2" and
            series["plan_sha256"] == canonical(plan) and
            series["plan_file_sha256"] == sha(plan_path) and
            series["manifest_file_sha256"] == sha(manifest_path) and
            series["harness_files_sha256"] == manifest["files_sha256"],
            "Shared preregistration binds different plan or harness bytes")
    require(series["model_inference_performed"] is False and
            series["orchestration_commit"] == github["GITHUB_SHA"], "Invalid shared preregistration provenance")
    for field in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_RUN_NUMBER", "GITHUB_SHA", "GITHUB_REF",
                  "GITHUB_EVENT_NAME", "GITHUB_WORKFLOW_REF", "GITHUB_WORKFLOW_SHA", "GITHUB_REPOSITORY"):
        require(series["github"][field] == github[field], "Shared registration comes from a different workflow run")


def make_outer_budget(plan, job_started, observed):
    """Keep an explicit evidence reserve inside the existing hosted-job limit."""
    require(type(job_started) in {int, float} and type(observed) in {int, float} and
            0 < job_started <= observed, "Invalid job start or budget timestamp")
    controls = plan["execution"]
    seconds = min(controls["driver_timeout_minutes"] * 60,
                  int(job_started + controls["job_timeout_minutes"] * 60 - observed -
                      controls["evidence_reserve_minutes"] * 60))
    require(seconds > 0, "No registered execution budget remains after reserving evidence time")
    return {"schema": "keum.selector-paired-block-outer-budget.v2", "job_started_unix": job_started,
            "observed_unix": observed, "driver_timeout_seconds": seconds,
            "driver_soft_deadline_unix": observed + seconds,
            "evidence_reserve_minutes": controls["evidence_reserve_minutes"],
            "original_per_suite_budgets_changed": False}


def verify_outer_budget(plan, budget):
    require(budget == make_outer_budget(plan, budget["job_started_unix"], budget["observed_unix"]),
            "Outer budget changed or does not preserve the registered evidence reserve")


def verify_sources(args, plan, original, d):
    require(d.git(args.baseline, "rev-parse", "HEAD") == BASELINE, "Baseline commit changed")
    require(not d.git(args.baseline, "status", "--porcelain", "--untracked-files=normal"),
            "Baseline checkout is not clean")
    require(d.git(args.candidate, "rev-parse", "HEAD") == plan["source"]["candidate_commit"],
            "Candidate commit changed")
    require(d.git(args.candidate, "rev-parse", "HEAD^{tree}") == CANDIDATE_TREE,
            "Candidate source tree changed")
    require(not d.git(args.candidate, "status", "--porcelain", "--untracked-files=normal"),
            "Candidate checkout is not clean")
    require(sha(args.plan) == plan["original_plan"]["file_sha256"], "Original plan file bytes changed")
    d.verify_frozen_files(args.candidate, d.read(args.candidate / d.FREEZE))
    for arm in ("baseline", "candidate"):
        d.verify_arm(getattr(args, arm), original, arm)


def host_observation(d):
    cpu = Path("/proc/cpuinfo")
    memory = Path("/proc/meminfo")
    return {"fingerprint": d.host_fingerprint(), "platform": platform.platform(),
            "cpu_count": os.cpu_count(), "cpuinfo": cpu.read_text() if cpu.is_file() else None,
            "meminfo": memory.read_text() if memory.is_file() else None,
            "disk": dict(zip(("total", "used", "free"), shutil.disk_usage(HERE)))}


def register(args, plan, manifest, original_registration, d):
    github = github_identity(plan) if args.execute or args.require_github else None
    if github:
        require(d.git(args.harness, "rev-parse", "HEAD") == github["GITHUB_SHA"],
                "Orchestration checkout differs from the workflow commit")
    series = None
    if args.execute:
        require(args.series_registration is not None, "Live execution requires the completed shared registration job")
        series = read(args.series_registration)
        check_series_registration(plan, manifest, series, args.manifest, args.block_plan, github)
        require(d.git(args.harness, "rev-parse", "HEAD^{tree}") == series["orchestration_tree"],
                "Orchestration checkout tree differs from the shared preregistration")
        require(args.outer_budget is not None, "Live execution requires a retained outer budget")
        verify_outer_budget(plan, read(args.outer_budget))
    return {"schema": "keum.selector-paired-block-registration.v2", "registered_at": d.now(),
            "plan_sha256": canonical(plan), "plan_file_sha256": sha(args.block_plan),
            "manifest_file_sha256": sha(args.manifest), "harness_files_sha256": manifest["files_sha256"],
            "original_driver_registration_sha256": canonical(original_registration),
            "series_registration_sha256": canonical(series) if series else None,
            "outer_budget_file_sha256": sha(args.outer_budget) if args.outer_budget is not None else None,
            "original_plan_sha256": ORIGINAL_PLAN_SHA, "block": args.block,
            "github": github, "host": host_observation(d), "model_inference_performed": False,
            "original_same_host_experiment_fulfilled": False}


def check_registration(args, plan, manifest, original, original_registration, registration, d):
    require(sha(args.block_plan) == registration["plan_file_sha256"] and
            canonical(read(args.block_plan)) == registration["plan_sha256"], "Paired-block plan changed")
    require(sha(args.manifest) == registration["manifest_file_sha256"], "Harness manifest changed")
    verify_manifest(args.harness, manifest)
    require(canonical(original_registration) == registration["original_driver_registration_sha256"],
            "Original driver registration changed")
    d.check_registration(args, original, original_registration)
    verify_sources(args, plan, original, d)
    require(d.host_fingerprint() == registration["host"]["fingerprint"], "Host changed within the paired block")
    if registration["github"]:
        require(github_identity(plan) == registration["github"], "Workflow identity changed")
    if registration["series_registration_sha256"] is not None:
        series = read(args.series_registration)
        require(canonical(series) == registration["series_registration_sha256"], "Shared preregistration changed")
        check_series_registration(plan, manifest, series, args.manifest, args.block_plan, registration["github"])
        require(d.protocol.timestamp(plan["created_at"]) <= d.protocol.timestamp(series["registered_at"]) <=
                d.protocol.timestamp(registration["registered_at"]), "Preregistration timestamps are out of order")
    if registration["outer_budget_file_sha256"] is not None:
        require(sha(args.outer_budget) == registration["outer_budget_file_sha256"], "Registered outer budget changed")
        budget = read(args.outer_budget)
        verify_outer_budget(plan, budget)
        require(time.time() <= budget["driver_soft_deadline_unix"], "Registered outer execution budget exhausted")


def new_ledger(plan, block):
    return {"schema": "keum.selector-paired-block-ledger.v2", "plan_sha256": canonical(plan),
            "block": block["block"], "original_same_host_experiment_fulfilled": False,
            "attempts": [{**slot, "status": None, "started_at": None, "finished_at": None,
                          "failure_reason": None, "report": None, "host_fingerprint": None}
                         for slot in block["schedule"]]}


def run_block(plan, block, output, execute, d):
    """Keep every start, result and missing slot; failures are never retried."""
    ledger = new_ledger(plan, block)
    d.write_new(output / "block-ledger.json", ledger)
    interrupted = False
    for position, slot in enumerate(block["schedule"]):
        directory = output / "attempts" / slot["run_id"]
        directory.mkdir(parents=True)
        start = {**slot, "started_at": d.now()}
        d.write_new(directory / "attempt-start.json", start)
        ledger["attempts"][position].update(status="running", started_at=start["started_at"])
        d.atomic_json(output / "block-ledger.json", ledger)
        d.atomic_json(output / "block-journal.json", {"active_run_id": slot["run_id"],
                      "completed_slots": position, "ledger_sha256": canonical(ledger)})
        row, interrupted = execute(slot, directory)
        d.write_new(directory / "attempt.json", row)
        ledger["attempts"][position] = row
        d.atomic_json(output / "block-ledger.json", ledger)
        d.atomic_json(output / "block-journal.json", {"active_run_id": None,
                      "completed_slots": position + 1, "interrupted": interrupted,
                      "ledger_sha256": canonical(ledger)})
        print(json.dumps({"run_id": row["run_id"], "status": row["status"],
                          "failure_reason": row.get("failure_reason"), "outcome": row.get("outcome"),
                          "completed_slots": position + 1}), flush=True)
        if interrupted:
            break
    return ledger, interrupted


def execute_attempt(args, plan, manifest, original, original_registration, registration, slot, directory, output, d):
    row = None
    try:
        check_registration(args, plan, manifest, original, original_registration, registration, d)
        row, interrupted = d.perform_attempt(args, original, original_registration, slot, directory,
                                             output, registration["host"]["fingerprint"])
        check_registration(args, plan, manifest, original, original_registration, registration, d)
        return row, interrupted or row["status"] == "failed"
    except BaseException as exc:
        if row is None:
            row = {**slot, "started_at": read(directory / "attempt-start.json")["started_at"],
                   "report": None, "host_fingerprint": registration["host"]["fingerprint"]}
        row.update(status="failed", finished_at=d.now(), failure_reason=type(exc).__name__ + ": " + str(exc))
        with (directory / "evaluation.log").open("a", encoding="utf-8") as log:
            log.write("\nPaired-block execution stopped: " + row["failure_reason"] + "\n")
        row["log"] = d.bind(directory / "evaluation.log", output)
        row["supplemental_files_sha256"] = d.attempt_files(directory)
        return row, True


def bound(root, spec, d):
    require(isinstance(spec, dict) and set(spec) == {"path", "sha256"}, "Missing artifact hash binding")
    path = d.protocol.safe_path(root, spec["path"])
    require(sha(path) == spec["sha256"], "Evidence artifact bytes changed")
    return path


def audit_block(plan, original, root, d):
    """Validate complete block evidence under its own host and schedule rules."""
    validate_plan(plan, original, d)
    ledger = read(root / "block-ledger.json")
    reg = read(root / "block-registration.json")
    orig_reg = read(root / "driver-registration.json")
    series = read(root / "series-registration.json")
    retained_plan = read(root / "registered-block-plan.json")
    manifest = read(root / "harness-manifest.json")
    budget = read(root / "outer-budget.json")
    verify_outer_budget(plan, budget)
    require(sha(root / "outer-budget.json") == reg["outer_budget_file_sha256"], "Retained outer budget binding differs")
    require(manifest == read(HERE / "manifest.json"), "Retained harness differs from the preregistered auditor")
    require(ledger["schema"] == "keum.selector-paired-block-ledger.v2" and
            ledger["plan_sha256"] == reg["plan_sha256"] == canonical(plan), "Block plan binding differs")
    require(canonical(orig_reg) == reg["original_driver_registration_sha256"], "Original driver binding differs")
    require(orig_reg["plan_sha256"] == ORIGINAL_PLAN_SHA and
            orig_reg["selector_freeze_sha256"] == FREEZE_SHA and
            orig_reg["observed_checkout_refs"] == {"baseline": BASELINE, "candidate": CANDIDATE},
            "Original driver registration binds different source revisions")
    require(canonical(series) == reg["series_registration_sha256"] and retained_plan == plan,
            "Shared preregistration or retained plan binding differs")
    check_series_registration(plan, manifest, series, root / "harness-manifest.json",
                              root / "registered-block-plan.json", reg["github"])
    require(ledger["block"] == reg["block"] and 1 <= ledger["block"] <= 6, "Block identity differs")
    require(reg["original_same_host_experiment_fulfilled"] is False, "Wrong experiment completion claim")
    block = plan["blocks"][ledger["block"] - 1]
    slots, attempts = block["schedule"], ledger["attempts"]
    require(len(attempts) == 10 and [r["run_id"] for r in attempts] == [s["run_id"] for s in slots],
            "All ten planned attempts, including failures, are required once and in order")
    previous = d.protocol.timestamp(reg["registered_at"])
    require(d.protocol.timestamp(plan["created_at"]) <= d.protocol.timestamp(series["registered_at"]) <= previous,
            "Registration predates the paired-block plan or the shared registration job")
    host = reg["host"]["fingerprint"]
    require(isinstance(host, str) and re.fullmatch(r"[0-9a-f]{64}", host), "Missing host fingerprint")
    results, connection, container_id = [], None, None
    for slot, row in zip(slots, attempts):
        require(all(row.get(k) == v for k, v in slot.items()), "Attempt identity changed")
        require(row["status"] in {"completed", "failed"}, "Incomplete block cannot pass the audit")
        start, end = d.protocol.timestamp(row["started_at"]), d.protocol.timestamp(row["finished_at"])
        require(previous <= start <= end, "Within-block execution order or time changed")
        previous = end
        require(row["host_fingerprint"] == host, "Host changed within a paired block")
        directory = d.protocol.safe_path(root, "attempts/" + slot["run_id"])
        require(read(directory / "attempt.json") == row, "Immutable attempt differs from ledger")
        require(d.attempt_files(directory) == row["supplemental_files_sha256"], "Supplemental evidence changed")
        began = read(directory / "attempt-start.json")
        require(all(began.get(k) == row.get(k) for k in (*slot, "started_at")), "Attempt start binding differs")
        bound(root, row["log"], d)
        suite = original["suites"][slot["suite"]]
        if row["status"] == "failed":
            require(isinstance(row.get("failure_reason"), str) and row["failure_reason"].strip(),
                    "Failed attempt needs a retained failure reason")
        if row.get("report") is None:
            require(row["status"] == "failed", "Completed attempt has no report")
            results.append({**slot, "status": "failed", "case_count": len(suite["cases"]),
                            "raw_eligible_cases": sum(bool(r["visible_ids"]) for r in suite["cases"]),
                            "raw_completed": 0, "raw_exact": 0, "pipeline_exact": 0, "gates_passed": False,
                            "sensitivity_excluding_ambiguous_040": sensitivity_counts(suite["cases"], None, d)})
            continue
        runtime = d.audit_ollama_runtime_evidence(d.protocol.safe_path(root, row["runtime_directory"]),
                                                 expected_image=original["runtime_image"])
        require(runtime["files_sha256"] == row["runtime_files_sha256"], "Runtime evidence binding differs")
        metadata = read(bound(root, row["model_metadata"], d))
        require(d.audit_model(metadata, suite["model_identity"]["name"],
                              suite["model_identity"]["digest"])["current"], "Observed model digest differs")
        report = read(bound(root, row["report"], d))
        require(start <= d.protocol.timestamp(report["generated_at"]) <= end, "Report outside its attempt")
        require(report["model_identity"].get("metadata_sha256") == canonical(metadata) and
                report["model_metadata_file_sha256"] == row["model_metadata"]["sha256"],
                "Report metadata binding differs")
        counts = d.protocol.validate_run_report(report, suite, slot["arm"])
        if row["status"] == "completed":
            after = d.audit_ollama_runtime_evidence(directory / "runtime-after", original["runtime_image"])
            require(runtime["audit"]["version"] == after["audit"]["version"], "Runtime version changed")
            left = read(directory / "runtime/runtime-container.json")[0]
            right = read(directory / "runtime-after/runtime-container.json")[0]
            require(left["Id"] == right["Id"] and left["Image"] == right["Image"], "Container changed within attempt")
            container_id = container_id or left["Id"]
            require(left["Id"] == container_id, "Container replaced inside the paired block")
            for name in ("runtime", "runtime-after"):
                observed = read(directory / name / "docker-connection.json")
                require(observed["host"].startswith("unix://") and observed["endpoint"] == orig_reg["endpoint"],
                        "Unregistered local Docker/API connection")
                connection = connection or observed
                require(connection == observed, "Docker connection changed within the paired block")
                d.check_port_binding(read(directory / name / "runtime-container.json")[0], observed["endpoint"])
                require(d.audit_model(read(directory / name / "observed-model-metadata.json"),
                        suite["model_identity"]["name"], suite["model_identity"]["digest"])["current"],
                        "Post-attempt model identity changed")
            require(read(directory / "warmup-request.json") == orig_reg["warmup"]["payload"], "Warmup payload changed")
            warmup = read(directory / "warmup-response.json")
            require(warmup.get("done") is True and not warmup.get("error"), "Incomplete warmup")
            original_dir = Path(orig_reg["original_output_directory"]) / "attempts" / slot["run_id"]
            command = d.evaluation_command(orig_reg["python"]["executable"],
                       Path(orig_reg["source_directories"][slot["arm"]]), slot["suite"], suite,
                       original_dir / "live.json", original_dir / "runtime/observed-model-metadata.json")
            require(read(directory / "evaluation-command.json") == command, "Evaluator command changed")
        results.append({**slot, "status": row["status"], **counts,
                        "raw_eligible_cases": sum(bool(r["visible_ids"]) for r in suite["cases"]),
                        "sensitivity_excluding_ambiguous_040": sensitivity_counts(suite["cases"], report, d)})
    return {"schema": "keum.selector-paired-block-audit.v2", "status": "complete_block_audited",
            "plan_sha256": canonical(plan), "block": block["block"], "host_fingerprint": host,
            "github": reg["github"], "attempts": results, **summarize(results),
            "policy_replay_verified": False, "original_same_host_experiment_fulfilled": False,
            "independent_human_validation": False, "new_bilingual_holdout_evaluated": False}


def sensitivity_counts(cases, report, d):
    """Preregistered descriptive sensitivity only; primary gold/gates stay intact."""
    excluded = "isolated-20261206-040"
    kept = [row for row in cases if row["id"] != excluded]
    exact = None
    if report is not None:
        exact = sum(d.protocol._case_counts(row)["pipeline_exact"] for row in report["cases"] if row["id"] != excluded)
    return {"case_count": len(kept), "pipeline_exact": exact, "complete_report_available": report is not None,
            "excluded_case_id": excluded, "acceptance_gates_applied": False}


def summarize(results):
    totals = {}
    for arm in ("baseline", "candidate"):
        rows = [r for r in results if r["arm"] == arm]
        complete_rows = [r for r in rows if r["status"] == "completed"]
        totals[arm] = {key: sum(row.get(key, 0) for row in rows) for key in ("case_count", "raw_eligible_cases")}
        totals[arm].update({key: sum(row.get(key, 0) for row in complete_rows)
                           for key in ("raw_completed", "raw_exact", "pipeline_exact")})
        primary_complete = bool(rows) and len(complete_rows) == len(rows)
        totals[arm].update(attempts=len(rows), failed_attempts=sum(r["status"] == "failed" for r in rows),
                           all_validated_reports_present=primary_complete,
                           count_scope="validated_completed_attempts_only_failed_slots_remain_in_scheduled_denominators",
                           all_original_gates_passed=bool(rows) and all(
                               r["gates_passed"] and r["status"] == "completed" for r in rows))
        totals[arm]["raw_exact_rate_on_completed"] = (totals[arm]["raw_exact"] / totals[arm]["raw_completed"]
                                                      if totals[arm]["raw_completed"] else None)
        totals[arm]["conservative_raw_exact_rate_on_scheduled_eligible"] = (totals[arm]["raw_exact"] / totals[arm]["raw_eligible_cases"]
                                                                            if totals[arm]["raw_eligible_cases"] else None)
        totals[arm]["conservative_pipeline_exact_rate_on_scheduled"] = totals[arm]["pipeline_exact"] / totals[arm]["case_count"] if rows else None
        totals[arm]["pipeline_exact_rate"] = totals[arm]["pipeline_exact"] / totals[arm]["case_count"] if primary_complete else None
        secondary_rows = [r["sensitivity_excluding_ambiguous_040"] for r in rows]
        complete = bool(rows) and all(s["complete_report_available"] and r["status"] == "completed"
                                     for r, s in zip(rows, secondary_rows))
        observed_exact = sum(s["pipeline_exact"] or 0 for s in secondary_rows)
        secondary = {"case_count": sum(s["case_count"] for s in secondary_rows),
                     "pipeline_exact": observed_exact if complete else None,
                     "observed_pipeline_exact": observed_exact, "complete": complete,
                     "missing_report_attempts": sum(not s["complete_report_available"] for s in secondary_rows),
                     "acceptance_gates_applied": False}
        secondary["pipeline_exact_rate"] = secondary["pipeline_exact"] / secondary["case_count"] if complete else None
        totals[arm]["sensitivity_excluding_ambiguous_040"] = secondary
    pairs = []
    for repeat, suite in sorted({(r["repeat"], r["suite"]) for r in results}):
        rows = {r["arm"]: r for r in results if r["repeat"] == repeat and r["suite"] == suite}
        require(set(rows) == {"baseline", "candidate"}, "A complete paired contrast requires both arms")
        left, right = rows["candidate"]["sensitivity_excluding_ambiguous_040"], rows["baseline"]["sensitivity_excluding_ambiguous_040"]
        secondary_complete = all(r["status"] == "completed" for r in rows.values()) and all(
            r["complete_report_available"] for r in (left, right))
        primary_complete = all(r["status"] == "completed" for r in rows.values())
        pairs.append({"block": repeat, "suite": suite,
                      "primary_comparison_complete": primary_complete,
                      "pipeline_exact_delta": rows["candidate"]["pipeline_exact"] - rows["baseline"]["pipeline_exact"] if primary_complete else None,
                      "raw_exact_delta": rows["candidate"]["raw_exact"] - rows["baseline"]["raw_exact"] if primary_complete else None,
                      "secondary_pipeline_exact_delta": left["pipeline_exact"] - right["pipeline_exact"] if secondary_complete else None,
                      "raw_denominators_equal": rows["candidate"]["raw_completed"] == rows["baseline"]["raw_completed"]})
    return {"totals": totals, "paired_deltas": pairs,
            "primary_comparisons_complete": bool(pairs) and all(r["primary_comparison_complete"] for r in pairs)}


def aggregate(plan, original, directories, d):
    require(len(directories) == 6 and len({p.resolve() for p in directories}) == 6,
            "Six distinct complete block evidence directories are required")
    audits = [audit_block(plan, original, p, d) for p in directories]
    audits.sort(key=lambda a: a["block"])
    require([a["block"] for a in audits] == list(range(1, 7)), "Missing or duplicated paired block")
    identities = [a["github"] for a in audits]
    require(all(i is not None for i in identities), "Aggregate requires actual GitHub run evidence")
    for field in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_RUN_NUMBER", "GITHUB_SHA", "GITHUB_REF"):
        require(len({i[field] for i in identities}) == 1, "Blocks came from different workflow runs")
    require(identities[0]["GITHUB_RUN_ATTEMPT"] == "1" and identities[0]["GITHUB_RUN_NUMBER"] == "1",
            "Workflow retry or replacement is not a registered experiment")
    results = [r for a in audits for r in a["attempts"]]
    require([r["run_id"] for r in results] == [r["run_id"] for r in original["schedule"]],
            "Aggregate omitted or duplicated registered attempts")
    block_deltas = [{"block": a["block"], "primary_comparison_complete": a["primary_comparisons_complete"],
                     "pipeline_exact_delta": (a["totals"]["candidate"]["pipeline_exact"] - a["totals"]["baseline"]["pipeline_exact"]
                                              if a["primary_comparisons_complete"] else None),
                     "raw_exact_delta": (a["totals"]["candidate"]["raw_exact"] - a["totals"]["baseline"]["raw_exact"]
                                         if a["primary_comparisons_complete"] else None)}
                    for a in audits]
    for row, audit in zip(block_deltas, audits):
        left = audit["totals"]["candidate"]["sensitivity_excluding_ambiguous_040"]
        right = audit["totals"]["baseline"]["sensitivity_excluding_ambiguous_040"]
        complete = left["complete"] and right["complete"]
        row["secondary_pipeline_exact_delta"] = left["pipeline_exact"] - right["pipeline_exact"] if complete else None
        row["secondary_pipeline_rate_delta"] = left["pipeline_exact_rate"] - right["pipeline_exact_rate"] if complete else None
    primary_complete = all(r["primary_comparison_complete"] for r in block_deltas)
    description = {key: {"complete_six_blocks": primary_complete,
                         "mean": sum(r[key] for r in block_deltas) / 6 if primary_complete else None,
                         "min": min(r[key] for r in block_deltas) if primary_complete else None,
                         "max": max(r[key] for r in block_deltas) if primary_complete else None}
                   for key in ("pipeline_exact_delta", "raw_exact_delta")}
    secondary_complete = all(r["secondary_pipeline_exact_delta"] is not None for r in block_deltas)
    description["secondary_pipeline_exact_delta"] = {
        "complete_six_blocks": secondary_complete,
        **({"mean": sum(r["secondary_pipeline_exact_delta"] for r in block_deltas) / 6,
            "min": min(r["secondary_pipeline_exact_delta"] for r in block_deltas),
            "max": max(r["secondary_pipeline_exact_delta"] for r in block_deltas)} if secondary_complete
           else {"mean": None, "min": None, "max": None})}
    return {"schema": "keum.selector-paired-block-series-audit.v2",
            "status": "complete_six_blocks_audited" if primary_complete else "complete_slots_audited_with_incomplete_comparisons",
            "plan_sha256": canonical(plan), "blocks": audits, "attempts": results, **summarize(results),
            "block_deltas": block_deltas, "descriptive_block_delta_summary": description,
            "significance_testing_performed": False,
            "different_hosts_between_blocks_permitted": True, "global_chronology_claimed": False,
            "original_same_host_experiment_fulfilled": False, "policy_replay_verified": False,
            "new_bilingual_holdout_evaluated": False, "independent_human_validation": False,
            "hidden_attempts_excluded": "operator_retention_attestation_not_authenticated"}


def series_inventory(plan, directories):
    """Record expected/missing slots even when a VM never uploaded its artifact."""
    require(len(directories) == 6 and len({p.resolve() for p in directories}) == 6,
            "Inventory requires six distinct expected block locations in block order")
    blocks, complete = [], True
    for expected, root in zip(plan["blocks"], directories):
        path = root / "block-ledger.json"
        ledger, problem = None, None
        if path.is_file():
            try:
                ledger = read(path)
                require(ledger["block"] == expected["block"] and ledger["plan_sha256"] == canonical(plan),
                        "Evidence directory has the wrong block or plan")
                require([r["run_id"] for r in ledger["attempts"]] == [r["run_id"] for r in expected["schedule"]],
                        "Evidence ledger omits, duplicates or reorders slots")
            except (OSError, ValueError, KeyError, TypeError) as exc:
                problem = type(exc).__name__ + ": " + str(exc)
                ledger = None
        rows = ledger["attempts"] if ledger else [{**s, "status": None} for s in expected["schedule"]]
        missing = [r["run_id"] for r in rows if r.get("status") not in {"completed", "failed"}]
        complete = complete and not missing and problem is None
        blocks.append({"block": expected["block"], "evidence_directory": str(root),
                       "ledger_present": path.is_file(), "ledger_sha256": sha(path) if path.is_file() else None,
                       "validation_error": problem, "missing_or_unfinished_slots": missing,
                       "observed_slot_statuses": [{"run_id": r["run_id"], "status": r.get("status")} for r in rows]})
    return {"schema": "keum.selector-paired-block-series-inventory.v2",
            "status": "all_registered_slots_observed_pending_audit" if complete else "incomplete_series",
            "plan_sha256": canonical(plan), "all_registered_slots_observed": complete,
            "blocks": blocks, "policy_replay_verified": False,
            "original_same_host_experiment_fulfilled": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--harness", type=Path, default=HERE.parents[1])
    parser.add_argument("--block-plan", type=Path, default=HERE / "plan.json")
    parser.add_argument("--manifest", type=Path, default=HERE / "manifest.json")
    parser.add_argument("--series-registration", type=Path)
    parser.add_argument("--outer-budget", type=Path)
    parser.add_argument("--block", type=int, choices=range(1, 7))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--docker", default="docker")
    parser.add_argument("--container", default="keum-selector-v11-block-ollama")
    parser.add_argument("--endpoint", default="http://127.0.0.1:11434")
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--require-github", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--execute", action="store_true")
    mode.add_argument("--preflight-only", action="store_true")
    mode.add_argument("--audit-blocks", type=Path, nargs=6)
    args = parser.parse_args(argv)
    output, d, old_term = None, None, None
    try:
        for name in ("baseline", "candidate", "harness", "block_plan", "manifest"):
            setattr(args, name, getattr(args, name).resolve())
        args.python = str(Path(shutil.which(args.python) or args.python).resolve())
        d = load_original(args.candidate)
        args.endpoint = d.endpoint_origin(args.endpoint)
        plan, manifest = read(args.block_plan), read(args.manifest)
        args.plan = args.candidate / plan["original_plan"]["path"]
        original = d.read(args.plan)
        validate_plan(plan, original, d)
        verify_manifest(args.harness, manifest)
        verify_sources(args, plan, original, d)
        output = d.reserve_output(args.out, (args.baseline, args.candidate, args.harness))
        if args.audit_blocks:
            directories = [p.resolve() for p in args.audit_blocks]
            inventory = series_inventory(plan, directories)
            d.write_new(output / "series-inventory.json", inventory)
            if not inventory["all_registered_slots_observed"]:
                d.write_artifact_manifest(output)
                print(json.dumps(inventory))
                return 2
            result = aggregate(plan, original, directories, d)
            d.write_new(output / "series-audit.json", result)
            d.write_artifact_manifest(output)
            print(json.dumps({"status": result["status"], "totals": result["totals"]}))
            return 0 if all(a["all_original_gates_passed"] for a in result["totals"].values()) else 1
        require(args.block is not None, "Select exactly one complete paired block")
        d.write_new(output / "registered-block-plan.json", args.block_plan.read_bytes())
        d.write_new(output / "harness-manifest.json", args.manifest.read_bytes())
        d.source_preflight(args, original, output)
        orig_reg = d.registration(args, original)
        d.write_new(output / "driver-registration.json", orig_reg)
        registration = register(args, plan, manifest, orig_reg, d)
        d.write_new(output / "block-registration.json", registration)
        if args.series_registration is not None:
            d.write_new(output / "series-registration.json", args.series_registration.read_bytes())
        if args.outer_budget is not None:
            d.write_new(output / "outer-budget.json", args.outer_budget.read_bytes())
        check_registration(args, plan, manifest, original, orig_reg, registration, d)
        if not args.execute:
            status = {"status": "paired_block_preflight_complete", "block": args.block,
                      "attempts_started": 0, "model_inference_performed": False, "runtime_checked": False}
        else:
            d.capture_runtime(args, original, output / "runtime-preflight")
            check_registration(args, plan, manifest, original, orig_reg, registration, d)
            d.write_new(output / "execution-start.json", {"started_at": d.now(),
                        "block_registration_sha256": canonical(registration)})
            old_term = signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt("SIGTERM")))
            execute = lambda slot, directory: execute_attempt(args, plan, manifest, original, orig_reg,
                        registration, slot, directory, output, d)
            ledger, interrupted = run_block(plan, plan["blocks"][args.block - 1], output, execute, d)
            if interrupted:
                status = {"status": "interrupted_incomplete_block", "block": args.block,
                          "attempts_started": sum(r["started_at"] is not None for r in ledger["attempts"]),
                          "resume_supported": False, "complete_audit_available": False}
            else:
                audit = audit_block(plan, original, output, d)
                d.write_new(output / "block-audit.json", audit)
                status = {"status": "complete_paired_block_audited", "block": args.block,
                          "attempts_started": 10, "all_original_gates_passed": all(
                              a["all_original_gates_passed"] for a in audit["totals"].values()),
                          "policy_replay_verified": False, "original_same_host_experiment_fulfilled": False}
        d.write_new(output / "execution-status.json", status)
        d.write_artifact_manifest(output)
        print(json.dumps(status))
        if status["status"] == "interrupted_incomplete_block":
            return 130
        return 0 if status.get("all_original_gates_passed", True) else 1
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, KeyboardInterrupt) as exc:
        status = {"status": "blocked_before_first_attempt" if output is None or not (output / "execution-start.json").exists()
                  else "execution_or_audit_failed", "error": type(exc).__name__ + ": " + str(exc),
                  "complete_audit_available": False, "original_same_host_experiment_fulfilled": False}
        if status["status"] == "blocked_before_first_attempt":
            status.update(attempts_started=0, model_inference_performed=False)
        if d is not None and output is not None and not (output / "execution-status.json").exists():
            d.write_new(output / "execution-status.json", status)
            d.write_artifact_manifest(output)
        print(json.dumps(status), file=sys.stderr)
        return 130 if isinstance(exc, KeyboardInterrupt) else 3
    finally:
        if old_term is not None:
            signal.signal(signal.SIGTERM, old_term)


if __name__ == "__main__":
    raise SystemExit(main())
