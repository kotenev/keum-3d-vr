"""Run unchanged exposed selector-v10 evaluations in the declared extended workspace.

The published frozen runner remains byte-identical. These two explicit entrypoints
retain its inference command, model/runtime checks, response replay, failure
capture and gates. Only workspace verification and separately labelled provenance
are extended; neither the model nor any benchmark is modified.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from validation import current_rag as frozen
from validation.current_rag import (ROOT, MANIFEST, ROLE, SUITES, audit_report,
    audit_ollama_runtime_evidence, build, checkout_sha, evaluate, model_identity,
    read, require, sha, strict_json, write_new)
from bibliography_tools import ci_extension as scope


def verify(root=ROOT):
    report = scope.verify(root)
    return {**report["frozen_research_contracts"], "status": "verified",
            "ci_extension": report["ci_extension"], "scope": report["scope"]}


def verification_identity(verified):
    """Detect changes to either the old freeze or the current extension mid-run."""
    extension = verified["ci_extension"]
    return (verified["manifest_sha256"], extension["manifest_sha256"],
            extension["current_workspace_digest_sha256"])


def attach_scope(report, verified):
    report.update(ci_extension=verified["ci_extension"],
                  workspace_scope=verified["scope"],
                  historical_implementation_digest_sha256=verified["implementation_digest_sha256"],
                  current_workspace_digest_sha256=verified["ci_extension"]["current_workspace_digest_sha256"])


def retain_scope(verified, root, output):
    """Keep the exact extension manifest alongside every newly evaluated report."""
    content = (root / scope.EXTENSION).read_bytes()
    require(hashlib.sha256(content).hexdigest() == verified["ci_extension"]["manifest_sha256"],
            "Extension manifest changed before model evaluation")
    (output / scope.EXTENSION.name).write_bytes(content)
    write_new(output / "preflight.json", verified)


def output_location(path, root):
    output = frozen.output_location(path, root)
    require(not any(output.is_relative_to(Path(root).resolve() / folder) for folder in ("ci_support", "bibliography_tools")),
            "Do not write evaluation outputs into CI extension sources")
    return output


def offline(suite, output, root=ROOT):
    root = Path(root).resolve()
    verified = verify(root)
    require(suite in verified["suites"], "Unknown exposed suite")
    contract = verified["suites"][suite]
    output = output_location(output, root)
    report = evaluate(build(), read(root / contract["benchmark"]), mode="offline", retrieval="lexical", k=8)
    require(verification_identity(verify(root)) == verification_identity(verified), "Workspace identity changed during offline evaluation")
    report.update(evaluation_role=ROLE, suite_name=suite, independent_holdout=False,
                  independent_human_validation=False, new_model_inference=False,
                  manifest_sha256=verified["manifest_sha256"], original_quality_status="failed")
    attach_scope(report, verified)
    write_new(output, report)
    return {"status": "offline_retrieval_evaluated", "suite": suite, "evaluation_role": ROLE,
            "case_count": report["case_count"], "retrieval": report["retrieval"],
            "complete_positive_context_count": sum(bool(row["expected_ids"]) and row["context_complete"] for row in report["cases"]),
            "new_model_inference": False, "model_quality_status": "not_evaluated", "independent_holdout": False,
            "ci_extension": verified["ci_extension"]}


def run(suite, output, observed_metadata, root=ROOT, runtime_dir=None):
    root = Path(root).resolve()
    verified = verify(root)
    require(suite in verified["suites"], "Unknown exposed suite")
    contract = verified["suites"][suite]
    observed_bytes = Path(observed_metadata).read_bytes()
    metadata = strict_json(observed_bytes)
    identity = model_identity(metadata, contract["model"])
    require(identity["digest"] == contract["model_digest"], "Observed model differs from the original frozen identity")
    runtime_dir = Path(runtime_dir).resolve() if runtime_dir is not None else Path(observed_metadata).resolve().parent
    runtime = audit_ollama_runtime_evidence(runtime_dir)
    output = output_location(output, root)
    output.mkdir(parents=True)
    retain_scope(verified, root, output)
    retained_runtime = output / "runtime"
    retained_runtime.mkdir()
    for name in runtime["files_sha256"]:
        (retained_runtime / name).write_bytes((runtime_dir / name).read_bytes())
    require(audit_ollama_runtime_evidence(retained_runtime) == runtime,
            "Runtime evidence changed while copying the observed inputs")
    observed_file = output / "observed-model-metadata.json"
    observed_file.write_bytes(observed_bytes)
    began = datetime.now(timezone.utc).isoformat()
    command = [sys.executable, "concept_engine/evaluate_selection.py", "--benchmark", contract["benchmark"],
               "--mode", "live", "--retrieval", "lexical", "--k", "8", "--preregistered-gates",
               "--model-metadata", str(observed_file), "--timeout", str(contract["evaluation_timeout_seconds"]),
               "--request-timeout", str(contract["request_timeout_seconds"]), "--out", str(output / "live.json")]
    env = dict(os.environ, PYTHONPATH=str(root / "concept_engine"), KEUM_LLM_MODEL=contract["model"],
               KEUM_LLM_RETRIES="0", KEUM_LLM_RESPONSE_FORMAT="json_schema")
    exit_code, report, replay, error, report_bytes = None, None, None, None, None
    with (output / "evaluation.log").open("w", encoding="utf-8") as log:
        try:
            completed = subprocess.run(command, cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT,
                                       timeout=contract["evaluation_timeout_seconds"] + 120)
            exit_code = completed.returncode
        except (OSError, subprocess.TimeoutExpired) as exc:
            error = type(exc).__name__ + ": " + str(exc)
            log.write("\nEvaluation process failed: " + error + "\n")
    try:
        require(verification_identity(verify(root)) == verification_identity(verified), "Workspace identity changed during live inference")
        require((output / "live.json").is_file() and (output / "live.md").is_file(), "Complete evaluation outputs are missing")
        report_bytes = (output / "live.json").read_bytes()
        candidate = strict_json(report_bytes)
        require(isinstance(candidate, dict), "Live report must be a JSON object")
        report = candidate
        replay = audit_report(report, contract, read(observed_file), observed_file, root)
        require(observed_file.read_bytes() == observed_bytes == Path(observed_metadata).read_bytes(),
                "Observed model metadata changed during evaluation")
        require(audit_ollama_runtime_evidence(runtime_dir) == runtime and
                audit_ollama_runtime_evidence(retained_runtime) == runtime,
                "Runtime evidence changed during evaluation")
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        detail = type(exc).__name__ + ": " + str(exc)
        error = detail if error is None else error + "; " + detail
    files = {}
    try:
        files = {path.relative_to(output).as_posix(): sha(path) for path in sorted(output.rglob("*")) if path.is_file()}
        require(report_bytes is None or files.get("live.json") == hashlib.sha256(report_bytes).hexdigest(),
                "Captured live report changed after its recorded-response audit")
        require(files.get(observed_file.name) == hashlib.sha256(observed_bytes).hexdigest(),
                "Observed model metadata changed after its recorded-response audit")
        require(all(files.get("runtime/" + name) == value for name, value in runtime["files_sha256"].items()),
                "Runtime evidence changed after its recorded-response audit")
    except (OSError, ValueError) as exc:
        detail = type(exc).__name__ + ": " + str(exc)
        error = detail if error is None else error + "; " + detail
    passed = exit_code == 0 and error is None and replay is not None and replay["gates_passed"] is True
    quality = report.get("selection_quality") if isinstance(report, dict) else None
    attempted = quality.get("attempted_cases") if isinstance(quality, dict) else None
    summary = {"schema": "keum.extended-exposed-rag-run.v1", "evaluation_role": ROLE, "suite": suite,
               "started_at": began, "finished_at": datetime.now(timezone.utc).isoformat(),
               "checkout_sha": checkout_sha(root), "manifest": MANIFEST.as_posix(),
               "manifest_sha256": verified["manifest_sha256"],
               "implementation_digest_sha256": verified["implementation_digest_sha256"],
               "original_archive_sha256": contract["original_archive_sha256"], "original_quality_status": "failed",
               "process_exit_code": exit_code, "status": "passed" if passed else "failed", "audit_error": error,
               "recorded_response_audit": replay, "model_identity": identity, "runtime_evidence": runtime,
               "independent_holdout": False,
               "independent_human_validation": False, "configured_gates": contract["thresholds"],
               "new_model_inference": bool(replay is not None and type(attempted) is int and attempted > 0),
               "model_execution_evidence_status": "captured_response_replay_verified" if replay is not None else "unverifiable",
               "source_attribution_quality": "not_evaluated",
               "audited_report_sha256": hashlib.sha256(report_bytes).hexdigest() if report_bytes is not None else None,
               "files_sha256": files}
    attach_scope(summary, verified)
    write_new(output / "summary.json", summary)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("offline", "run"))
    parser.add_argument("--suite", choices=tuple(SUITES), required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--observed-metadata", type=Path)
    parser.add_argument("--runtime-dir", type=Path)
    args = parser.parse_args(argv)
    if args.action == "offline":
        result = offline(args.suite, args.output)
    else:
        if args.observed_metadata is None or args.runtime_dir is None:
            parser.error("run requires --observed-metadata and --runtime-dir")
        result = run(args.suite, args.output, args.observed_metadata, runtime_dir=args.runtime_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return int(args.action == "run" and result["status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main())
