"""Replay the v10 bundle with an explicit, bounded snapshot-capacity adapter.

The immutable 9cc4f8b tree contains 338,830,400 bytes in 2,337 Git blobs.
The original auditor stops at its 256 MiB snapshot cap before replay. This
adapter copies the hash-pinned original snapshot function, changes only that
resource-cap expression, and calls the unchanged original verify/replay code.
It does not edit sources, manifests, evidence, scoring, or model-quality gates.
The result is an adapted audit, not a successful execution of the original CLI.
"""
from __future__ import annotations

import argparse
import ast
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import types


ROOT = Path(__file__).resolve().parents[2]
EXPECTED_HEAD = "9cc4f8b27161720d45e0638bfa0546e776990767"
EXPECTED_TREE = "3602479c24cedd9b6b8c63cb7d0dce259df0fb71"
ORIGINAL_MODULE_SHA256 = "4e568b5ff84ce4c120614b1f0cdb525ed3906d380edb941733da4062d4d84014"
ORIGINAL_FUNCTION_SHA256 = "5f02ea1504c4177e3e86878ffd62c62fc088dd113430fde246468713ba1d8548"
MIB = 1024 * 1024
ORIGINAL_CAPACITY_BYTES = 256 * MIB
DEFAULT_CAPACITY_MIB = 384
HARD_MAX_CAPACITY_MIB = 512
ORIGINAL_CAP_EXPRESSION = "total <= 256 * 1024 * 1024"
ADAPTED_CAP_EXPRESSION = "total <= SNAPSHOT_MAX_BYTES"
EXPECTED_SNAPSHOT_BYTES = 338830400
EXPECTED_SNAPSHOT_ENTRIES = 2337


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def function_source(raw, name):
    text = raw.decode("utf-8")
    functions = [node for node in ast.parse(text).body
                 if isinstance(node, ast.FunctionDef) and node.name == name]
    require(len(functions) == 1, "Expected one original function: " + name)
    return ast.get_source_segment(text, functions[0]) + "\n"


def prepare_original_auditor(repository, snapshot_max_mib):
    """Return the pinned auditor with only its snapshot resource cap adapted."""
    require(type(snapshot_max_mib) is int and
            256 <= snapshot_max_mib <= HARD_MAX_CAPACITY_MIB,
            "Snapshot capacity must be an integer from 256 through 512 MiB")
    repository = Path(repository).resolve()
    source_path = repository / "evidence_tools/bundle.py"
    raw = source_path.read_bytes()
    require(sha256(raw) == ORIGINAL_MODULE_SHA256,
            "Original bundle auditor source changed; refusing adaptation")
    original_function = function_source(raw, "snapshot_commit")
    require(sha256(original_function.encode()) == ORIGINAL_FUNCTION_SHA256,
            "Original snapshot function changed; refusing adaptation")
    require(original_function.count(ORIGINAL_CAP_EXPRESSION) == 1,
            "Snapshot cap expression is not unique")

    # Compile the exact verified source instead of consulting mutable bytecode.
    original = types.ModuleType("keum_v10_pinned_bundle_auditor")
    original.__file__ = str(source_path)
    original.__package__ = "evidence_tools"
    exec(compile(raw, str(source_path), "exec"), original.__dict__)
    committed_raw = original.git_bytes(
        repository, "show", EXPECTED_HEAD + ":evidence_tools/bundle.py")
    require(raw == committed_raw,
            "Auditor is not the exact source at the evaluated Git commit")

    # This one-expression replacement copies every original pathname, mode,
    # membership, size, SHA-1, stream-boundary, and trailing-byte check verbatim.
    # verify(), replay_reports(), REPLAY_PROGRAM, and all scoring remain intact.
    adapted_function = original_function.replace(
        ORIGINAL_CAP_EXPRESSION, ADAPTED_CAP_EXPRESSION, 1)
    require(adapted_function.replace(ADAPTED_CAP_EXPRESSION,
                                    ORIGINAL_CAP_EXPRESSION, 1) == original_function,
            "Unexpected snapshot adapter transformation")
    namespace = dict(original.__dict__)
    namespace["SNAPSHOT_MAX_BYTES"] = snapshot_max_mib * MIB
    exec(compile(adapted_function, "<v10-capacity-only-snapshot>", "exec"), namespace)
    original.snapshot_commit = namespace["snapshot_commit"]
    provenance = {
        "original_module_path": "evidence_tools/bundle.py",
        "original_module_sha256": ORIGINAL_MODULE_SHA256,
        "original_snapshot_function_sha256": ORIGINAL_FUNCTION_SHA256,
        "adapted_snapshot_function_sha256": sha256(adapted_function.encode()),
        "sole_source_transformation": {
            "original": ORIGINAL_CAP_EXPRESSION,
            "adapted": ADAPTED_CAP_EXPRESSION,
            "replacement_count": 1,
        },
        "original_snapshot_capacity_bytes": ORIGINAL_CAPACITY_BYTES,
        "configured_snapshot_capacity_bytes": snapshot_max_mib * MIB,
        "hard_max_snapshot_capacity_bytes": HARD_MAX_CAPACITY_MIB * MIB,
        "unchanged_components_sha256": {
            name: sha256(function_source(raw, name).encode())
            for name in ("verify", "replay_reports", "verify_source", "git_bytes")
        },
        "unchanged_replay_program_sha256": sha256(original.REPLAY_PROGRAM.encode()),
        "all_original_snapshot_integrity_checks_retained": True,
        "original_sources_or_manifests_modified": False,
    }
    return original, provenance


def measure_tree(original, repository):
    """Describe the exact pinned tree; the original snapshot checks it again."""
    rows = original.git_bytes(repository, "ls-tree", "-rlz", "--full-tree", EXPECTED_HEAD)
    total, count = 0, 0
    directories = {}
    for row in rows.split(b"\0"):
        if not row:
            continue
        header, name = row.split(b"\t", 1)
        mode, kind, object_id, size = header.decode("ascii").split()
        require(mode in {"100644", "100755"} and kind == "blob",
                "Nonregular pinned tree entry")
        size = int(size)
        require(size >= 0, "Negative blob size")
        total += size
        count += 1
        group = "/".join(name.decode("utf-8").split("/")[:2])
        directories[group] = directories.get(group, 0) + size
    require(total == EXPECTED_SNAPSHOT_BYTES and count == EXPECTED_SNAPSHOT_ENTRIES,
            "Pinned tree inventory differs from the investigated capacity failure")
    tree, _ = original.commit_object(repository, EXPECTED_HEAD)
    require(tree == EXPECTED_TREE, "Pinned tree identity differs")
    return {
        "head_sha": EXPECTED_HEAD,
        "tree_sha": tree,
        "blob_count": count,
        "total_blob_bytes": total,
        "largest_directory_totals": dict(sorted(
            directories.items(), key=lambda item: (-item[1], item[0]))[:10]),
        "reason": "Historical evidence archives are part of the evaluated tree; the full tree is retained without excluding any blobs.",
    }


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2,
                               allow_nan=False) + "\n", encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", type=Path, default=ROOT)
    parser.add_argument("--package", type=Path,
                        default=ROOT / "data/selector_v10_ci_2026-12-07")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--provenance-output", type=Path, required=True)
    parser.add_argument("--snapshot-max-mib", type=int, default=DEFAULT_CAPACITY_MIB)
    parser.add_argument("--require-model-quality", action="store_true")
    args = parser.parse_args(argv)
    repository, package = args.repository.resolve(), args.package.resolve()
    output, provenance_output = args.output.resolve(), args.provenance_output.resolve()
    require(output != provenance_output, "Audit and provenance outputs must differ")
    for path in (output, provenance_output):
        require(not path.is_relative_to(package), "Keep the evidence bundle immutable")
        require(not path.exists(), "Refusing to overwrite an existing audit: " + str(path))
    original, adaptation = prepare_original_auditor(repository, args.snapshot_max_mib)
    bundle = original.read(package / "bundle.json")
    require(bundle["head_sha"] == EXPECTED_HEAD and bundle["head_tree_sha"] == EXPECTED_TREE,
            "This adapter is pinned to the investigated v10 source commit")
    measured = measure_tree(original, repository)
    provenance = {
        "schema": "keum.v10-bundle-capacity-adapter-run.v1",
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "running",
        "original_cli_passed": False,
        "original_cli_failure": "ValueError: Excessive committed snapshot bytes",
        "original_failure_log": "original-bundle-replay-failure.log",
        "adapter_file": "data/selector_v10_reproduction_2026-12-07/audit_v10_bundle.py",
        "adapter_file_sha256": sha256(Path(__file__).read_bytes()),
        "python_version": sys.version,
        "python_implementation": sys.implementation.name,
        "bundle_manifest_sha256": sha256((package / "bundle.json").read_bytes()),
        "measured_snapshot": measured,
        "adaptation": adaptation,
        "require_model_quality": args.require_model_quality,
        "scope": "Capacity-only adapted replay of immutable saved evidence with the original verifier and scoring. No new model inference, browser session, Lean run, or source-authenticity attestation.",
    }
    try:
        result = original.verify(package, repository)
        exit_code = int(args.require_model_quality and result["model_quality_status"] != "passed")
        write_json(output, result)
        provenance.update(status="completed", audit_sha256=sha256(output.read_bytes()),
                          audit_status=result["status"],
                          model_quality_status=result["model_quality_status"],
                          exit_code=exit_code)
    except Exception as error:
        provenance.update(status="failed", error_type=type(error).__name__,
                          error=str(error), exit_code=1)
        raise
    finally:
        provenance["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        write_json(provenance_output, provenance)
    print(json.dumps({
        "audit_status": result["status"],
        "model_quality_status": result["model_quality_status"],
        "workflow_status": result["ci_workflow_status"],
        "report_count": len(result["results"]),
        "adapter_capacity_mib": args.snapshot_max_mib,
        "original_cli_passed": False,
        "output": str(output),
        "provenance_output": str(provenance_output),
    }, ensure_ascii=False))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
