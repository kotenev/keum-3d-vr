"""Exact immutable-source replay of retained paired-block selector reports.

No inference. No rewriting the frozen implementation, reports, labels, gates,
or blocked-driver audit. Failed/incomplete attempts remain unverified. A source
replay is additional to the independent orchestration/runtime/retention audit.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys
import tempfile

BASELINE = "9cc4f8b27161720d45e0638bfa0546e776990767"
CANDIDATE = "2c006819d2adb93c87b1c84e4ff1c40c4566c1c9"
CANDIDATE_TREE = "3db73cfa386279a8bec07f582da6627d51cac0be"
ORIGINAL_PLAN_SHA = "ff22d0021277aab6f64e88d0b3dfd12eeedb6533c0226368d2e1cbf0c3b82c55"
ORIGINAL_PLAN_FILE_SHA = "d60f32181f769414fdc98366a466f26fa351372daee9fc5cff7ee214ef37a042"


CHILD = r'''
import hashlib, json, os, sys
from pathlib import Path
base, input_file, output_file = map(Path, sys.argv[1:])
sys.path.insert(0, str(base / "concept_engine"))
sys.path.insert(0, str(base))
for key in list(os.environ):
    if key.startswith("KEUM_"):
        del os.environ[key]
def deny(event, args):
    if event.startswith("socket.") or event in {"subprocess.Popen", "os.system", "os.posix_spawn", "os.posix_spawnp", "os.fork", "os.forkpty", "os.exec"} or event.startswith("os.spawn"):
        raise RuntimeError("Network/process calls forbidden in source replay: " + event)
sys.addaudithook(deny)
def require(value, message):
    if not value:
        raise ValueError(message)
def strict_json(raw):
    def unique(pairs):
        result={}
        for key,value in pairs:
            require(key not in result, "Duplicate JSON key")
            result[key]=value
        return result
    return json.loads(raw, object_pairs_hook=unique, parse_constant=lambda value: (_ for _ in ()).throw(ValueError("Nonfinite JSON")))
def read(path):
    return strict_json(Path(path).read_bytes())
def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def write(value):
    output_file.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf-8")
payload=read(input_file)
from validation import current_rag
from knowledge_service import evaluation_acceptance
from evaluate_selection import IMPLEMENTATION_FILES, model_identity
from knowledge_graph import build
verified=current_rag.verify(base)
graph=build()
results=[]
write({"status":"running", "results":results})
for task in payload["tasks"]:
    result={"run_id":task["run_id"],"suite":task["suite"],"arm":task["arm"],"repeat":task.get("repeat"),
            "source_commit":payload["source_commit"],"source_tree":payload["source_tree"],
            "attempt_status":task["attempt_status"],"policy_replay_verified":False,
            "new_model_inference":False}
    try:
        require(task["attempt_status"]=="completed", "Failed or incomplete attempt cannot be promoted by source replay")
        report_path, metadata_path=Path(task["report_path"]),Path(task["metadata_path"])
        require(sha(report_path)==task["report_sha256"] and sha(metadata_path)==task["metadata_sha256"], "Input file bytes changed")
        report, metadata=read(report_path),read(metadata_path)
        contract=task["contract"]
        require(report.get("schema")=="keum.rag_selection_evaluation.v1" and report.get("mode")=="live", "Original live report required")
        for key,value in contract["contract"].items():
            require(report.get(key)==value, "Preregistered original contract mismatch: "+key)
        for key,value in contract["model_configuration"].items():
            require(report["model_configuration"].get(key)==value, "Preregistered model configuration mismatch: "+key)
        expected_identity=model_identity(metadata,contract["model_identity"]["name"])
        require(report["model_identity"]==expected_identity, "Observed model metadata identity differs")
        require({key:expected_identity[key] for key in ("name","digest")}==contract["model_identity"], "Pinned model name/digest differs")
        require(report["model_metadata_file_sha256"]==task["metadata_sha256"], "Observed metadata file binding differs")
        implementation={name:sha(base/"concept_engine"/name) for name in IMPLEMENTATION_FILES}
        require(report["implementation_sha256"]==implementation==contract["arms"][task["arm"]]["implementation_sha256"], "Exact-source implementation differs")
        expected_cases=contract["cases"]
        require(report["case_count"]==len(expected_cases) and len(report["cases"])==len(expected_cases), "Incomplete original cases")
        require([row["id"] for row in report["cases"]]==[row["id"] for row in expected_cases], "Original case order changed")
        for row,expected in zip(report["cases"],expected_cases):
            for key in ("query","expected_ids","visible_ids","retrieved_ids","selector_context_sha256"):
                # The preregistration uses context_sha256 as the compact name.
                expected_key="context_sha256" if key=="selector_context_sha256" and "context_sha256" in expected else key
                require(row.get(key)==expected.get(expected_key), "Preregistered case binding differs: "+row["id"]+"/"+key)
            require(row["selector_request_analysis_sha256"]==contract["arms"][task["arm"]]["request_analysis_sha256"][row["id"]], "Preregistered request analysis differs")
        suite=task["suite"]
        if suite in {"bilingual_2026_12_04","isolated_2026_12_06"}:
            suite_contract=current_rag.suite_contract(suite,root=base)
            result_audit=current_rag.audit_report(report,suite_contract,metadata,metadata_path,root=base)
        else:
            require(suite in evaluation_acceptance.SUITES, "Unknown original integration suite")
            filename,benchmark_name,retrieval,outcome_key=evaluation_acceptance.SUITES[suite]
            benchmark_path=base/benchmark_name
            benchmark=read(benchmark_path)
            require(report["benchmark_file_sha256"]==sha(benchmark_path), "Original source benchmark file differs")
            source_gates=evaluation_acceptance.FIXTURE_GATES if suite=="fixture" else benchmark["pre_registration"]["thresholds"]
            require(source_gates==contract["contract"]["configured_gates"], "Original source gates differ from preregistration")
            require(report["input_files_sha256"]=={name:sha(base/name) for name in ("data/catalog.json","data/references.json")}, "Original catalog/reference source differs")
            require(report["model"]==evaluation_acceptance.DEFAULT_LLM_MODEL and report["model_configuration"]==evaluation_acceptance.INTEGRATION_MODEL_CONFIGURATION, "Original integration configuration differs")
            require(report["evaluation_timeout_seconds"]==evaluation_acceptance.INTEGRATION_BUDGET_SECONDS, "Original integration budget changed")
            result_audit=evaluation_acceptance.verify_report(report,benchmark,graph,source_gates,retrieval)
        cases=[]
        for row in report["cases"]:
            cases.append({"id":row["id"],"query":row["query"],"expected_ids":row["expected_ids"],
                "raw_response":row["selector_response"],"selected_ids":row["selected_ids"],
                "effective_selected_ids":row["effective_selected_ids"],"selection_status":row["selection_status"],
                "answer_status":row["answer_status"],"raw_exact":(row.get("selection_scores") or {}).get("exact_match"),
                "pipeline_exact":row["end_to_end_scores"]["exact_match"],"visible_ids":row["visible_ids"],
                "retrieved_ids":row["retrieved_ids"],"context_sha256":row["selector_context_sha256"],
                "request_analysis_sha256":row["selector_request_analysis_sha256"],
                "policy_reason":row["selection_policy"].get("reason")})
        excluded="isolated-20261206-040" if suite=="isolated_2026_12_06" else None
        secondary_cases=[row for row in cases if row["id"]!=excluded]
        secondary={"excluded_case":excluded,"case_count":len(secondary_cases),
                   "pipeline_exact_count":sum(row["pipeline_exact"]==1 for row in secondary_cases),
                   "raw_completed_count":sum(row["selection_status"] in {"accepted","abstained","invalid_output"} for row in secondary_cases),
                   "raw_exact_count":sum(row["raw_exact"]==1 for row in secondary_cases),
                   "acceptance_gates_applied":False,
                   "scope":"Secondary preregistered sensitivity only; primary original cases, AI gold and gates are unchanged"}
        result.update(status="verified_exact_source",policy_replay_verified=True,
                      source_manifest_sha256=verified["manifest_sha256"],audit=result_audit,cases=cases,
                      original_gates_passed=result_audit["gates_passed"],
                      secondary_excluding_ambiguous_040=secondary,
                      report_sha256=task["report_sha256"],metadata_sha256=task["metadata_sha256"])
    except Exception as exc:
        result.update(status="unverified",error_type=type(exc).__name__,error=str(exc),original_gates_passed=None)
    results.append(result)
    write({"status":"running", "results":results})
write({"status":"completed", "results":results})
'''


def audit_tasks(repository, tasks, scratch, *, timeout=900):
    from evidence_tools.bundle import commit_object, read, require, snapshot_commit
    results = []
    source_receipts = []
    for arm, commit in (("baseline", BASELINE), ("candidate", CANDIDATE)):
        selected = [task for task in tasks if task["arm"] == arm and task["attempt_status"] == "completed"]
        if not selected:
            continue
        tree, _ = commit_object(repository, commit)
        if arm == "candidate":
            require(tree == CANDIDATE_TREE, "Wrong frozen candidate tree")
        with tempfile.TemporaryDirectory(prefix="source-replay-" + arm + "-", dir=scratch) as temporary:
            temporary = Path(temporary)
            source = snapshot_commit(repository, commit, temporary / "source")
            task_file, output_file = temporary / "tasks.json", temporary / "output.json"
            task_file.write_text(json.dumps({"source_commit": commit, "source_tree": tree, "tasks": selected},
                                           ensure_ascii=False, allow_nan=False), encoding="utf-8")
            command = [sys.executable, "-I", "-B", "-c", CHILD, str(source), str(task_file), str(output_file)]
            try:
                process = subprocess.run(command, cwd=source, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                         text=True, encoding="utf-8", timeout=timeout)
                child = read(output_file) if output_file.exists() else {"status": "no_output", "results": []}
                error = None if process.returncode == 0 and child["status"] == "completed" else process.stdout[-8000:]
                exit_code = process.returncode
            except subprocess.TimeoutExpired as exc:
                child = read(output_file) if output_file.exists() else {"status": "no_output", "results": []}
                error, exit_code = "Exact-source child replay exceeded registered auditor timeout", None
            completed = {row["run_id"]: row for row in child["results"]}
            for task in selected:
                results.append(completed.get(task["run_id"], {"run_id": task["run_id"], "suite": task["suite"],
                    "arm": arm, "repeat": task.get("repeat"), "attempt_status": task["attempt_status"], "status": "unverified",
                    "policy_replay_verified": False, "error": error or "Child replay omitted task"}))
            source_receipts.append({"arm": arm, "source_commit": commit, "source_tree": tree,
                "task_count": len(selected), "child_exit_code": exit_code, "child_status": child["status"],
                "child_error": error, "source_materialization": "Verified immutable Git blobs in temporary directory; no source archive uploaded"})
    for task in tasks:
        if task["attempt_status"] != "completed":
            results.append({"run_id": task["run_id"], "suite": task["suite"], "arm": task["arm"], "repeat": task.get("repeat"),
                "attempt_status": task["attempt_status"], "status": "unverified", "policy_replay_verified": False,
                "error": task.get("failure_reason") or "Failed, missing or incomplete original attempt"})
    indexed = {row["run_id"]: row for row in results}
    require(len(indexed) == len(tasks), "Replay omitted or duplicated attempts")
    return [indexed[task["run_id"]] for task in tasks], source_receipts


def original_plan(repository):
    from evidence_tools.bundle import read, require, sha
    path = repository / "data/selector_v11_experiments_2026-12-08/repeat-plan.json"
    result = read(path)
    require(sha(path.read_bytes()) == ORIGINAL_PLAN_FILE_SHA and canonical(result) == ORIGINAL_PLAN_SHA,
            "Original preregistered repeat plan changed")
    return result


def canonical(value):
    import hashlib
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def collect_tasks(repository, plan_path, directories):
    from evidence_tools.bundle import read, require, safe_path, sha
    plan, original = read(plan_path), original_plan(repository)
    require(plan["schema"] == "keum.selector-paired-block-plan.v2", "Wrong paired-block plan")
    require(plan["source"]["baseline_commit"] == BASELINE and plan["source"]["candidate_commit"] == CANDIDATE
            and plan["source"]["candidate_tree"] == CANDIDATE_TREE, "Wrong source arms")
    require(plan["original_plan"]["canonical_sha256"] == ORIGINAL_PLAN_SHA and
            plan["original_plan"]["file_sha256"] == ORIGINAL_PLAN_FILE_SHA, "Original plan identity changed")
    require([block["block"] for block in plan["blocks"]] == list(range(1, 7)) and
            [slot for block in plan["blocks"] for slot in block["schedule"]] == original["schedule"],
            "All six original blocks and the unchanged 60-slot schedule are required")
    ledgers = {}
    bindings = {str(plan_path): sha(plan_path.read_bytes())}
    for directory in directories:
        directory = directory.resolve()
        ledger = read(directory / "block-ledger.json")
        require(ledger["schema"] == "keum.selector-paired-block-ledger.v2" and
                ledger["plan_sha256"] == canonical(plan), "Ledger plan binding changed")
        require(ledger["block"] in range(1, 7), "Unregistered block cannot be silently ignored")
        require(ledger["block"] not in ledgers, "Duplicate block directory")
        ledgers[ledger["block"]] = (directory, ledger)
        bindings[str(directory / "block-ledger.json")] = sha((directory / "block-ledger.json").read_bytes())
    tasks = []
    for block in plan["blocks"]:
        pair = ledgers.get(block["block"])
        rows = pair[1]["attempts"] if pair else []
        if pair:
            require([row["run_id"] for row in rows] == [slot["run_id"] for slot in block["schedule"]],
                    "Every planned attempt must occur once in its original order, including incomplete slots")
        for index, slot in enumerate(block["schedule"]):
            row = rows[index] if pair else {}
            task = {**slot, "attempt_status": row.get("status"), "failure_reason": row.get("failure_reason"),
                    "contract": original["suites"][slot["suite"]]}
            if pair and row.get("status") == "completed":
                directory = pair[0]
                require(all(row.get(key) == value for key, value in slot.items()), "Attempt identity changed")
                attempt_path = safe_path(directory, "attempts/" + slot["run_id"] + "/attempt.json")
                require(read(attempt_path) == row, "Attempt ledger differs from immutable attempt")
                bindings[str(attempt_path)] = sha(attempt_path.read_bytes())
                for key, target in (("report", "report"), ("model_metadata", "metadata")):
                    spec = row[key]
                    require(set(spec) == {"path", "sha256"}, "Malformed attempt binding")
                    path = safe_path(directory, spec["path"])
                    require(sha(path.read_bytes()) == spec["sha256"], "Attempt bytes changed")
                    task[target + "_path"], task[target + "_sha256"] = str(path), spec["sha256"]
                    bindings[str(path)] = spec["sha256"]
            tasks.append(task)
    require(len(tasks) == 60 and len({row["run_id"] for row in tasks}) == 60, "All 60 preregistered slots required")
    return tasks, bindings


def historical_tasks(repository):
    from evidence_tools.bundle import read, sha
    original = original_plan(repository)
    package = repository / "data/selector_v10_ci_2026-12-07"
    bundle = read(package / "bundle.json")
    tasks = []
    for report in bundle["reports"]:
        if report["kind"] == "rag":
            values = [(report["suite"], report["path"], report["observed_metadata"])]
        elif report["kind"] == "integration":
            values = [(name, report["directory"] + "/" + file, report["observed_metadata"])
                      for name, file in (("fixture", "live.json"), ("holdout", "holdout-live.json"),
                                         ("challenge", "challenge-live.json"))]
        else:
            continue
        for suite, report_name, metadata_name in values:
            report_path, metadata_path = package / report_name, package / metadata_name
            tasks.append({"run_id": "historical-v10-" + suite, "suite": suite, "arm": "baseline",
                          "attempt_status": "completed", "report_path": str(report_path),
                          "report_sha256": sha(report_path.read_bytes()), "metadata_path": str(metadata_path),
                          "metadata_sha256": sha(metadata_path.read_bytes()), "contract": original["suites"][suite]})
    return tasks


def summarize_source_counts(tasks, results):
    """Keep planned denominators visible; incomplete source evidence has no rate."""
    indexed = {row["run_id"]: row for row in results}

    def counts(selected):
        observed = [indexed[task["run_id"]] for task in selected
                    if indexed.get(task["run_id"], {}).get("policy_replay_verified") is True]
        complete = bool(selected) and len(observed) == len(selected)
        primary_planned = sum(len(task["contract"]["cases"]) for task in selected)
        secondary_planned = primary_planned - sum(task["suite"] == "isolated_2026_12_06" for task in selected)
        primary_exact = sum(row["audit"]["pipeline_exact_count"] for row in observed)
        secondary_exact = sum(row["secondary_excluding_ambiguous_040"]["pipeline_exact_count"] for row in observed)
        return {"planned_attempts": len(selected), "source_verified_attempts": len(observed),
                "source_replay_complete": complete, "primary_planned_cases": primary_planned,
                "primary_observed_cases": sum(row["audit"]["case_count"] for row in observed),
                "primary_pipeline_exact_observed": primary_exact,
                "primary_pipeline_exact_rate": primary_exact / primary_planned if complete else None,
                "primary_raw_completed_observed": sum(row["audit"]["raw_completed_count"] for row in observed),
                "primary_raw_exact_observed": sum(row["audit"]["raw_exact_count"] for row in observed),
                "all_original_gates_passed": complete and all(row["original_gates_passed"] for row in observed),
                "secondary_excluding_ambiguous_040": {
                    "planned_cases": secondary_planned,
                    "observed_cases": sum(row["secondary_excluding_ambiguous_040"]["case_count"] for row in observed),
                    "pipeline_exact_observed": secondary_exact,
                    "pipeline_exact": secondary_exact if complete else None,
                    "pipeline_exact_rate": secondary_exact / secondary_planned if complete else None,
                    "acceptance_gates_applied": False}}

    totals = {arm: counts([task for task in tasks if task["arm"] == arm]) for arm in ("baseline", "candidate")}
    blocks = []
    for repeat in sorted({task["repeat"] for task in tasks if task.get("repeat") is not None}):
        arms = {arm: counts([task for task in tasks if task["arm"] == arm and task.get("repeat") == repeat])
                for arm in ("baseline", "candidate")}
        complete = all(value["source_replay_complete"] for value in arms.values())
        blocks.append({"block": repeat, "arms": arms,
            "primary_pipeline_exact_delta": arms["candidate"]["primary_pipeline_exact_observed"] - arms["baseline"]["primary_pipeline_exact_observed"] if complete else None,
            "secondary_pipeline_exact_delta": arms["candidate"]["secondary_excluding_ambiguous_040"]["pipeline_exact_observed"] - arms["baseline"]["secondary_excluding_ambiguous_040"]["pipeline_exact_observed"] if complete else None,
            "secondary_acceptance_gates_applied": False})
    return {"totals": totals, "blocks": blocks}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", type=Path, required=True)
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--blocks", type=Path, nargs="*", default=[])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--historical-self-test", action="store_true")
    args = parser.parse_args(argv)
    repository, output = args.repository.resolve(), args.output.resolve()
    sys.path.insert(0, str(repository))
    from evidence_tools.bundle import read, require, sha
    require(not output.exists(), "Refusing to overwrite an earlier audit")
    output.parent.mkdir(parents=True, exist_ok=True)
    tasks, bindings, fatal = [], {}, None
    try:
        if args.historical_self_test:
            require(not args.blocks, "Historical self-test cannot masquerade as fresh repeat evidence")
            tasks = historical_tasks(repository)
        else:
            require(args.plan is not None, "Preregistered paired-block plan required")
            tasks, bindings = collect_tasks(repository, args.plan.resolve(), args.blocks)
        results, receipts = audit_tasks(repository, tasks, output.parent)
    except Exception as exc:
        results, receipts, fatal = [], [], {"type": type(exc).__name__, "message": str(exc)}
    verified = [row for row in results if row.get("policy_replay_verified") is True]
    complete = not fatal and len(results) == len(tasks) and bool(tasks) and len(verified) == len(tasks)
    historical = args.historical_self_test
    all_sixty_verified = not historical and complete and len(tasks) == 60
    originals = read(repository / "data/selector_v10_residual_review_2026-12-07/complete-review.json")
    residual_keys = {(row["suite"], row["id"]) for row in originals["remaining_pipeline_errors"]}
    residuals = [{"run_id": task["run_id"], "arm": task["arm"], "suite": task["suite"], **row}
                 for task in verified for row in task["cases"] if (task["suite"], row["id"]) in residual_keys]
    report = {"schema": "keum.selector-source-replay-audit.v1",
              "status": "verified_historical_replay_self_test" if historical and complete else
                        "all_sixty_source_reports_verified" if all_sixty_verified else "unverified_or_incomplete",
              "historical_self_test": historical, "fresh_repeat_attempts_evaluated": 0 if historical else len(verified),
              "policy_replay_verified": all_sixty_verified, "all_available_reports_source_verified": complete,
              "planned_slots": len(tasks), "verified_report_count": len(verified),
              "unverified_report_count": len(tasks) - len(verified), "fatal_error": fatal,
              "source_materialization": receipts, "input_file_sha256": bindings, "results": results,
              "source_verified_counts": summarize_source_counts(tasks, results),
              "seven_original_residual_outcomes": residuals, "new_model_inference": False,
              "independent_holdout": False, "independent_human_validation": False,
              "original_same_host_experiment_fulfilled": False,
              "protocol_runtime_and_retention_audit_required_separately": True,
              "auditor_script_sha256": sha(Path(__file__).read_bytes()),
              "enforcement": "Isolated Python imports from verified immutable Git snapshots; socket and standard process-creation APIs denied by audit hook. Not a native-code sandbox.",
              "scope": "Exact original source functions replay recorded live bytes, original gates, case contexts and unchanged AI gold. Failed/incomplete slots are never promoted. Source replay does not establish hidden-attempt completeness, runtime authenticity or human validation."}
    with output.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    print(json.dumps({key: report[key] for key in ("status", "planned_slots", "verified_report_count",
          "unverified_report_count", "policy_replay_verified", "historical_self_test", "fatal_error")}, indent=2))
    return 0 if complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
