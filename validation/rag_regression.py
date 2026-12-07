"""Audit the original failed run and evaluate a separately versioned regression.

No historical labels, thresholds, sealed inputs or raw responses are rewritten.
The current implementation has seen this suite. It cannot be called a holdout.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "concept_engine") not in sys.path:
    sys.path.insert(0, str(ROOT / "concept_engine"))

from evaluate_selection import (IMPLEMENTATION_FILES, build, check_gates, digest, evaluate,
                                mean_scores, model_identity, registry_text, score_ids)
from grounded_answer import validate_selection
from knowledge_service.evaluation_acceptance import verify_report
from knowledge_service.runtime_state import DEFAULT_LLM_DIGEST, DEFAULT_LLM_MODEL, embedding_identity
from lexical_retrieval import VERSION as LEXICAL_VERSION
from selection_policy import CONTEXT_VERSION, POLICY_VERSION

PACKAGE = Path("data/isolated_rag_2026-12-04")
ORIGINAL = Path("data/rag_evaluation_runs/2026-12-04-isolated-original")
ORIGINAL_SHA = "9e3f2e79f9e7e28c3edb3d88abe96c5ba05aa84d83172652f87244e4efa516b6"
MANIFEST = Path("data/rag_selection_policy_freeze_2026-12-06-retrieval.json")
PREVIOUS = Path("data/rag_selection_policy_freeze_2026-12-04-attribution.json")
ROLE = "exposed_regression_after_retrieval_revision"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_new(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def _equal_metric(left, right):
    """Only derived floats get 1e-14 tolerance; source bytes/IDs remain exact.

    The historical Python 3.11 report used sum, whose float accumulation changed
    in Python 3.12. This tolerance admits one-ULP aggregate differences, not gate
    relaxation. New reports use fsum and exact replay through verify_report.
    """
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(_equal_metric(left[key], right[key]) for key in left)
    if isinstance(left, float) and isinstance(right, float):
        return math.isfinite(left) and math.isfinite(right) and math.isclose(left, right, rel_tol=0, abs_tol=1e-14)
    return type(left) is type(right) and left == right


def audit_recorded_cases(report, benchmark):
    """Recompute historical outcomes from the captured raw JSON and original gold."""
    cases = report.get("cases", [])
    if report.get("mode") != "live" or report.get("model_execution") != "configured_endpoint":
        raise ValueError("An original live report is required")
    if report.get("benchmark_sha256") != digest(benchmark):
        raise ValueError("Original benchmark digest differs")
    if [row["id"] for row in cases] != [row["id"] for row in benchmark["cases"]]:
        raise ValueError("Original cases are missing, duplicated or reordered")
    answerable, unanswerable = [], []
    for row, expected in zip(cases, benchmark["cases"]):
        if row.get("query") != expected["query"] or row.get("expected_ids") != expected["relevant_ids"]:
            raise ValueError("Historical query or gold was modified")
        captured = row.get("selector_response", {})
        if captured.get("status") != "response":
            raise ValueError("This original archive must contain every completed raw response")
        selected = validate_selection(captured["response"], [{"concept_id": cid} for cid in row["visible_ids"]])
        if row.get("selected_ids") != selected or row.get("selection_status") != ("accepted" if selected else "abstained"):
            raise ValueError("Captured raw selection differs from the scored selection")
        scores = score_ids(selected, expected["relevant_ids"])
        if row.get("selection_scores") != scores:
            raise ValueError("Raw case scores differ from captured response")
        if row.get("effective_selected_ids") != selected or row.get("selection_policy", {}).get("changed") is not False:
            raise ValueError("Original run had no policy corrections; unexpected rewritten result")
        if row.get("end_to_end_scores") != scores or row.get("returned_ids") != selected:
            raise ValueError("Original pipeline result differs from the raw response")
        complete = set(expected["relevant_ids"]).issubset(row["visible_ids"])
        if row.get("context_complete") is not complete:
            raise ValueError("Original context completeness differs from captured IDs")
        (answerable if expected["relevant_ids"] else unanswerable).append(row)
    quality = report["selection_quality"]
    means = mean_scores(cases, "selection_scores")
    conditional = mean_scores([row for row in cases if row["context_complete"]], "selection_scores")
    for field in ("quality", "valid_output_quality"):
        if not _equal_metric(quality.get(field), means):
            raise ValueError("Historical aggregate raw score differs: " + field)
    if not _equal_metric(report.get("end_to_end_quality"), means) or not _equal_metric(quality.get("quality_given_complete_context"), conditional):
        raise ValueError("Historical pipeline or conditional aggregate differs")
    false_abstentions = sum(not row["selected_ids"] for row in answerable)
    correct_abstentions = sum(not row["selected_ids"] for row in unanswerable)
    if quality.get("false_abstention_rate") != false_abstentions / len(answerable) or \
            quality.get("correct_abstention_rate") != correct_abstentions / len(unanswerable):
        raise ValueError("Historical abstention rate differs")
    for field in ("attempted_cases", "completed_responses", "valid_responses"):
        if quality.get(field) != len(cases):
            raise ValueError("Historical response count differs")
    if any(quality.get(field) != 0 for field in ("invalid_outputs", "unavailable_cases")) or report.get("fallback_count") != 0:
        raise ValueError("Historical execution/fallback count differs")
    thresholds = benchmark["pre_registration"]["thresholds"]
    if report.get("configured_gates") != thresholds:
        raise ValueError("Historical thresholds were modified")
    failures = check_gates(report, **thresholds)
    if report.get("gate_failures") != failures or report.get("gates_passed") is not (not failures):
        raise ValueError("Historical gate outcome differs")
    return {"integrity": "verified", "historical_quality_status": "failed" if failures else "passed",
            "case_count": len(cases), "answerable_cases": len(answerable), "unanswerable_cases": len(unanswerable),
            "raw_exact_count": sum(row["selection_scores"]["exact_match"] == 1 for row in cases),
            "pipeline_exact_count": sum(row["end_to_end_scores"]["exact_match"] == 1 for row in cases),
            "complete_positive_context_count": sum(row["context_complete"] for row in answerable),
            "false_abstention_count": false_abstentions, "correct_abstention_count": correct_abstentions,
            "gate_failures": failures, "aggregate_float_absolute_tolerance": 1e-14,
            "float_roundoff_observed": quality["quality"] != means,
            "case_scores_compared_exactly": True, "new_model_inference": False}


def audit_original(root=ROOT):
    archive = root / ORIGINAL / "artifact.zip"
    if sha(archive) != ORIGINAL_SHA:
        raise ValueError("Original archive differs from the GitHub artifact digest")
    audit = read(root / ORIGINAL / "artifact-audit.json")
    with zipfile.ZipFile(archive) as source:
        if source.testzip() is not None or len(source.infolist()) != len({row.filename for row in source.infolist()}):
            raise ValueError("Corrupt or duplicate original archive members")
        members = {row.filename: hashlib.sha256(source.read(row)).hexdigest() for row in source.infolist()}
        if audit["files_sha256"] != members or audit["artifact_sha256"] != ORIGINAL_SHA:
            raise ValueError("Original artifact inventory differs")
        for path in sorted((root / PACKAGE).iterdir()):
            if path.is_file() and source.read((PACKAGE / path.name).as_posix()) != path.read_bytes():
                raise ValueError("Sealed input differs from the original evaluated bytes")
        benchmark = json.loads(source.read((PACKAGE / "benchmark.json").as_posix()))
        report = json.loads(source.read("build/isolated-rag/inference/live.json"))
        result = audit_recorded_cases(report, benchmark)
        result.update(archive_sha256=ORIGINAL_SHA, archive_file_count=len(members),
                      source_run_id=audit["run_id"], baseline_commit=audit["evaluated_implementation_commit"])
        return result


def verify_manifest(root=ROOT):
    manifest = read(root / MANIFEST)
    if manifest.get("schema") != "keum.rag_implementation_freeze.v1" or manifest.get("evaluation_role") != ROLE:
        raise ValueError("Expected the explicit exposed regression manifest")
    required = {"concept_engine/" + name for name in IMPLEMENTATION_FILES}
    if not required.issubset(manifest["implementation_files_sha256"]):
        raise ValueError("The complete selector implementation must be bound")
    for field in ("implementation_files_sha256", "historical_failure_files_sha256", "historical_evaluation_files_sha256",
                  "isolated_suite_files_sha256", "canonical_inputs_sha256_at_freeze"):
        expected = manifest[field]
        if {name: sha(root / name) for name in expected} != expected:
            raise ValueError("Frozen inputs or implementation changed: " + field)
    if digest(manifest["implementation_files_sha256"]) != manifest["implementation_digest_sha256"]:
        raise ValueError("Implementation digest differs")
    if sha(root / PREVIOUS) != manifest["previous_freeze_manifest_sha256"]:
        raise ValueError("Previous manifest changed")
    original = audit_original(root)
    return {"status": "verified", "evaluation_role": ROLE, "original": original,
            "independent_holdout": False, "manifest_sha256": sha(root / MANIFEST)}


def freeze(root=ROOT):
    """Create a new immutable checkpoint after the implementation is finalized."""
    if (root / MANIFEST).exists():
        raise ValueError("Do not overwrite a published implementation checkpoint")
    audit_original(root)
    previous = read(root / PREVIOUS)
    files = set(previous["implementation_files_sha256"]) | {
        "concept_engine/lexical_retrieval.py", "concept_engine/test_lexical_retrieval.py",
        "validation/rag_regression.py", "validation/test_rag_regression.py", ".github/workflows/rag-regression.yml",
        "validation/frozen_rag.py", "validation/test_frozen_rag.py", ".github/workflows/frozen-rag-next.yml"}
    hashes = {name: sha(root / name) for name in sorted(files)}
    failures = {**previous["historical_failure_files_sha256"],
                **{path.relative_to(root).as_posix(): sha(path) for path in sorted((root / ORIGINAL).iterdir()) if path.is_file()}}
    manifest = {**previous, "frozen_at": datetime.now(timezone.utc).isoformat(),
                "baseline_commit": "38368f319fe13aa6e53a0437b939e44410e0de07",
                "policy_version": POLICY_VERSION, "context_version": CONTEXT_VERSION,
                "retrieval_version": LEXICAL_VERSION,
                "implementation_files_sha256": hashes, "implementation_digest_sha256": digest(hashes),
                "previous_freeze_manifest": PREVIOUS.as_posix(), "previous_freeze_manifest_sha256": sha(root / PREVIOUS),
                "historical_failure_files_sha256": failures, "evaluation_role": ROLE,
                "isolated_suite_files_sha256": {path.relative_to(root).as_posix(): sha(path)
                                                for path in sorted((root / PACKAGE).iterdir()) if path.is_file()},
                "canonical_inputs_sha256_at_freeze": {name: sha(root / name) for name in ("data/catalog.json", "data/references.json")},
                "change_scope": "General bilingual field-weighted BM25, numeric/affix normalization, eight-record context, cross-language minimal-selection prompt, pinned standalone embeddings, deterministic float aggregation, separately audited exposed regression.",
                "runtime_identity": {"llm_model": DEFAULT_LLM_MODEL, "llm_digest": DEFAULT_LLM_DIGEST,
                                     "embedding": embedding_identity(),
                                     "lexical_evaluation_uses_embeddings": False},
                "validation": {"live_regression_status": "not_run_at_implementation_freeze",
                               "independent_human_validation": False,
                               "note": "Results belong to subsequent reports; a manifest is not evidence that quality gates pass."},
                "independent_evaluation_status": "The first AI-isolated 60-case run failed and is preserved; all later use of these questions is exposed regression."}
    write_new(root / MANIFEST, manifest)
    return verify_manifest(root)


def offline(output, root=ROOT):
    original = audit_original(root)
    benchmark = read(root / PACKAGE / "benchmark.json")
    report = evaluate(build(), benchmark, mode="offline", retrieval="lexical", k=8)
    report.update(evaluation_role=ROLE, independent_holdout=False,
                  comparison_scope="Only retrieval has run; no current model quality result exists in this report",
                  original_audit=original)
    write_new(output, report)
    return {"evaluation_role": ROLE, "case_count": report["case_count"],
            "original_complete_positive_context_count": original["complete_positive_context_count"],
            "current_complete_positive_context_count": sum(bool(row["expected_ids"]) and row["context_complete"] for row in report["cases"]),
            "retrieval": report["retrieval"], "new_model_inference": False}


def run(output, observed_metadata, root=ROOT):
    verified = verify_manifest(root)
    protocol = read(root / PACKAGE / "protocol.json")
    metadata = read(observed_metadata)
    identity = model_identity(metadata, protocol["model"])
    if identity["digest"] != protocol["model_digest"]:
        raise ValueError("Observed model differs from the frozen baseline model")
    output = Path(output).resolve()
    if output.exists():
        raise ValueError("A new regression requires a new output directory; preserve previous results")
    output.mkdir(parents=True)
    shutil.copyfile(observed_metadata, output / "observed-model-metadata.json")
    began = datetime.now(timezone.utc).isoformat()
    env = dict(os.environ, PYTHONPATH=str(root / "concept_engine"), KEUM_LLM_MODEL=protocol["model"], KEUM_LLM_RETRIES="0")
    command = [sys.executable, "concept_engine/evaluate_selection.py", "--benchmark", str(PACKAGE / "benchmark.json"),
               "--mode", "live", "--retrieval", protocol["retrieval"], "--k", str(protocol["k"]),
               "--preregistered-gates", "--model-metadata", str(output / "observed-model-metadata.json"),
               "--timeout", str(protocol["evaluation_timeout_seconds"]), "--request-timeout", "60",
               "--out", str(output / "live.json")]
    with (output / "evaluation.log").open("w", encoding="utf-8") as log:
        executed = subprocess.run(command, cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT)
    report = read(output / "live.json") if (output / "live.json").exists() else None
    replay, audit_error = None, None
    if report is not None:
        try:
            replay = verify_report(report, read(root / PACKAGE / "benchmark.json"), build(), protocol["thresholds"], "lexical")
        except (KeyError, ValueError, OSError) as exc:
            audit_error = str(exc)
    passed = executed.returncode == 0 and replay is not None and replay["gates_passed"] is True
    summary = {"schema": "keum.exposed-rag-regression.v1", "evaluation_role": ROLE,
               "started_at": began, "finished_at": datetime.now(timezone.utc).isoformat(),
               "checkout_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip(),
               "manifest_sha256": verified["manifest_sha256"], "original_archive_sha256": ORIGINAL_SHA,
               "original_quality_status": verified["original"]["historical_quality_status"],
               "exit_code": executed.returncode, "status": "passed" if passed else "failed",
               "recorded_response_audit": replay, "audit_error": audit_error,
               "model_identity": identity, "independent_holdout": False, "independent_human_validation": False,
               "new_model_inference": bool(report and (report.get("selection_quality") or {}).get("attempted_cases", 0)),
               "source_attribution_quality": "not_evaluated",
               "files_sha256": {path.name: sha(path) for path in sorted(output.iterdir()) if path.is_file()}}
    write_new(output / "summary.json", summary)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("audit-original", "freeze", "verify", "offline", "run"))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--observed-metadata", type=Path)
    args = parser.parse_args(argv)
    if args.action == "audit-original":
        result = audit_original()
    elif args.action == "freeze":
        result = freeze()
    elif args.action == "verify":
        result = verify_manifest()
    elif args.action == "offline":
        if args.output is None:
            parser.error("offline requires --output")
        result = offline(args.output)
    else:
        if args.output is None or args.observed_metadata is None:
            parser.error("run requires --output and --observed-metadata")
        result = run(args.output, args.observed_metadata)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(args.action == "run" and result["status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main())
