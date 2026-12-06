"""Fail-closed CI acceptance after preserving complete diagnostic artifacts.

Recorded responses are replayed without inference. Existing benchmark gates,
raw model metrics and pipeline metrics remain distinct. This is regression
acceptance on exposed suites, not independent evaluation or scientific proof.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from evaluate_selection import IMPLEMENTATION_FILES, build, check_gates, evaluate, model_identity
from selection_policy import POLICY_VERSION
from knowledge_service.runtime_state import (DEFAULT_LLM_DIGEST, DEFAULT_LLM_MODEL,
                                             audit_ollama_runtime_evidence)

ROOT = Path(__file__).resolve().parents[1]
SUITES = {
    "fixture": ("live.json", "data/rag_selection_benchmark_current.json", "fixture", "established_fixture_step"),
    "holdout": ("holdout-live.json", "data/rag_selection_holdout_2026-12-03.json", "lexical", "holdout_diagnostic_step"),
    "challenge": ("challenge-live.json", "data/rag_selection_challenge_2026-12-03.json", "lexical", "challenge_diagnostic_step"),
}
# Unchanged fixture command-line gates. Exposed suite gates come from their
# immutable pre-registration; no acceptance override is offered.
FIXTURE_GATES = {"min_exact_match": 0.50, "max_invalid_rate": 0.10,
                 "max_unavailable_rate": 0.10, "max_fallback_rate": 0.10,
                 "min_correct_abstention_rate": 0.75, "max_false_abstention_rate": 0.10,
                 "min_end_to_end_exact_match": None}
REQUIRED_STEPS = ("preflight_step", "unit_tests_step", "rdf_step", "api_smoke_step", "index_smoke_step", "model_smoke_step")
# The original integration commands use these limits for all three suites.
# Unlike the exposed 60-case harness, this path has a 720-second total budget.
INTEGRATION_BUDGET_SECONDS = 720
INTEGRATION_MODEL_CONFIGURATION = {
    "temperature": 0, "max_tokens": 96, "selection_policy_version": POLICY_VERSION,
    "response_format": "json_schema", "request_timeout_seconds": 60, "retries": 0,
}
CASE_FIELDS = ("id", "query", "kind", "expected_ids", "retrieved_ids", "visible_ids",
               "retrieval_recall", "retrieval_precision", "reciprocal_rank", "visible_recall", "context_complete",
               "selected_ids", "selection_status", "selection_attempted", "selection_scores",
               "effective_selected_ids", "end_to_end_scores", "answer_status", "fallback_reason", "returned_ids",
               "selection_policy", "selector_context_sha256", "selector_request_analysis_sha256",
               "returned_evidence_scores", "citation_count", "valid_registry_citations")
METRIC_FIELDS = ("case_count", "answerable_cases", "unanswerable_cases", "selection_status_counts",
                 "retrieval", "retrieval_configuration", "context_configuration",
                 "end_to_end_quality", "pipeline_policy", "fallback_count", "fallback_rate", "registry_drift",
                 "no_context_cases", "budget_exhausted_cases", "returned_evidence_quality",
                 "registry_citation_coverage", "rendered_citation_count")
QUALITY_FIELDS = ("attempted_cases", "completed_responses", "valid_responses", "invalid_outputs", "unavailable_cases",
                  "invalid_output_rate", "unavailable_rate", "quality", "correct_abstention_rate", "false_abstention_rate",
                  "quality_given_complete_context", "complete_context_evaluated_cases", "valid_output_quality")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _read_json_bytes(content):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON key")
            result[key] = value
        return result
    def nonfinite(_value):
        raise ValueError("Nonfinite JSON number")
    return json.loads(content, object_pairs_hook=unique, parse_constant=nonfinite)


def read(path):
    return _read_json_bytes(Path(path).read_bytes())


def read_bound(path):
    content = Path(path).read_bytes()
    return _read_json_bytes(content), hashlib.sha256(content).hexdigest()


def verify_report(report, benchmark, graph, thresholds, retrieval):
    """Independently replay raw responses and compare all material score fields."""
    if not isinstance(report, dict):
        raise ValueError("A live report must be a JSON object")
    if report.get("mode") != "live" or report.get("model_execution") != "configured_endpoint":
        raise ValueError("Acceptance requires a complete live report, not a replay or offline result")
    if report.get("configured_gates") != thresholds:
        raise ValueError("Configured gates differ from the unchanged acceptance contract")
    if report.get("registry_drift") is not False or report.get("suite") != "full" or report.get("k") != 8:
        raise ValueError("Registry drift, incomplete suite or changed retrieval settings")
    replay = evaluate(graph, benchmark, mode="replay", retrieval=retrieval, responses=report, k=8)
    if report.get("status") != replay["status"]:
        raise ValueError("Live execution status differs from recorded-response replay")
    if len(report.get("cases", [])) != len(benchmark["cases"]):
        raise ValueError("Incomplete benchmark report")
    for field in METRIC_FIELDS:
        if report.get(field) != replay.get(field):
            raise ValueError("Replay metric mismatch: " + field)
    for field in QUALITY_FIELDS:
        if (report.get("selection_quality") or {}).get(field) != (replay.get("selection_quality") or {}).get(field):
            raise ValueError("Replay raw metric mismatch: " + field)
    for old, new in zip(report["cases"], replay["cases"]):
        for field in CASE_FIELDS:
            if old.get(field) != new.get(field):
                raise ValueError("Replay case mismatch: " + str(old.get("id")) + "/" + field)
    failures = check_gates(replay, **thresholds)
    passed = not failures and replay["status"] in {"evaluated", "partial_model_unavailable"}
    if report.get("gate_failures") != failures or report.get("gates_passed") is not passed:
        raise ValueError("Reported gate outcome differs from replay")
    return {"status": replay["status"], "gates_passed": passed, "gate_failures": failures,
            "case_count": replay["case_count"],
            "raw_exact_count": sum((row.get("selection_scores") or {}).get("exact_match") == 1 for row in replay["cases"]),
            "raw_completed_count": replay["selection_quality"]["completed_responses"],
            "pipeline_exact_count": sum((row.get("end_to_end_scores") or {}).get("exact_match") == 1 for row in replay["cases"]),
            "false_abstention_rate": replay["selection_quality"]["false_abstention_rate"],
            "correct_abstention_rate": replay["selection_quality"]["correct_abstention_rate"],
            "invalid_output_count": replay["selection_quality"]["invalid_outputs"],
            "unavailable_count": replay["selection_quality"]["unavailable_cases"],
            "fallback_count": replay["fallback_count"], "configured_gates": thresholds,
            "recorded_response_replay": "exact_current_implementation_no_new_inference"}


def assess(directory, root=ROOT, runtime_dir=None):
    directory, root = Path(directory), Path(root)
    runtime_dir = Path(runtime_dir) if runtime_dir is not None else directory.parent / "runtime"
    execution, diagnostic, suites = [], [], {}
    bindings = {}
    runtime, observed_identity, observed_metadata_sha = None, None, None
    try:
        runtime = audit_ollama_runtime_evidence(runtime_dir)
        bindings.update({"runtime/" + name: value for name, value in runtime["files_sha256"].items()})
        path = runtime_dir / "observed-model-metadata.json"
        metadata, observed_metadata_sha = read_bound(path)
        observed_identity = model_identity(metadata, DEFAULT_LLM_MODEL)
        if observed_identity["digest"] != DEFAULT_LLM_DIGEST:
            raise ValueError("Observed model differs from the original pinned integration model")
        bindings["runtime/" + path.name] = observed_metadata_sha
    except (OSError, ValueError, TypeError, KeyError) as exc:
        execution.append("runtime_evidence: " + str(exc))
    try:
        path = directory / "workflow-outcomes.json"
        outcomes, outcomes_sha = read_bound(path)
        if not isinstance(outcomes, dict):
            raise ValueError("Workflow outcomes must be a JSON object")
        bindings[path.name] = outcomes_sha
    except (OSError, ValueError, TypeError) as exc:
        outcomes = {}
        execution.append("workflow-outcomes.json: " + type(exc).__name__)
    for step in REQUIRED_STEPS:
        if outcomes.get(step) != "success":
            execution.append(step + ": " + str(outcomes.get(step, "missing")))
    try:
        graph = build()
    except (OSError, ValueError, KeyError) as exc:
        graph = None
        execution.append("current_graph: " + type(exc).__name__)
    for name, (filename, benchmark_path, retrieval, outcome_key) in SUITES.items():
        try:
            path = directory / filename
            report, report_sha = read_bound(path)
            benchmark = read(root / benchmark_path)
            if not isinstance(report, dict):
                raise ValueError("A live report must be a JSON object")
            bindings[filename] = report_sha
            if report.get("benchmark_file_sha256") != sha(root / benchmark_path):
                raise ValueError("Benchmark file binding differs")
            expected_inputs = {p: sha(root / p) for p in ("data/catalog.json", "data/references.json")}
            if report.get("input_files_sha256") != expected_inputs:
                raise ValueError("Canonical input binding differs")
            implementation = {p: sha(root / "concept_engine" / p) for p in IMPLEMENTATION_FILES}
            if report.get("implementation_sha256") != implementation:
                raise ValueError("Current implementation binding differs")
            if observed_identity is None or report.get("model_identity") != observed_identity or \
                    report.get("model_metadata_file_sha256") != observed_metadata_sha:
                raise ValueError("Model identity or captured metadata file binding differs from the observed pinned model")
            if report.get("model") != DEFAULT_LLM_MODEL:
                raise ValueError("Reported model name differs from the original integration model")
            if report.get("model_configuration") != INTEGRATION_MODEL_CONFIGURATION:
                raise ValueError("Live model configuration differs from the original integration contract")
            if report.get("evaluation_timeout_seconds") != INTEGRATION_BUDGET_SECONDS:
                raise ValueError("Live evaluation budget differs from the original integration contract")
            thresholds = FIXTURE_GATES if name == "fixture" else benchmark["pre_registration"]["thresholds"]
            if set(thresholds) != set(FIXTURE_GATES):
                raise ValueError("Incomplete frozen gate contract")
            if graph is None:
                raise ValueError("Current graph unavailable")
            suites[name] = verify_report(report, benchmark, graph, thresholds, retrieval)
            suites[name]["actual_step_outcome"] = outcomes.get(outcome_key, "missing")
            suites[name]["source_complete_report_sha256"] = bindings[filename]
            if suites[name]["status"] not in {"evaluated", "partial_model_unavailable"}:
                execution.append(name + ": " + suites[name]["status"])
            if not suites[name]["gates_passed"]:
                diagnostic.append(name + ": " + "; ".join(suites[name]["gate_failures"]))
            step = outcomes.get(outcome_key)
            if step not in {"success", "failure"} or (step == "failure" and suites[name]["gates_passed"]):
                execution.append(outcome_key + ": " + str(step))
        except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
            suites[name] = {"status": "unverifiable", "error": str(exc), "error_type": type(exc).__name__}
            execution.append(name + ": " + str(exc))
    status = "execution_failure" if execution else "diagnostic_failure" if diagnostic else "accepted"
    return {"schema": "keum.rag-acceptance.v1", "observed_at_utc": datetime.now(timezone.utc).isoformat(),
            "status": status, "accepted": status == "accepted", "execution_failures": execution,
            "diagnostic_failures": diagnostic, "suites": suites, "source_files_sha256": bindings,
            "runtime_evidence": runtime, "observed_model_identity": observed_identity,
            "evaluation_role": "exposed_regression_after_retrieval_revision",
            "independent_holdout": False, "new_model_inference_during_audit": False,
            "scope": "Original inference configuration and raw-model gates, exact response replay, observed immutable runtime and model metadata, and actual execution outcomes; no scientific or human-validation claim"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=ROOT / "build/rag-evaluation")
    parser.add_argument("--runtime-dir", type=Path,
                        help="Original runtime JSON and observed-model-metadata.json (default: sibling runtime directory)")
    parser.add_argument("--strict", action="store_true", help="Recheck report bindings and exit nonzero unless accepted")
    args = parser.parse_args(argv)
    result = assess(args.directory, runtime_dir=args.runtime_dir)
    args.directory.mkdir(parents=True, exist_ok=True)
    if not args.strict:
        (args.directory / "acceptance.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    else:
        try:
            recorded = read(args.directory / "acceptance.json")
        except (OSError, ValueError):
            recorded = {}
        same = isinstance(recorded, dict) and all(recorded.get(key) == value for key, value in result.items()
                                                 if key != "observed_at_utc")
        if not same:
            result["accepted"] = False
            result["status"] = "execution_failure"
            result["execution_failures"].append("Uploaded acceptance report no longer matches current artifacts")
    print(json.dumps({key: result[key] for key in ("status", "accepted", "execution_failures", "diagnostic_failures")}, ensure_ascii=False))
    return (0 if result["accepted"] else 1) if args.strict else 0


if __name__ == "__main__":
    raise SystemExit(main())
