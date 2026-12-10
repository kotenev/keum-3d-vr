"""Verify unchanged selector-v10 contracts alongside the atmospheric CI extension.

The published v10 freeze and its verifier remain immutable. Its inventory includes
all workflow files, so an unrelated new workflow cannot satisfy that old complete
workspace identity. This companion verifies the frozen research contracts and a
strictly bounded workflow transformation separately; it never re-freezes v10 or
reports new model-quality evidence.

Extension v3 preserves the published v1 and v2 manifests and pins the reviewed
time-height evidence workflow. Both RAG workflow transformations stay unchanged.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess

from validation import current_rag as frozen

ROOT = Path(__file__).resolve().parents[1]
EXTENSION = Path("data/atmosphere_ci_2026-12-08/rag-workflow-extension-v3.json")
PREVIOUS_EXTENSION = Path("data/atmosphere_ci_2026-12-08/rag-workflow-extension-v2.json")
PREVIOUS_EXTENSION_SHA256 = "84a21ad4d3a83bb5f629a9038ec490bc89334cf5dfc1e1e35b04ad88f05b8b1e"
PREVIOUS_EXTENSION_COMMIT = "b666ddde801a5cb0dfdd2d050f410618809a327b"
ORIGINAL_EXTENSION = Path("data/atmosphere_ci_2026-12-08/rag-workflow-extension.json")
ORIGINAL_EXTENSION_SHA256 = "bb019d3d60186729e08f4a64fc42be1c484d11aa907f311ade54389f5021041a"
ORIGINAL_EXTENSION_COMMIT = "b8234a9a9bb6e467ebdedf3ec10027947ec8ec6e"
FROZEN_MANIFEST_SHA256 = "c86bbb90c97acccfec4cf3db0d824319d1f5f7b322ad5ddb0f4d6766e7286eee"
INTEGRATION = ".github/workflows/knowledge-integration.yml"
REGRESSION = ".github/workflows/rag-regression.yml"
ATMOSPHERE = ".github/workflows/atmosphere-laboratory-review.yml"
ATMOSPHERE_WORKFLOW_SHA256 = "6a507a5846b8bdfbf287deebf4df76f6b6b810a915064d40e24d9292dd76ef4e"
ATMOSPHERE_WORKFLOW_SOURCE_COMMIT = "38fce966099b85056f5284d4d0396560f5689a04"
HELPERS = ("ci_support/__init__.py", "ci_support/atmosphere_rag_extension.py",
           "ci_support/test_atmosphere_rag_extension.py", "ci_support/atmosphere_rag_runner.py",
           "ci_support/test_atmosphere_rag_runner.py")


def extended_workflow(original):
    """Allow only the documented preflight and evidence-upload changes."""
    start = "      - name: Verify versioned selector and exposed regression inputs\n"
    end = "      - name: Graph and claim unit tests\n"
    frozen.require(original.count(start) == original.count(end) == 1,
                   "Unexpected original integration workflow boundaries")
    before, remainder = original.split(start, 1)
    _old_preflight, after = remainder.split(end, 1)
    replacement = """      - name: Verify immutable selector v10 and explicit atmospheric CI extension
        id: selector-preflight
        env:
          SOURCE_HEAD_SHA: ${{ github.event.pull_request.head.sha || github.sha }}
        run: |
          python -m unittest ci_support.test_atmosphere_rag_extension -v
          python -m ci_support.atmosphere_rag_extension --output build/rag-evaluation/challenge-preflight.json
"""
    result = before + replacement + end + after
    anchor = "            data/rag_selection_policy_freeze_2026-12-07-selector-v10.json\n"
    frozen.require(result.count(anchor) == 1, "Unexpected original artifact list")
    return result.replace(anchor, anchor +
                          "            data/atmosphere_ci_2026-12-08/rag-workflow-extension.json\n" +
                          "            ci_support/\n")


def extended_regression_workflow(original):
    """Preserve runtime, inference options, gates and failure handling exactly."""
    replacements = (
        ("      - 'validation/test_current_rag.py'\n",
         "      - 'validation/test_current_rag.py'\n"
         "      - 'ci_support/**'\n"
         "      - 'data/atmosphere_ci_2026-12-08/rag-workflow-extension*.json'\n"),
        ("      - name: Verify the new implementation and both unchanged sealed suites\n",
         "      - name: Verify frozen selector v10 with explicit atmospheric CI extension\n"),
        ("          python -m unittest validation.test_current_rag -v\n",
         "          python -m unittest validation.test_current_rag ci_support.test_atmosphere_rag_extension ci_support.test_atmosphere_rag_runner -v\n"),
        ("          python -m validation.current_rag verify\n",
         "          python -m ci_support.atmosphere_rag_extension --output build/current-rag/preflight.json\n"),
        ("          python -m validation.current_rag offline ",
         "          python -m ci_support.atmosphere_rag_runner offline "),
        ("          python -m validation.current_rag run\n",
         "          python -m ci_support.atmosphere_rag_runner run\n"),
        ("            data/rag_selection_policy_freeze_2026-12-07-selector-v10.json\n",
         "            data/rag_selection_policy_freeze_2026-12-07-selector-v10.json\n"
         "            data/atmosphere_ci_2026-12-08/rag-workflow-extension.json\n"
         "            data/atmosphere_ci_2026-12-08/rag-workflow-extension-v2.json\n"
         "            ci_support/\n"),
    )
    for before, after in replacements:
        frozen.require(original.count(before) == 1, "Unexpected original regression workflow boundary")
        original = original.replace(before, after)
    return original


def verify_byte_scope(root, manifest, previous):
    """Reject every source/inventory change outside the declared CI extension."""
    extension = frozen.read(root / EXTENSION)
    frozen.require(extension.get("schema") == "keum.rag-workflow-extension.v3" and
                   extension.get("scope") == "unchanged_selector_v10_with_time_height_evidence_ci" and
                   extension.get("new_model_inference") is False and
                   extension.get("model_quality_status") == "not_evaluated",
                   "Invalid extension scope or evidence claim")
    frozen.require(extension.get("frozen_manifest") == frozen.MANIFEST.as_posix() and
                   extension.get("frozen_manifest_sha256") == FROZEN_MANIFEST_SHA256,
                   "Extension points to a different historical freeze")
    frozen.require(frozen.sha(root / PREVIOUS_EXTENSION) == PREVIOUS_EXTENSION_SHA256 and
                   extension.get("previous_extension_manifest") == PREVIOUS_EXTENSION.as_posix() and
                   extension.get("previous_extension_manifest_sha256") == PREVIOUS_EXTENSION_SHA256 and
                   extension.get("previous_extension_commit") == PREVIOUS_EXTENSION_COMMIT,
                   "Published atmospheric extension v2 changed or was relabelled")
    frozen.require(frozen.sha(root / ORIGINAL_EXTENSION) == ORIGINAL_EXTENSION_SHA256 and
                   extension.get("original_extension_manifest") == ORIGINAL_EXTENSION.as_posix() and
                   extension.get("original_extension_manifest_sha256") == ORIGINAL_EXTENSION_SHA256 and
                   extension.get("original_extension_commit") == ORIGINAL_EXTENSION_COMMIT,
                   "Published atmospheric extension v1 changed or was relabelled")
    original_extension = frozen.read(root / ORIGINAL_EXTENSION)
    expected = manifest["implementation_files_sha256"]
    frozen.require(frozen.digest(expected) == manifest["implementation_digest_sha256"],
                   "Frozen inventory digest differs from its manifest")
    actual = frozen.implementation_files(root, previous)
    frozen.require(set(actual) == set(expected) | {ATMOSPHERE},
                   "Unexpected implementation, helper or workflow inventory")
    frozen.require(all(actual[name] == sha for name, sha in expected.items() if name not in {INTEGRATION, REGRESSION}),
                   "A frozen selector, helper, test or unrelated workflow changed")

    original = original_extension.get("original_integration_workflow_utf8")
    frozen.require(isinstance(original, str) and
                   hashlib.sha256(original.encode()).hexdigest() == expected[INTEGRATION],
                   "Archived integration workflow does not match the v10 freeze")
    frozen.require((root / INTEGRATION).read_bytes() == extended_workflow(original).encode(),
                   "Integration changes exceed the explicit preflight/upload transformation")
    original_regression = extension.get("original_regression_workflow_utf8")
    frozen.require(isinstance(original_regression, str) and
                   hashlib.sha256(original_regression.encode()).hexdigest() == expected[REGRESSION],
                   "Archived regression workflow does not match the v10 freeze")
    frozen.require((root / REGRESSION).read_bytes() == extended_regression_workflow(original_regression).encode(),
                   "Regression changes exceed the explicit runner/preflight/upload transformation")
    frozen.require(extension.get("atmosphere_workflow_sha256") == ATMOSPHERE_WORKFLOW_SHA256 and
                   extension.get("atmosphere_workflow_source_commit") == ATMOSPHERE_WORKFLOW_SOURCE_COMMIT,
                   "Atmosphere workflow review identity changed")
    frozen.require(frozen.sha(frozen.canonical_path(root, ATMOSPHERE)) == ATMOSPHERE_WORKFLOW_SHA256,
                   "Atmosphere workflow differs from reviewed time-height CI")
    names = {ATMOSPHERE, INTEGRATION, REGRESSION, *HELPERS}
    frozen.require(set(extension.get("extension_files_sha256", {})) == names,
                   "Extension file inventory differs from the declared narrow scope")
    frozen.require({name: frozen.sha(frozen.canonical_path(root, name)) for name in sorted(names)} ==
                   extension["extension_files_sha256"], "Extension file bytes changed")
    helpers = {path.relative_to(root).as_posix() for path in (root / "ci_support").rglob("*")
               if path.is_file() and "__pycache__" not in path.parts and path.suffix not in {".pyc", ".pyo"}}
    frozen.require(helpers == set(HELPERS), "Unexpected CI extension helper")
    workspace_files = dict(actual)
    workspace_files.update({name: frozen.sha(root / name) for name in HELPERS})
    workspace_files.update({path.as_posix(): frozen.sha(root / path)
                            for path in (frozen.MANIFEST, ORIGINAL_EXTENSION, PREVIOUS_EXTENSION, EXTENSION)})
    return {"status": "verified", "manifest": EXTENSION.as_posix(),
            "manifest_sha256": frozen.sha(root / EXTENSION),
            "extension_digest_sha256": frozen.digest(extension["extension_files_sha256"]),
            "historical_implementation_digest_sha256": manifest["implementation_digest_sha256"],
            "current_workspace_files_sha256": workspace_files,
            "current_workspace_digest_sha256": frozen.digest(workspace_files),
            "workspace_digest_scope": "Frozen RAG implementation inventory with exact CI transformations, declared helpers and manifests; not unrelated repository assets",
            "previous_extension_manifest_sha256": PREVIOUS_EXTENSION_SHA256,
            "previous_extension_commit": PREVIOUS_EXTENSION_COMMIT,
            "original_extension_manifest_sha256": ORIGINAL_EXTENSION_SHA256,
            "original_extension_commit": ORIGINAL_EXTENSION_COMMIT,
            "atmosphere_workflow_sha256": ATMOSPHERE_WORKFLOW_SHA256,
            "atmosphere_workflow_source_commit": ATMOSPHERE_WORKFLOW_SOURCE_COMMIT,
            "workflow_additions": [ATMOSPHERE], "workflow_transformations": [INTEGRATION, REGRESSION],
            "frozen_implementation_file_count": len(expected),
            "unchanged_frozen_file_count": len(expected) - 2,
            "new_model_inference": False, "model_quality_status": "not_evaluated"}


def verify(root=ROOT):
    """Run all original v10 contract guards plus separately checked CI scope.

These are the guards of the byte-pinned current_rag.verify, with its single
whole-workspace inventory assertion expanded into verify_byte_scope. The
original helpers, histories, runtime identities and benchmark contracts execute
unchanged. No helper is monkeypatched and no working-tree file is removed.
"""
    root = Path(root).resolve()
    frozen.require(frozen.sha(root / frozen.MANIFEST) == FROZEN_MANIFEST_SHA256,
                   "Published selector-v10 freeze changed")
    manifest, previous = frozen.read(root / frozen.MANIFEST), frozen.previous_manifest(root)
    frozen.require(manifest["schema"] == "keum.rag_implementation_freeze.v1" and manifest["evaluation_role"] == frozen.ROLE and
                   manifest["independent_holdout"] is False and manifest["independent_human_validation"] is False,
                   "Current regression requires the explicit exposed role")
    frozen.require(manifest["implementer_had_read_challenge_cases_at_freeze"] is True and
                   manifest["challenge_path"] == previous["challenge_path"] and
                   manifest["challenge_file_sha256_announced_before_implementation"] ==
                   previous["challenge_file_sha256_announced_before_implementation"], "Challenge history or exposure changed")
    frozen.require(manifest["policy_version"] == frozen.POLICY_VERSION and manifest["context_version"] == frozen.CONTEXT_VERSION and
                   manifest["retrieval_version"] == frozen.LEXICAL_VERSION and manifest["runtime_identity"] == frozen.runtime_identity(),
                   "Current runtime or policy identity differs from freeze")
    frozen.require(manifest["validation"] == {"live_regression_status": "not_run_at_implementation_freeze",
                   "independent_human_validation": False}, "A freeze is not evidence that the current live regression passed")
    frozen.require(manifest["previous_freeze_manifest"] == frozen.PREVIOUS.as_posix() and
                   manifest["previous_freeze_manifest_sha256"] == frozen.sha(root / frozen.PREVIOUS), "Previous implementation checkpoint changed")
    extension = verify_byte_scope(root, manifest, previous)
    failures, evaluations, checkpoints, original_v4, original_v4_integration, original_v6, original_v7, original_v8, preceding = frozen.historical_bindings(root, previous)
    frozen.require(failures == manifest["historical_failure_files_sha256"] and
                   evaluations == manifest["historical_evaluation_files_sha256"] and
                   checkpoints == manifest["historical_manifest_files_sha256"] and
                   original_v4 == manifest["original_v4_exposed_evaluation"] and
                   original_v4_integration == manifest["original_v4_integration_evaluation"] and
                   original_v6 == manifest["original_v6_ci_evaluation"] and
                   original_v7 == manifest["original_v7_ci_evaluation"] and
                   original_v8 == manifest["original_v8_ci_evaluation"] and
                   preceding == manifest["previous_ci_evaluation"] and
                   "previous_exposed_evaluation" not in manifest and "previous_integration_evaluation" not in manifest,
                   "Historical evidence binding set changed")
    frozen.require({name: frozen.sha(frozen.canonical_path(root, name)) for name in frozen.GRAPH_INPUTS} == manifest["canonical_inputs_sha256_at_freeze"],
                   "Canonical graph inputs changed")
    contracts = {name: frozen.suite_contract(name, root) for name in frozen.SUITES}
    frozen.require(contracts == manifest["suites"] and {name: value for contract in contracts.values()
                   for name, value in contract["files_sha256"].items()} == manifest["isolated_suite_files_sha256"],
                   "Frozen suite contracts or bindings changed")
    graph = frozen.build()
    for contract in contracts.values():
        frozen.validate_benchmark(frozen.read(root / contract["benchmark"]), graph)
    return {"schema": "keum.rag-atmosphere-preflight.v3", "status": "passed",
            "verified_at": datetime.now(timezone.utc).isoformat(),
            "frozen_research_contracts": {"status": "verified", "manifest": frozen.MANIFEST.as_posix(),
                "manifest_sha256": FROZEN_MANIFEST_SHA256,
                "implementation_digest_sha256": manifest["implementation_digest_sha256"],
                "evaluation_role": frozen.ROLE, "suites": contracts},
            "ci_extension": extension, "new_model_inference": False,
            "model_quality_status": "not_evaluated", "independent_holdout": False,
            "independent_human_validation": False,
            "scope": "Immutable selector-v10 research contracts and explicitly bound CI extension; not an unchanged full v10 workspace or new quality evaluation"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    output = args.output.resolve()
    frozen.require(output.is_relative_to(ROOT / "build"), "Write preflight evidence under build/")
    result = verify()
    result["checkout_sha"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    result["workflow_head_sha"] = os.environ.get("SOURCE_HEAD_SHA", result["checkout_sha"])
    output.parent.mkdir(parents=True, exist_ok=True)
    # Existing integration artifact patterns already include the preflight directory.
    # Preserve the exact current extension bytes without changing pinned workflows.
    retained_manifest = output.parent / EXTENSION.name
    retained_manifest.write_bytes((ROOT / EXTENSION).read_bytes())
    frozen.require(frozen.sha(retained_manifest) == result["ci_extension"]["manifest_sha256"],
                   "Extension manifest changed while preserving preflight evidence")
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({key: result[key] for key in ("status", "checkout_sha", "scope", "new_model_inference")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
