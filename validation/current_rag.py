"""Versioned current RAG regression after two preserved isolated-author failures.

Both suites are now exposed. Their original questions, labels, model identity
and quality gates remain byte-bound to the original GitHub artifacts. Historical
frozen harnesses are kept unchanged and are not used to verify current edits.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "concept_engine") not in sys.path:
    sys.path.insert(0, str(ROOT / "concept_engine"))

from evaluate_selection import (IMPLEMENTATION_FILES, build, digest, evaluate, model_identity,
                                validate_benchmark)
from knowledge_service.evaluation_acceptance import verify_report
from knowledge_service.runtime_state import (DEFAULT_LLM_DIGEST, DEFAULT_LLM_MODEL, DEFAULT_OLLAMA_IMAGE,
                                             GRAPH_INPUTS, audit_ollama_runtime_evidence, embedding_identity)
from lexical_retrieval import VERSION as LEXICAL_VERSION
from selection_policy import CONTEXT_VERSION, POLICY_VERSION
from validation.frozen_rag_archive import bounded_archive, canonical_path, strict_json
from validation.rag_regression import write_new

MANIFEST = Path("data/rag_selection_policy_freeze_2026-12-08-selector-v11-1.json")
V11_DEVELOPMENT_PARENT = Path("data/selector_v11_1_development_2026-12-08/parent-v11.json")
V11_DEVELOPMENT_PARENT_SHA256 = "ef93b2dbe730911521e20b942df17392b12e0e4ad44e5565b55b519665f0753e"
V11_FROZEN_PARENT = Path("data/rag_selection_policy_freeze_2026-12-08-selector-v11.json")
V11_FROZEN_PARENT_SHA256 = "2bae15be649083a49bb3ea15e3c485c43479eeb5afe41e2d37391b0abb235383"
PREVIOUS = Path("data/rag_selection_policy_freeze_2026-12-07-selector-v10.json")
PREVIOUS_SHA256 = "c86bbb90c97acccfec4cf3db0d824319d1f5f7b322ad5ddb0f4d6766e7286eee"
V9_MANIFEST = Path("data/rag_selection_policy_freeze_2026-12-06-selector-v9.json")
V9_MANIFEST_SHA256 = "f6376ef914191b414374dce87e5341e7d471eb76ef4b8e98acbd605875e727f2"
V8_MANIFEST = Path("data/rag_selection_policy_freeze_2026-12-06-selector-v8.json")
V8_MANIFEST_SHA256 = "053b5fdcfcefa36fa7da7ef8573467f3b10108d49c036abed997b73c505da4f6"
V7_MANIFEST = Path("data/rag_selection_policy_freeze_2026-12-06-selector-v7.json")
V7_MANIFEST_SHA256 = "4294c654c4107ccd000982580527742e97dd77e3e205cb8fa24e9eba73eb50d4"
V6_MANIFEST = Path("data/rag_selection_policy_freeze_2026-12-06-selector-v6.json")
V6_MANIFEST_SHA256 = "7a839df263bf1d0aef921df49a38d276bb1f265244e8c8a6505021a5e00b7147"
V5_MANIFEST = Path("data/rag_selection_policy_freeze_2026-12-06-selector-v5.json")
V5_MANIFEST_SHA256 = "59dea3ff2368f1d0afa8bc10e3737b38abe46f0186d1cd469c176ce67d7d0bea"
# These names always identify the v4 failures. Advancing PREVIOUS must never
# silently relabel those old reports as the immediately preceding release.
V4_MANIFEST = Path("data/rag_selection_policy_freeze_2026-12-06-evidence.json")
V4_MANIFEST_SHA256 = "9c8dd737a384114e6c516fca9e0f3cfebc3a2ebfe49d15be0beb00486e52f591"
V4_EVALUATION = Path("data/current_rag_ci_2026-12-06")
V4_EVALUATION_SHA256 = "c467f98a351b28e758aa420910f6323529bd75df9e4fd0daf30053bb99959f9a"
V4_EVALUATED_COMMIT = "134ce24b72a0ab1aff68c0ca59d4c3d244d73653"
V4_INTEGRATION = Path("data/current_validation_ci_2026-12-06/integration")
V4_INTEGRATION_SHA256 = "ebca5178d91f794bd767878c3fa0f374769a2d87cedf373ef8342c0ddf83c66f"
V6_BUNDLE = Path("data/selector_v6_ci_2026-12-06")
V6_BUNDLE_SHA256 = "7e405eb669a9ecaaf3de45c60948e6d453d6a23284a0ffa5cd5fca5a2f0a27a9"
V6_AUDIT = Path("data/selector_v6_bundle_audit_2026-12-06.json")
V6_AUDIT_SHA256 = "f5e3192b11a62709379af4a6ecde0bfe6be638f2cf7fa2a34d85cdd59470ced6"
V6_EVALUATED_COMMIT = "d534d4f095e4681945528d794307e7bf3229bb17"
V6_CHECKOUT_COMMIT = "b41759840ab6cb1c1e993b678b2af89489ab2925"
V7_BUNDLE = Path("data/selector_v7_ci_2026-12-06")
V7_BUNDLE_SHA256 = "f032a2e84b9a9531a8567c0cadc403fa82b600ab871c814ca740d273544c1afc"
V7_AUDIT = Path("data/selector_v7_bundle_audit_2026-12-06.json")
V7_AUDIT_SHA256 = "b083e08b9228e9c46fb96027b9834064cf9ec8e4cc88a44fde30fb4053b1add6"
V7_EVALUATED_COMMIT = "edde252a3b9002fc144b61bb2d6ec9536f06fac6"
V7_CHECKOUT_COMMIT = "80d4f195711365d3a331f036579a1d178b2a8f6e"
V8_BUNDLE = Path("data/selector_v8_ci_2026-12-06")
V8_BUNDLE_SHA256 = "ee2524041c94a130dc2aa490e9d82872b5d0cdef7cb9720d263511bd0538ed52"
V8_AUDIT = Path("data/selector_v8_bundle_audit_2026-12-06.json")
V8_AUDIT_SHA256 = "8c2d56cf94cdef6e71717199b4b3eea876789c693113c0f28faa648f39d3caaf"
V8_EVALUATED_COMMIT = "fb2082980ea4b4bccb9fab50098f627ae4582d57"
V8_CHECKOUT_COMMIT = "fafbdbeff99daad8172dd5dbb806eefe3df45afe"
# Historical passing gates do not imply error-free answers. Retain the v9
# eight-error and v10 seven-error results under their own original identities.
V9_BUNDLE = Path("data/selector_v9_ci_2026-12-07")
V9_BUNDLE_SHA256 = "2b581550b309dbecfbe2d9e271134e9d280885cecc8af31f85f23755fd454e4e"
V9_AUDIT = Path("data/selector_v9_bundle_audit_2026-12-07.json")
V9_AUDIT_SHA256 = "9d3b00c56d955c30c13c825080290586add8eb0f5b432f0063b882cf7f44f021"
V9_EVALUATED_COMMIT = "f0eee2609c56789bb31114daee69a0426ca10fe1"
V9_CHECKOUT_COMMIT = "2ede73da893abd6a2102fc99e6df597a81bc876f"
PREVIOUS_BUNDLE = Path("data/selector_v10_ci_2026-12-07")
PREVIOUS_BUNDLE_SHA256 = "d3d7e9130f0aca77eb61edf055b033eaefda289ea8de5025a7e2f27d637e4f18"
PREVIOUS_AUDIT = Path("data/selector_v10_bundle_audit_2026-12-07.json")
PREVIOUS_AUDIT_SHA256 = "b4a89b2fce0f25ad07821a5ef0e6c471db9093320f781d0c38fc7b876ab68c41"
PREVIOUS_EVALUATED_COMMIT = "9cc4f8b27161720d45e0638bfa0546e776990767"
PREVIOUS_CHECKOUT_COMMIT = "7904a9f13a3cb067a750032366db69b194a03218"
V10_RESIDUAL_REVIEW = Path("data/selector_v10_residual_review_2026-12-07")
V10_RESIDUAL_REVIEW_SHA256 = "2a9cf9924b3f5dbc0194b64191bc86c396f65c4d797a9bea99cc7a385367e057"
PROSPECTIVE_HOLDOUT = Path("data/rag_selection_holdout_v11_2026-12-08.json")
PROSPECTIVE_HOLDOUT_PACKAGE = Path("data/selector_v11_holdout_2026-12-08")
ROLE = "exposed_regression_after_two_isolated_failures"
SUITE_FILES = ("author-catalog.json", "benchmark.json", "declaration.json", "intake.json",
               "model-metadata.json", "protocol.json", "seal.json")
SUITES = {
    "bilingual_2026_12_04": {
        "package": "data/isolated_rag_2026-12-04",
        "archive": "data/rag_evaluation_runs/2026-12-04-isolated-original/artifact.zip",
        "archive_sha256": "9e3f2e79f9e7e28c3edb3d88abe96c5ba05aa84d83172652f87244e4efa516b6",
        "archive_size_bytes": 91323, "original_run_id": 47375147256,
        "original_report": "build/isolated-rag/inference/live.json",
        "original_summary": "build/isolated-rag/inference/summary.json",
    },
    "isolated_2026_12_06": {
        "package": "data/isolated_rag_2026-12-06",
        "archive": "data/isolated_rag_first_run_2026-12-06/artifact.zip",
        "archive_sha256": "4c85421b06e8d8814ef6c072292e63780471779e12cef1d60018375cc62e16ec",
        "archive_size_bytes": 94477, "original_run_id": 47672911019,
        "original_report": "build/frozen-rag/inference/live.json",
        "original_summary": "build/frozen-rag/inference/summary.json",
    },
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    return strict_json(Path(path).read_bytes())


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def checkout_sha(root):
    value = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    require(re.fullmatch(r"[0-9a-f]{40}", value) is not None, "A full checkout commit identity is required")
    return value


def previous_manifest(root):
    require(sha(root / PREVIOUS) == PREVIOUS_SHA256, "The published previous implementation checkpoint changed")
    previous = read(root / PREVIOUS)
    require(previous["previous_freeze_manifest"] == V9_MANIFEST.as_posix() and
            previous["previous_freeze_manifest_sha256"] == V9_MANIFEST_SHA256,
            "The published v10 checkpoint must retain its original v9 predecessor")
    require(sha(canonical_path(root, previous["previous_freeze_manifest"])) ==
            previous["previous_freeze_manifest_sha256"], "An earlier implementation checkpoint changed")
    for field in ("historical_manifest_files_sha256", "canonical_inputs_sha256_at_freeze"):
        for name, expected in previous.get(field, {}).items():
            require(sha(canonical_path(root, name)) == expected, "Previously bound checkpoint or canonical input changed: " + name)
    challenge = canonical_path(root, previous["challenge_path"])
    require(sha(challenge) == previous["challenge_file_sha256_announced_before_implementation"],
            "The previously announced challenge changed")
    return previous


def runtime_identity():
    return {"llm_model": DEFAULT_LLM_MODEL, "llm_digest": DEFAULT_LLM_DIGEST,
            "llm_runtime_image": DEFAULT_OLLAMA_IMAGE,
            "embedding": embedding_identity(), "lexical_evaluation_uses_embeddings": False}


def suite_contract(name, root=ROOT):
    require(name in SUITES, "Unknown exposed suite")
    source = SUITES[name]
    archive_path = canonical_path(root, source["archive"])
    require(archive_path.stat().st_size == source["archive_size_bytes"] and
            sha(archive_path) == source["archive_sha256"], "Original failed archive changed")
    files = bounded_archive(archive_path)
    bindings = {}
    for filename in SUITE_FILES:
        member = source["package"] + "/" + filename
        path = canonical_path(root, member)
        require(path.read_bytes() == files[member], "Sealed suite differs from original evaluated bytes: " + member)
        bindings[member] = sha(path)
    protocol = read(root / source["package"] / "protocol.json")
    benchmark = read(root / source["package"] / "benchmark.json")
    registration = benchmark["pre_registration"]
    require(protocol["case_count"] == len(benchmark["cases"]) == 60 and
            protocol["retrieval"] == registration["retrieval"] == "lexical" and
            protocol["k"] == registration["k"] == 8 and
            protocol["thresholds"] == registration["thresholds"], "Original complete evaluation contract changed")
    require(protocol["model"] == DEFAULT_LLM_MODEL and protocol["model_digest"] == DEFAULT_LLM_DIGEST and
            protocol["independent_human_validation"] is False and benchmark["independent_human_validation"] is False,
            "Original model identity or authorship scope changed")
    metadata = read(root / source["package"] / "model-metadata.json")
    require(model_identity(metadata, protocol["model"])["digest"] == protocol["model_digest"],
            "Sealed model metadata differs from the original protocol")
    original = strict_json(files[source["original_report"]])
    original_summary = strict_json(files[source["original_summary"]])
    require(original["gates_passed"] is False and original_summary["status"] == "failed",
            "The two original quality failures must remain explicit")
    require(original["configured_gates"] == protocol["thresholds"], "Original thresholds differ from sealed protocol")
    return {"suite": name, "package": source["package"], "benchmark": source["package"] + "/benchmark.json",
            "protocol": source["package"] + "/protocol.json",
            "model_metadata": source["package"] + "/model-metadata.json", "case_count": 60,
            "files_sha256": bindings, "thresholds": protocol["thresholds"], "retrieval": "lexical", "k": 8,
            "model": protocol["model"], "model_digest": protocol["model_digest"],
            "evaluation_timeout_seconds": protocol["evaluation_timeout_seconds"],
            "request_timeout_seconds": protocol.get("request_timeout_seconds", 60),
            "original_run_id": source["original_run_id"], "original_archive": source["archive"],
            "original_archive_sha256": source["archive_sha256"], "original_quality_status": "failed",
            "original_gate_failures": original["gate_failures"], "evaluation_role": ROLE,
            "independent_holdout": False, "independent_human_validation": False}


def implementation_files(root, previous):
    paths = set(previous["implementation_files_sha256"])
    for directory in ("concept_engine", "knowledge_service", "validation", "evidence_tools", "web_support"):
        paths.update(path.relative_to(root).as_posix() for path in (root / directory).rglob("*.py") if path.is_file())
    paths.update(path.relative_to(root).as_posix() for path in (root / ".github/workflows").glob("*") if path.is_file())
    paths.update({"validation/current_rag.py", "validation/test_current_rag.py"})
    return {name: sha(canonical_path(root, name)) for name in sorted(paths)}


def original_v4_exposed_evaluation(root):
    """Verify the complete saved v4 evaluation without re-scoring it with a later selector.

    Both ZIPs and their original-source replays are anchored by the snapshot
    manifest. Historical model errors and budget failure remain explicit.
    """
    directory = root / V4_EVALUATION
    require(sha(directory / "manifest.json") == V4_EVALUATION_SHA256,
            "The published-implementation evaluation snapshot manifest changed")
    manifest = read(directory / "manifest.json")
    require(manifest["schema"] == "keum.current-rag-ci-archive.v1" and manifest["status"] == "complete" and
            manifest["integrity_status"] == "verified" and manifest["quality_status"] == "failed" and
            manifest["head_sha"] == V4_EVALUATED_COMMIT and manifest["run_id"] == 47676281535 and
            manifest["run_attempt"] == 1 and manifest["workflow_conclusion"] == "failure" and
            manifest["freeze_manifest"] == V4_MANIFEST.as_posix() and manifest["freeze_manifest_sha256"] == V4_MANIFEST_SHA256,
            "The preceding exposed failures and their source checkpoint must remain explicit")
    require(manifest["evaluation_role"] == ROLE and manifest["independent_holdout"] is False and
            manifest["independent_human_validation"] is False and set(manifest["suites"]) == set(SUITES),
            "The preceding evaluation scope changed")
    names = {path.relative_to(directory).as_posix() for path in directory.rglob("*")
             if path.is_file() and path != directory / "manifest.json"}
    require(names == set(manifest["files_sha256"]), "The complete preceding evaluation file set changed")
    for name, expected in manifest["files_sha256"].items():
        require(sha(canonical_path(directory, name)) == expected, "Previously captured exposed evaluation changed: " + name)
    for name, result in manifest["suites"].items():
        package = directory / name
        require(result["directory"] == name and result["quality_status"] == "failed" and result["job_conclusion"] == "failure",
                "A preceding matrix failure was relabelled")
        archive = package / "artifact.zip"
        require(archive.stat().st_size == result["artifact_size_bytes"] and sha(archive) == result["artifact_sha256"],
                "A preceding matrix artifact changed")
        files = bounded_archive(archive)
        prefix = "build/current-rag/inference/"
        for filename in ("live.json", "summary.json", "observed-model-metadata.json"):
            require((package / filename).read_bytes() == files[prefix + filename], "Preceding readable report differs from original ZIP")
        require(files[V4_MANIFEST.as_posix()] == (root / V4_MANIFEST).read_bytes(), "Preceding ZIP freeze binding differs")
        summary, replay = read(package / "summary.json"), read(package / "baseline-replay.json")
        protocol = read(root / SUITES[name]["package"] / "protocol.json")
        require(summary["status"] == "failed" and summary["configured_gates"] == protocol["thresholds"] and
                summary["recorded_response_audit"]["gates_passed"] is False and summary["audit_error"] is None,
                "Preceding failed gates changed")
        require(replay["status"] == "verified" and replay["source_commit"] == V4_EVALUATED_COMMIT and
                replay["source_snapshot"] == "fresh_git_archive_no_replacement_objects" and
                replay["recorded_response_audit"] == summary["recorded_response_audit"] and
                replay["new_model_inference"] is False,
                "Historical replay must retain the original evaluated implementation")
    return {"directory": V4_EVALUATION.as_posix(), "manifest_sha256": V4_EVALUATION_SHA256,
            "source_commit": V4_EVALUATED_COMMIT, "run_id": manifest["run_id"],
            "workflow_conclusion": "failure", "quality_status": "failed", "suites": manifest["suites"],
            "verification_scope": "pinned_complete_snapshot_and_original_source_replay_record_not_rescored_with_current_code"}


def original_v4_integration_evaluation(root):
    """Keep the original v4 integration raw-model failures and complete archive."""
    directory = root / V4_INTEGRATION
    require(sha(directory / "manifest.json") == V4_INTEGRATION_SHA256,
            "The preceding integration snapshot manifest changed")
    manifest = read(directory / "manifest.json")
    require(manifest["schema"] == "keum.current-integration-ci-evidence.v1" and
            manifest["status"] == "failed_quality_result_preserved_and_verified" and
            manifest["evidence_integrity_status"] == "verified" and
            manifest["head_sha"] == V4_EVALUATED_COMMIT and manifest["run_id"] == 47676281517 and
            manifest["workflow_conclusion"] == manifest["job_conclusion"] == "failure" and
            manifest["acceptance_status"] == "diagnostic_failure" and manifest["accepted"] is False and
            manifest["freeze_manifest_file_sha256"] == V4_MANIFEST_SHA256,
            "The preceding integration quality failure must remain explicit")
    names = {path.relative_to(directory).as_posix() for path in directory.rglob("*")
             if path.is_file() and path != directory / "manifest.json"}
    require(names == set(manifest["files_sha256"]), "The complete preceding integration file set changed")
    for name, expected in manifest["files_sha256"].items():
        require(sha(canonical_path(directory, name)) == expected, "Previously captured integration evidence changed: " + name)
    require(manifest["artifact_id"] == 15999519922 and sha(directory / "artifact.zip") == manifest["archive_sha256"] and
            manifest["archive_sha256"] == "f2d536123c7ea46db67813fd89a8b88df75e07fff2f24bbff7d0f1d9ff729fee" and
            (directory / "artifact.zip").stat().st_size == manifest["archive_size_bytes"],
            "The preceding complete integration artifact changed")
    replay = manifest["recorded_response_replay"]
    require(replay["source_commit"] == V4_EVALUATED_COMMIT and replay["status"] == "exact_match" and
            replay["new_model_inference"] is False and manifest["independent_holdout"] is False and
            manifest["independent_human_validation"] is False,
            "Preceding integration replay source or evaluation scope changed")
    return {"directory": V4_INTEGRATION.as_posix(), "manifest_sha256": V4_INTEGRATION_SHA256,
            "source_commit": V4_EVALUATED_COMMIT, "run_id": manifest["run_id"],
            "workflow_conclusion": "failure", "acceptance_status": "diagnostic_failure", "accepted": False,
            "artifact_sha256": manifest["archive_sha256"], "diagnostic_failures": manifest["diagnostic_failures"],
            "verification_scope": "pinned_complete_snapshot_and_original_source_replay_record_not_rescored_with_current_code"}


def original_v6_ci_evaluation(root):
    """Bind the complete v6 CI package and its exact-evaluated-source replay.

    V6 passed both exposed 60-case suites but failed the fixture and challenge
    false-abstention gates. The audit was produced by replaying the recorded
    responses with d534d4f, not with this selector. Its immutable record is
    checked here; the separate evidence workflow can repeat that source replay.
    """
    from evidence_tools.bundle import file_inventory

    directory = root / V6_BUNDLE
    require(sha(directory / "bundle.json") == V6_BUNDLE_SHA256,
            "The complete preceding v6 evidence bundle changed")
    require(sha(root / V6_AUDIT) == V6_AUDIT_SHA256,
            "The preceding v6 exact-source audit changed")
    bundle, audit = read(directory / "bundle.json"), read(root / V6_AUDIT)
    require(bundle["schema"] == "keum.ci-evidence-bundle.v1" and
            bundle["repository"] == "kotenev/keum-3d-vr" and
            bundle["head_sha"] == V6_EVALUATED_COMMIT and
            bundle["checkout_sha"] == V6_CHECKOUT_COMMIT,
            "The preceding v6 source commit or complete evidence identity changed")
    require(file_inventory(directory) == bundle["files_sha256"],
            "The complete preceding v6 evidence file set or bytes changed")
    require(audit["schema"] == "keum.ci-evidence-bundle-audit.v1" and
            audit["status"] == "retained_evidence_verified" and
            audit["head_sha"] == bundle["head_sha"] and
            audit["head_tree_sha"] == bundle["head_tree_sha"] and
            audit["checkout_sha"] == bundle["checkout_sha"] and
            audit["new_model_inference"] is False and
            audit["new_browser_execution"] is False and audit["new_kernel_execution"] is False and
            audit["git_replacement_objects_disabled"] is True and
            audit["network_and_child_process_calls_allowed_in_replay"] is False and
            audit["independent_human_validation"] is False,
            "The preceding v6 replay source or verification scope changed")
    require(audit["ci_workflow_status"] == audit["model_quality_status"] == "failed" and
            audit["complete_model_report_coverage"] is True and
            audit["failed_model_sources"] == audit["model_quality_failures"] == ["integration"],
            "The preceding v6 integration failure must remain explicit")
    required_sources = {"concept", "reconstruction", "mkdocs", "lean", "offline-webxr",
                        "first-isolated-replay", "evidence-audit", "complete-preserved-evidence", "rag", "integration"}
    source_names = [source["name"] for source in bundle["sources"]]
    require(len(source_names) == len(set(source_names)) and set(source_names) ==
            set(audit["sources"]) == required_sources,
            "A preceding v6 workflow or its failure was omitted")
    for source in bundle["sources"]:
        observed = audit["sources"][source["name"]]
        require(observed["run_id"] == source["run_id"] and
                observed["run_attempt"] == source["run_attempt"] == 1 and
                observed["workflow_conclusion"] == source["conclusion"] ==
                ("failure" if source["name"] == "integration" else "success"),
                "A preceding v6 workflow outcome was relabelled")
    reports = {report["name"]: report for report in bundle["reports"]}
    require(len(reports) == len(bundle["reports"]) and set(reports) == set(audit["results"]) and
            set(SUITES).issubset(reports) and "integration" in reports,
            "A preceding v6 model report or its failed integration was omitted")
    for name, expected_raw, expected_pipeline in (("bilingual_2026_12_04", 58, 58),
                                                   ("isolated_2026_12_06", 51, 53)):
        descriptor = reports[name]
        require(descriptor["kind"] == "rag" and descriptor["source"] == "rag" and descriptor["suite"] == name,
                "A preceding v6 exposed suite was replaced")
        summary = read(canonical_path(directory, descriptor["summary"]))
        result = audit["results"][name]
        require(summary["manifest"] == V6_MANIFEST.as_posix() and summary["manifest_sha256"] == V6_MANIFEST_SHA256 and
                summary["checkout_sha"] == V6_CHECKOUT_COMMIT and summary["status"] == "passed" and
                summary["process_exit_code"] == 0 and summary["audit_error"] is None and
                summary["independent_holdout"] is False and summary["independent_human_validation"] is False and
                summary["new_model_inference"] is True and
                result == dict(summary["recorded_response_audit"], independent_holdout=False,
                               independent_human_validation=False),
                "The preceding v6 suite result differs from its original inference or replay")
        require(result["case_count"] == result["raw_completed_count"] == 60 and
                result["raw_exact_count"] == expected_raw and result["pipeline_exact_count"] == expected_pipeline and
                result["gates_passed"] is True and result["gate_failures"] == [] and
                result["configured_gates"] == read(root / SUITES[name]["package"] / "protocol.json")["thresholds"],
                "The preceding v6 complete suite outcomes or original gates changed")
    descriptor, integration = reports["integration"], audit["results"]["integration"]
    require(descriptor["kind"] == descriptor["source"] == "integration",
            "The preceding v6 integration report was replaced")
    acceptance = read(canonical_path(directory, descriptor["acceptance"]))
    acceptance.pop("observed_at_utc", None)
    require(integration == acceptance and integration["status"] == "diagnostic_failure" and
            integration["accepted"] is False and integration["execution_failures"] == [] and
            integration["diagnostic_failures"] ==
            ["fixture: false abstention rate = 0.1667, required max 0.1000",
             "challenge: false abstention rate = 0.2917, required max 0.1000"] and
            set(integration["suites"]) == {"fixture", "holdout", "challenge"},
            "The preceding v6 challenge failure must match the captured strict acceptance")
    challenge = integration["suites"]["challenge"]
    require(challenge["case_count"] == 36 and challenge["raw_completed_count"] == 35 and
            challenge["gates_passed"] is False and challenge["false_abstention_rate"] == 7 / 24 and
            challenge["configured_gates"]["max_false_abstention_rate"] == 0.1 and
            integration["suites"]["fixture"]["gates_passed"] is False and
            integration["suites"]["fixture"]["false_abstention_rate"] == 4 / 24 and
            integration["suites"]["holdout"]["gates_passed"] is True,
            "The preceding v6 challenge quality failure or denominator changed")
    return {"directory": V6_BUNDLE.as_posix(), "bundle_sha256": V6_BUNDLE_SHA256,
            "audit": V6_AUDIT.as_posix(), "audit_sha256": V6_AUDIT_SHA256,
            "source_commit": V6_EVALUATED_COMMIT, "checkout_commit": V6_CHECKOUT_COMMIT,
            "integrity_status": "verified", "quality_status": "failed", "complete_model_report_coverage": True,
            "workflow_conclusions": {name: result["workflow_conclusion"] for name, result in audit["sources"].items()},
            "suites": {name: audit["results"][name] for name in SUITES}, "integration": integration,
            "verification_scope": "pinned_complete_v6_snapshot_and_exact_evaluated_source_replay_record_not_rescored_with_current_code"}


def _retained_ci_evaluation(root, *, version, manifest_path, manifest_sha256,
                            bundle_path, bundle_sha256, audit_path, audit_sha256,
                            evaluated_commit, checkout_commit):
    """Reconcile a pinned historical snapshot with its original exact-source audit.

    This records the actual suite and integration outcomes, including failures.
    Advancing the current selector never rescores or relabels the old responses.
    """
    require(all(re.fullmatch(r"[0-9a-f]{64}", value) for value in (bundle_sha256, audit_sha256)),
            f"The complete {version} bundle and audit identities are pending original CI completion")
    from evidence_tools.bundle import file_inventory

    directory = root / bundle_path
    require(sha(directory / "bundle.json") == bundle_sha256,
            f"The complete preceding {version} evidence bundle changed")
    require(sha(root / audit_path) == audit_sha256,
            f"The preceding {version} exact-source audit changed")
    bundle, audit = read(directory / "bundle.json"), read(root / audit_path)
    require(bundle["schema"] == "keum.ci-evidence-bundle.v1" and
            bundle["repository"] == "kotenev/keum-3d-vr" and
            bundle["head_sha"] == evaluated_commit and
            bundle["checkout_sha"] == checkout_commit,
            f"The preceding {version} source commit or complete evidence identity changed")
    require(file_inventory(directory) == bundle["files_sha256"],
            f"The complete preceding {version} evidence file set or bytes changed")
    require(audit["schema"] == "keum.ci-evidence-bundle-audit.v1" and
            audit["status"] == "retained_evidence_verified" and
            all(audit[field] == bundle[field] for field in ("head_sha", "head_tree_sha", "checkout_sha")) and
            all(audit[field] is False for field in ("new_model_inference", "new_browser_execution",
                "new_kernel_execution", "network_and_child_process_calls_allowed_in_replay", "independent_human_validation")) and
            audit["git_replacement_objects_disabled"] is True,
            f"The preceding {version} replay source or verification scope changed")
    required_sources = {"concept", "reconstruction", "mkdocs", "lean", "offline-webxr",
                        "first-isolated-replay", "evidence-audit", "complete-preserved-evidence", "rag", "integration"}
    source_names = [source["name"] for source in bundle["sources"]]
    require(len(source_names) == len(set(source_names)) and set(source_names) == set(audit["sources"]) == required_sources,
            f"A preceding {version} workflow or its failure was omitted")
    for source in bundle["sources"]:
        observed = audit["sources"][source["name"]]
        require(observed["run_id"] == source["run_id"] and
                observed["run_attempt"] == source["run_attempt"] and
                observed["workflow_conclusion"] == source["conclusion"],
                f"A preceding {version} workflow outcome was relabelled")
    reports = {report["name"]: report for report in bundle["reports"]}
    require(len(reports) == len(bundle["reports"]) and set(reports) == set(audit["results"]) and
            set(SUITES).issubset(reports) and "integration" in reports,
            f"A preceding {version} model report or its integration result was omitted")
    for name in SUITES:
        descriptor, result = reports[name], audit["results"][name]
        require(descriptor["kind"] == "rag" and descriptor["source"] == "rag" and descriptor["suite"] == name,
                f"A preceding {version} exposed suite was replaced")
        summary = read(canonical_path(directory, descriptor["summary"]))
        require(summary["manifest"] == manifest_path.as_posix() and summary["manifest_sha256"] == manifest_sha256 and
                summary["checkout_sha"] == checkout_commit and summary["audit_error"] is None and
                summary["independent_holdout"] is False and summary["independent_human_validation"] is False and
                summary["new_model_inference"] is True and
                result == dict(summary["recorded_response_audit"], independent_holdout=False,
                               independent_human_validation=False),
                f"The preceding {version} suite result differs from its original inference or replay")
        require(result["case_count"] == 60 and
                result["configured_gates"] == read(root / SUITES[name]["package"] / "protocol.json")["thresholds"] and
                summary["process_exit_code"] == (0 if result["gates_passed"] else 1) and
                summary["status"] == ("passed" if result["gates_passed"] else "failed"),
                f"The preceding {version} complete suite outcome or original gates changed")
    descriptor, integration = reports["integration"], audit["results"]["integration"]
    require(descriptor["kind"] == descriptor["source"] == "integration",
            f"The preceding {version} integration report was replaced")
    acceptance = read(canonical_path(directory, descriptor["acceptance"]))
    acceptance.pop("observed_at_utc", None)
    require(integration == acceptance and set(integration["suites"]) == {"fixture", "holdout", "challenge"},
            f"The preceding {version} integration differs from its captured acceptance")
    model_reports = [report for report in bundle["reports"] if report["kind"] in {"rag", "integration"}]
    require(len(model_reports) == 3 and audit["complete_model_report_coverage"] is True,
            f"The preceding {version} full model report coverage changed")
    failed_reports = sorted(report["name"] for report in model_reports
                      if audit["results"][report["name"]].get("gates_passed") is False or
                      audit["results"][report["name"]].get("accepted") is False)
    failed_sources = sorted({report["source"] for report in model_reports
                             if audit["sources"][report["source"]]["workflow_conclusion"] != "success"})
    require(audit["model_quality_failures"] == failed_reports and audit["failed_model_sources"] == failed_sources and
            audit["model_quality_status"] == ("failed" if failed_reports or failed_sources else "passed") and
            audit["ci_workflow_status"] == ("passed" if all(source["conclusion"] == "success" for source in bundle["sources"])
                                             else "failed"),
            f"The preceding {version} model or workflow quality outcome was relabelled")
    return {"directory": bundle_path.as_posix(), "bundle_sha256": bundle_sha256,
            "audit": audit_path.as_posix(), "audit_sha256": audit_sha256,
            "source_commit": evaluated_commit, "checkout_commit": checkout_commit,
            "integrity_status": "verified", "quality_status": audit["model_quality_status"],
            "complete_model_report_coverage": True,
            "workflow_conclusions": {name: result["workflow_conclusion"] for name, result in audit["sources"].items()},
            "suites": {name: audit["results"][name] for name in SUITES}, "integration": integration,
            "verification_scope": f"pinned_complete_{version}_snapshot_and_exact_evaluated_source_replay_record_not_rescored_with_current_code"}

def original_v7_ci_evaluation(root):
    """Retain v7 under its own fixed identity after advancing the predecessor."""
    return _retained_ci_evaluation(root, version="v7", manifest_path=V7_MANIFEST,
        manifest_sha256=V7_MANIFEST_SHA256, bundle_path=V7_BUNDLE, bundle_sha256=V7_BUNDLE_SHA256,
        audit_path=V7_AUDIT, audit_sha256=V7_AUDIT_SHA256,
        evaluated_commit=V7_EVALUATED_COMMIT, checkout_commit=V7_CHECKOUT_COMMIT)


def original_v8_ci_evaluation(root):
    """Keep the original v8 quality failures after the passing v9 checkpoint."""
    return _retained_ci_evaluation(root, version="v8", manifest_path=V8_MANIFEST,
        manifest_sha256=V8_MANIFEST_SHA256, bundle_path=V8_BUNDLE, bundle_sha256=V8_BUNDLE_SHA256,
        audit_path=V8_AUDIT, audit_sha256=V8_AUDIT_SHA256,
        evaluated_commit=V8_EVALUATED_COMMIT, checkout_commit=V8_CHECKOUT_COMMIT)


def original_v9_ci_evaluation(root):
    """Retain the passing v9 gates and its eight original pipeline errors."""
    return _retained_ci_evaluation(root, version="v9", manifest_path=V9_MANIFEST,
        manifest_sha256=V9_MANIFEST_SHA256, bundle_path=V9_BUNDLE, bundle_sha256=V9_BUNDLE_SHA256,
        audit_path=V9_AUDIT, audit_sha256=V9_AUDIT_SHA256,
        evaluated_commit=V9_EVALUATED_COMMIT, checkout_commit=V9_CHECKOUT_COMMIT)


def previous_ci_evaluation(root):
    """Retain complete observed v10 results without re-scoring them with v11."""
    return _retained_ci_evaluation(root, version="v10", manifest_path=PREVIOUS,
        manifest_sha256=PREVIOUS_SHA256, bundle_path=PREVIOUS_BUNDLE, bundle_sha256=PREVIOUS_BUNDLE_SHA256,
        audit_path=PREVIOUS_AUDIT, audit_sha256=PREVIOUS_AUDIT_SHA256,
        evaluated_commit=PREVIOUS_EVALUATED_COMMIT, checkout_commit=PREVIOUS_CHECKOUT_COMMIT)


def development_parent_v11(root):
    """Bind the observed v11 checkpoint without relabelling older history.

    The v10 reference remains the baseline of the existing immutable protocols.
    The development parent and its subsequent fresh CI are recorded separately.
    """
    require(re.fullmatch(r"[0-9a-f]{64}", V11_DEVELOPMENT_PARENT_SHA256) is not None,
            "Awaiting complete original v11 CI before freezing its successor")
    path = canonical_path(root, V11_DEVELOPMENT_PARENT.as_posix())
    require(sha(path) == V11_DEVELOPMENT_PARENT_SHA256, "Original v11 development-parent declaration changed")
    parent = read(path)
    require(parent["schema"] == "keum.selector-v11-development-parent.v1" and
            parent["source_commit"] == "2c006819d2adb93c87b1c84e4ff1c40c4566c1c9" and
            parent["source_tree"] == "3db73cfa386279a8bec07f582da6627d51cac0be" and
            parent["source_audit_status"] == "verified" and parent["case_count"] == 216 and
            parent["independent_human_validation"] is False and parent["new_holdout_evaluated"] is False,
            "Original v11 source, completeness or evaluation role changed")
    require(parent["files_sha256"].get(V11_FROZEN_PARENT.as_posix()) == V11_FROZEN_PARENT_SHA256,
            "Original v11 implementation checkpoint is missing or changed")
    for name, expected in parent["files_sha256"].items():
        require(sha(canonical_path(root, name)) == expected, "Previously observed v11 evidence changed: " + name)
    return parent


def historical_bindings(root, previous):
    failures = dict(previous["historical_failure_files_sha256"])
    evaluations = dict(previous["historical_evaluation_files_sha256"])
    for name, expected in {**failures, **evaluations}.items():
        require(sha(canonical_path(root, name)) == expected, "Previously preserved evidence changed: " + name)
    for source in SUITES.values():
        directory = root / Path(source["archive"]).parent
        for path in sorted(directory.rglob("*")):
            if path.is_file():
                failures[path.relative_to(root).as_posix()] = sha(path)
    original_v4 = original_v4_exposed_evaluation(root)
    original_v4_integration = original_v4_integration_evaluation(root)
    original_v6 = original_v6_ci_evaluation(root)
    original_v7 = original_v7_ci_evaluation(root)
    original_v8 = original_v8_ci_evaluation(root)
    original_v9 = original_v9_ci_evaluation(root)
    preceding = previous_ci_evaluation(root)
    # This review was published after the v10 freeze. Anchor its initial
    # complete inventory before first including it in a v11 checkpoint.
    residual_inventory = {path.relative_to(root / V10_RESIDUAL_REVIEW).as_posix(): sha(path)
                          for path in sorted((root / V10_RESIDUAL_REVIEW).rglob("*")) if path.is_file()}
    require(digest(residual_inventory) == V10_RESIDUAL_REVIEW_SHA256,
            "The published complete v10 residual review changed")
    for directory in (V4_EVALUATION, V4_INTEGRATION, V7_BUNDLE, V8_BUNDLE, V9_BUNDLE, PREVIOUS_BUNDLE, V10_RESIDUAL_REVIEW):
        for path in sorted((root / directory).rglob("*")):
            if path.is_file():
                name = path.relative_to(root).as_posix()
                evaluations[name] = sha(canonical_path(root, name))
    evaluations[V7_AUDIT.as_posix()] = sha(root / V7_AUDIT)
    evaluations[V8_AUDIT.as_posix()] = sha(root / V8_AUDIT)
    evaluations[V9_AUDIT.as_posix()] = sha(root / V9_AUDIT)
    evaluations[PREVIOUS_AUDIT.as_posix()] = sha(root / PREVIOUS_AUDIT)
    development_parent = development_parent_v11(root)
    evaluations.update(development_parent["files_sha256"])
    evaluations[V11_DEVELOPMENT_PARENT.as_posix()] = V11_DEVELOPMENT_PARENT_SHA256
    old_manifests = {path.relative_to(root).as_posix(): sha(path)
                     for path in sorted((root / "data").glob("rag_selection_policy_freeze_*.json"))
                     if path.relative_to(root) != MANIFEST}
    require(PREVIOUS.as_posix() in old_manifests and
            "data/rag_selection_policy_freeze_2026-12-04-attribution.json" in old_manifests,
            "Both prior implementation checkpoints are required")
    return failures, evaluations, old_manifests, original_v4, original_v4_integration, original_v6, original_v7, original_v8, original_v9, preceding, development_parent


def prospective_holdout_bindings(root):
    """Freeze this unrun draft as a draft; a reviewed release uses new files."""
    benchmark = read(root / PROSPECTIVE_HOLDOUT)
    require(benchmark.get("evaluation_status") == "blocked_pending_independent_gold_review_and_implementation_freeze"
            and benchmark.get("independent_human_validation") is False
            and benchmark.get("independent_holdout") is False,
            "The published prospective draft must not be relabelled as reviewed or evaluated")
    paths = [root / PROSPECTIVE_HOLDOUT]
    paths.extend(path for path in (root / PROSPECTIVE_HOLDOUT_PACKAGE).rglob("*") if path.is_file())
    return {path.relative_to(root).as_posix(): sha(canonical_path(root, path.relative_to(root).as_posix()))
            for path in sorted(paths)}


def freeze(root=ROOT):
    root = Path(root).resolve()
    require(not (root / MANIFEST).exists(), "Never overwrite a published implementation checkpoint")
    previous = previous_manifest(root)
    contracts = {name: suite_contract(name, root) for name in SUITES}
    graph = build()
    for contract in contracts.values():
        validate_benchmark(read(root / contract["benchmark"]), graph)
    bindings = implementation_files(root, previous)
    failures, evaluations, checkpoints, original_v4, original_v4_integration, original_v6, original_v7, original_v8, original_v9, preceding, development_parent = historical_bindings(root, previous)
    inherited = {key: value for key, value in previous.items()
                 if key not in {"previous_exposed_evaluation", "previous_integration_evaluation"}}
    manifest = {**inherited, "schema": "keum.rag_implementation_freeze.v1",
                "frozen_at": datetime.now(timezone.utc).isoformat(), "baseline_commit": checkout_sha(root),
                "baseline_commit_scope": "Parent checkout at freeze; the finalized working-tree implementation is identified by its complete file bindings",
                "evaluation_role": ROLE, "policy_version": POLICY_VERSION, "context_version": CONTEXT_VERSION,
                "retrieval_version": LEXICAL_VERSION, "implementation_files_sha256": bindings,
                "implementation_digest_sha256": digest(bindings),
                "previous_freeze_manifest": PREVIOUS.as_posix(), "previous_freeze_manifest_sha256": sha(root / PREVIOUS),
                "historical_failure_files_sha256": failures, "historical_evaluation_files_sha256": evaluations,
                "historical_manifest_files_sha256": checkpoints,
                "original_v4_exposed_evaluation": original_v4,
                "original_v4_integration_evaluation": original_v4_integration,
                "original_v6_ci_evaluation": original_v6,
                "original_v7_ci_evaluation": original_v7,
                "original_v8_ci_evaluation": original_v8,
                "original_v9_ci_evaluation": original_v9,
                "previous_ci_evaluation": preceding,
                "previous_ci_evaluation_scope": "retained_v10_reference_for_original_immutable_protocols",
                "development_parent_v11": development_parent,
                "development_parent_declaration_sha256": V11_DEVELOPMENT_PARENT_SHA256,
                "isolated_suite_files_sha256": {name: value for contract in contracts.values() for name, value in contract["files_sha256"].items()},
                "canonical_inputs_sha256_at_freeze": {name: sha(canonical_path(root, name)) for name in GRAPH_INPUTS},
                "suites": contracts, "independent_holdout": False, "independent_human_validation": False,
                "prospective_holdout_files_sha256": prospective_holdout_bindings(root),
                "prospective_holdout_status": "unrun_draft_pending_independent_gold_review",
                "implementer_had_read_challenge_cases_at_freeze": True,
                "change_scope": "Selector v11.1 follows the separately preserved v11 CI false abstention on an explicit two-entry glossary lookup. It requires unique complete title aliases across the registry name scope, both visible records, and each record's own affirmative editorial-category heading. Retrieval order, historical questions, gold, runtime, model, budgets and gates are unchanged. The original v11 checkpoint, fresh CI and registered v10/v11 repeat series retain their own source identities; none are reclassified as v11.1 experiments. The prospective bilingual holdout remains unscored and pending independent human review. Implementer exposure to its proposed questions and AI review is acknowledged before this follow-up change.",
                "runtime_identity": runtime_identity(),
                "validation": {"live_regression_status": "not_run_at_implementation_freeze", "independent_human_validation": False},
                "independent_evaluation_status": "Both first isolated-author evaluations failed; their original artifacts, gold and gates are preserved. All current uses are exposed regressions."}
    write_new(root / MANIFEST, manifest)
    return verify(root)


def verify(root=ROOT):
    root = Path(root).resolve()
    manifest, previous = read(root / MANIFEST), previous_manifest(root)
    require(manifest["schema"] == "keum.rag_implementation_freeze.v1" and manifest["evaluation_role"] == ROLE and
            manifest["independent_holdout"] is False and manifest["independent_human_validation"] is False,
            "Current regression requires the explicit exposed role")
    require(manifest["implementer_had_read_challenge_cases_at_freeze"] is True and
            manifest["challenge_path"] == previous["challenge_path"] and
            manifest["challenge_file_sha256_announced_before_implementation"] ==
            previous["challenge_file_sha256_announced_before_implementation"], "Challenge history or exposure changed")
    require(manifest["policy_version"] == POLICY_VERSION and manifest["context_version"] == CONTEXT_VERSION and
            manifest["retrieval_version"] == LEXICAL_VERSION and manifest["runtime_identity"] == runtime_identity(),
            "Current runtime or policy identity differs from freeze")
    require(manifest["validation"] == {"live_regression_status": "not_run_at_implementation_freeze",
            "independent_human_validation": False}, "A freeze is not evidence that the current live regression passed")
    require(manifest["previous_freeze_manifest"] == PREVIOUS.as_posix() and
            manifest["previous_freeze_manifest_sha256"] == sha(root / PREVIOUS), "Previous implementation checkpoint changed")
    bindings = implementation_files(root, previous)
    require(bindings == manifest["implementation_files_sha256"] and digest(bindings) == manifest["implementation_digest_sha256"],
            "Current implementation, helper, test or workflow differs from freeze")
    failures, evaluations, checkpoints, original_v4, original_v4_integration, original_v6, original_v7, original_v8, original_v9, preceding, development_parent = historical_bindings(root, previous)
    require(failures == manifest["historical_failure_files_sha256"] and
            evaluations == manifest["historical_evaluation_files_sha256"] and
            checkpoints == manifest["historical_manifest_files_sha256"] and
            original_v4 == manifest["original_v4_exposed_evaluation"] and
            original_v4_integration == manifest["original_v4_integration_evaluation"] and
            original_v6 == manifest["original_v6_ci_evaluation"] and
            original_v7 == manifest["original_v7_ci_evaluation"] and
            original_v8 == manifest["original_v8_ci_evaluation"] and
            original_v9 == manifest["original_v9_ci_evaluation"] and
            preceding == manifest["previous_ci_evaluation"] and
            development_parent == manifest.get("development_parent_v11") and
            manifest.get("development_parent_declaration_sha256") == V11_DEVELOPMENT_PARENT_SHA256 and
            manifest.get("previous_ci_evaluation_scope") == "retained_v10_reference_for_original_immutable_protocols" and
            "previous_exposed_evaluation" not in manifest and "previous_integration_evaluation" not in manifest,
            "Historical evidence binding set changed")
    require({name: sha(canonical_path(root, name)) for name in GRAPH_INPUTS} == manifest["canonical_inputs_sha256_at_freeze"],
            "Canonical graph inputs changed")
    require(manifest.get("prospective_holdout_files_sha256") == prospective_holdout_bindings(root) and
            manifest.get("prospective_holdout_status") == "unrun_draft_pending_independent_gold_review",
            "Prospective holdout draft or exposure declaration changed")
    contracts = {name: suite_contract(name, root) for name in SUITES}
    require(contracts == manifest["suites"] and {name: value for contract in contracts.values()
            for name, value in contract["files_sha256"].items()} == manifest["isolated_suite_files_sha256"],
            "Frozen suite contracts or bindings changed")
    graph = build()
    for contract in contracts.values():
        validate_benchmark(read(root / contract["benchmark"]), graph)
    return {"status": "verified", "manifest": MANIFEST.as_posix(), "manifest_sha256": sha(root / MANIFEST),
            "implementation_digest_sha256": manifest["implementation_digest_sha256"], "evaluation_role": ROLE,
            "suites": contracts, "independent_holdout": False, "independent_human_validation": False}


def output_location(path, root):
    path, root = Path(path).resolve(), Path(root).resolve()
    for name in ("data", "concept_engine", "knowledge_service", "validation", "evidence_tools", ".github"):
        require(not path.is_relative_to(root / name), "Do not write evaluation outputs into frozen inputs or implementation")
    require(not path.exists(), "Preserve existing evaluation outputs; use a new path")
    return path


def offline(suite, output, root=ROOT):
    root = Path(root).resolve()
    verified = verify(root)
    require(suite in verified["suites"], "Unknown exposed suite")
    contract = verified["suites"][suite]
    output = output_location(output, root)
    report = evaluate(build(), read(root / contract["benchmark"]), mode="offline", retrieval="lexical", k=8)
    require(verify(root)["manifest_sha256"] == verified["manifest_sha256"], "Inputs changed during offline evaluation")
    report.update(evaluation_role=ROLE, suite_name=suite, independent_holdout=False,
                  independent_human_validation=False, new_model_inference=False,
                  manifest_sha256=verified["manifest_sha256"], original_quality_status="failed")
    write_new(output, report)
    return {"status": "offline_retrieval_evaluated", "suite": suite, "evaluation_role": ROLE,
            "case_count": report["case_count"], "retrieval": report["retrieval"],
            "complete_positive_context_count": sum(bool(row["expected_ids"]) and row["context_complete"] for row in report["cases"]),
            "new_model_inference": False, "model_quality_status": "not_evaluated", "independent_holdout": False}


def audit_report(report, contract, observed, observed_file, root=ROOT):
    root = Path(root).resolve()
    require(isinstance(report, dict) and isinstance(report.get("selection_quality"), dict),
            "A complete live report and raw model metrics are required")
    expected_identity = model_identity(observed, contract["model"])
    require(expected_identity["digest"] == contract["model_digest"] and report["model_identity"] == expected_identity,
            "Reported or observed model identity differs from original contract")
    benchmark_path = root / contract["benchmark"]
    benchmark = read(benchmark_path)
    require(report["benchmark_file_sha256"] == sha(benchmark_path) and report["benchmark_sha256"] == digest(benchmark),
            "Evaluated benchmark file or content binding differs")
    require(report["model_metadata_file_sha256"] == sha(observed_file), "Observed metadata file binding differs")
    require(report["input_files_sha256"] == {name: sha(root / name) for name in ("data/catalog.json", "data/references.json")},
            "Evaluated canonical input hashes differ")
    require(report["implementation_sha256"] == {name: sha(root / "concept_engine" / name) for name in IMPLEMENTATION_FILES},
            "Evaluated selector implementation hashes differ")
    require(report["case_count"] == contract["case_count"] and report["evaluation_timeout_seconds"] == contract["evaluation_timeout_seconds"],
            "Evaluation omitted cases or changed its budget")
    configuration = report["model_configuration"]
    require(configuration == {"temperature": 0, "max_tokens": 96, "selection_policy_version": POLICY_VERSION,
            "response_format": "json_schema", "request_timeout_seconds": contract["request_timeout_seconds"], "retries": 0},
            "Unexpected live request configuration")
    require(report["model"] == contract["model"], "Reported model name differs from the original contract")
    replay = verify_report(report, benchmark, build(), contract["thresholds"], contract["retrieval"])
    require(report["status"] == replay["status"], "Live execution status differs from replay")
    return replay


def audit_run_runtime(summary, runtime_dir):
    """Recheck the original runtime bytes when replaying a retained live run."""
    observed = audit_ollama_runtime_evidence(runtime_dir)
    require(summary.get("runtime_evidence") == observed,
            "Model run runtime evidence differs from its captured container, image or version")
    for name, expected in observed["files_sha256"].items():
        require(summary.get("files_sha256", {}).get("runtime/" + name) == expected,
                "Model run runtime file binding differs: " + name)
    return observed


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
        require(verify(root)["manifest_sha256"] == verified["manifest_sha256"], "Freeze changed during live inference")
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
    summary = {"schema": "keum.current-exposed-rag-run.v1", "evaluation_role": ROLE, "suite": suite,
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
    write_new(output / "summary.json", summary)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "verify", "offline", "run"))
    parser.add_argument("--suite", choices=tuple(SUITES))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--observed-metadata", type=Path)
    parser.add_argument("--runtime-dir", type=Path)
    args = parser.parse_args(argv)
    if args.action == "freeze":
        result = freeze()
    elif args.action == "verify":
        result = verify()
    else:
        if args.suite is None or args.output is None:
            parser.error("offline/run require --suite and --output")
        if args.action == "offline":
            result = offline(args.suite, args.output)
        else:
            if args.observed_metadata is None or args.runtime_dir is None:
                parser.error("run requires --observed-metadata and --runtime-dir")
            result = run(args.suite, args.output, args.observed_metadata, runtime_dir=args.runtime_dir)
    import json
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return int(args.action == "run" and result["status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main())
