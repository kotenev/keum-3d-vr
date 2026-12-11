"""Verify the additive transition from the immutable published PR17 scope.

Only completion_tools/scope.py may replace an existing source. Every other
published source must keep its exact hash; additions are enumerated explicitly.
The original manifest and verifier are pinned independently of a new freeze.
This module reads evidence only: no freeze, inference, or solver is executed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re

from completion_tools import snapshots

ROOT = snapshots.ROOT
PREVIOUS_SCOPE = "data/completion_2026-12-10/current-scope.json"
ARCHIVE = "data/ozone_resolved_2026-12-11/published-provenance"
PROVENANCE_MANIFEST = ARCHIVE + "/manifest.json"
ARCHIVED_SCOPE = ARCHIVE + "/current-scope.json"
ARCHIVED_VERIFIER = ARCHIVE + "/scope.py"
PREVIOUS_COMMIT = "5f18a722f01b5363167c1e94ce41abc183a380a9"
PREVIOUS_SCOPE_SHA256 = "df6ceea5df8582d53960678b03d08cc1dd321813867b80123bd42389b2f93b40"
PREVIOUS_VERIFIER_SHA256 = "0fc9e98d3dda2b5334ff432514f105a7882b7623112a52df5edae258c220f315"
IMMUTABLE_FILES_SHA256 = {
    PREVIOUS_SCOPE: PREVIOUS_SCOPE_SHA256,
    PROVENANCE_MANIFEST: "e5172344701b3d9456bffa7e50b64f80fd7f20e76f8c92c2d4c464b23a60c22e",
    ARCHIVED_SCOPE: PREVIOUS_SCOPE_SHA256,
    ARCHIVED_VERIFIER: PREVIOUS_VERIFIER_SHA256,
}
ALLOWED_REPLACEMENTS = ("completion_tools/scope.py",)
PREVIOUS_SOURCE_COUNT = 390
SCHEMA = "keum.research-scope-transition.v1"


def require(condition, message):
    if not condition:
        raise ValueError("Research scope transition: " + message)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True,
                                    separators=(",", ":")).encode()).hexdigest()


def _validate_inventory(inventory):
    require(isinstance(inventory, dict) and inventory, "missing source inventory")
    for name, expected in inventory.items():
        snapshots.safe_name(name)
        require(isinstance(expected, str) and re.fullmatch(r"[0-9a-f]{64}", expected),
                "invalid source hash: " + name)


def compare_current(root, current_sources):
    """Check preserved bytes and the permitted delta, without requiring a freeze."""
    root = Path(root).resolve()
    _validate_inventory(current_sources)
    retained = {}
    for name, expected in IMMUTABLE_FILES_SHA256.items():
        raw = snapshots.safe_file(root, name).read_bytes()
        require(hashlib.sha256(raw).hexdigest() == expected,
                "immutable published composition changed: " + name)
        retained[name] = raw
    require(retained[PREVIOUS_SCOPE] == retained[ARCHIVED_SCOPE],
            "published and retained previous scope differ")
    provenance = json.loads(retained[PROVENANCE_MANIFEST])
    expected_files = {
        "completion_tools/scope.py": {
            "archive": "scope.py", "sha256": PREVIOUS_VERIFIER_SHA256,
            "bytes": len(retained[ARCHIVED_VERIFIER])},
        PREVIOUS_SCOPE: {
            "archive": "current-scope.json", "sha256": PREVIOUS_SCOPE_SHA256,
            "bytes": len(retained[ARCHIVED_SCOPE])},
    }
    require(provenance.get("parent_commit") == PREVIOUS_COMMIT
            and provenance.get("files") == expected_files
            and provenance.get("published_checkpoint_replaced") is False,
            "published provenance identity or inventory differs")
    previous = json.loads(retained[PREVIOUS_SCOPE])
    previous_sources = previous.get("files_sha256")
    _validate_inventory(previous_sources)
    require(previous.get("schema") == "keum.composed-research-scope.v1"
            and len(previous_sources) == PREVIOUS_SOURCE_COUNT
            and previous.get("source_digest_sha256") == digest(previous_sources)
            and previous_sources.get("completion_tools/scope.py") == PREVIOUS_VERIFIER_SHA256,
            "previous source inventory or verifier identity differs")
    removed = sorted(set(previous_sources) - set(current_sources))
    require(not removed, "published source removed: " + ", ".join(removed))
    changed = sorted(name for name, expected in previous_sources.items()
                     if current_sources[name] != expected)
    unexpected = sorted(set(changed) - set(ALLOWED_REPLACEMENTS))
    require(not unexpected, "undeclared published source replacement: " + ", ".join(unexpected))
    added = sorted(set(current_sources) - set(previous_sources))
    return {
        "schema": SCHEMA, "status": "permitted_transition",
        "previous_commit": PREVIOUS_COMMIT,
        "previous_scope": PREVIOUS_SCOPE,
        "previous_scope_sha256": PREVIOUS_SCOPE_SHA256,
        "immutable_files_sha256": dict(sorted(IMMUTABLE_FILES_SHA256.items())),
        "previous_source_count": len(previous_sources),
        "current_source_count": len(current_sources),
        "previous_source_digest_sha256": digest(previous_sources),
        "current_source_digest_sha256": digest(current_sources),
        "unchanged_previous_source_count": len(previous_sources) - len(changed),
        "allowed_replacements": list(ALLOWED_REPLACEMENTS),
        "replaced_sources": {name: {"previous_sha256": previous_sources[name],
                                     "current_sha256": current_sources[name]} for name in changed},
        "added_sources_sha256": {name: current_sources[name] for name in added},
        "removed_sources": [],
        "historical_artifacts_modified": False,
        "new_model_inference": False, "solver_calls": 0,
        "scope": "Exact preservation of the 390 published PR17 sources except the declared scope verifier replacement; every added source is listed. No historical quality claim is relabelled.",
    }


def original_input_bindings(root, current_sources):
    """Add fixed prior bytes to the new freeze's protected input contract."""
    return compare_current(root, current_sources)["immutable_files_sha256"]


def verify(root=ROOT):
    """Verify the permitted transition against an existing new composition freeze."""
    # Lazy import avoids a cycle: scope.original_input_files uses compare_current.
    from completion_tools import scope

    root = Path(root).resolve()
    manifest, _ = scope.verify_byte_scope(root)
    current = scope.source_files(root)
    report = compare_current(root, current)
    require(manifest.get("files_sha256") == current
            and manifest.get("source_digest_sha256") == report["current_source_digest_sha256"],
            "new freeze does not bind the exact current inventory")
    require(all(manifest.get("original_inputs_sha256", {}).get(name) == expected
                for name, expected in IMMUTABLE_FILES_SHA256.items()),
            "new freeze omits an immutable previous composition binding")
    declared = manifest.get("new_source_files")
    require(isinstance(declared, list) and all(isinstance(name, str) for name in declared)
            and len(declared) == len(set(declared))
            and set(report["added_sources_sha256"]).issubset(declared),
            "new freeze omits a source added since the published composition")
    report.update(status="verified", new_scope=scope.EXTENSION.as_posix(),
                  new_scope_sha256=scope.file_sha(root, scope.EXTENSION.as_posix()),
                  new_freeze_binds_all_previous_artifacts=True,
                  all_additions_declared_in_new_freeze=True)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("verify",))
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    try:
        report = verify(args.root)
    except (OSError, ValueError, KeyError, TypeError) as error:
        report = {"schema": SCHEMA, "status": "failed", "error": str(error),
                  "new_model_inference": False, "solver_calls": 0}
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return int(report["status"] == "failed")


if __name__ == "__main__":
    raise SystemExit(main())
