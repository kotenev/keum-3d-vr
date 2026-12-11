"""Bind the portability extension to the unchanged 438-source PR18 snapshot.

Only the composition verifier and the new research workflow may replace a
source in that snapshot. All 436 other sources, both earlier manifests and the
archived replaced bytes remain exact. Additions are enumerated by the next
composition freeze. This verifier never changes a freeze or scientific evidence.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re

from completion_tools import snapshots

ROOT = snapshots.ROOT
PREVIOUS_COMMIT = "1fea9a935df171101ee9fafe16de4fb27b245c97"
PREVIOUS_SCOPE = "data/completion_2026-12-10/research-scope-2026-12-11.json"
PREVIOUS_SCOPE_SHA256 = "92fb6e47b48ca0aa1d8843fb7efe0784d5efe27cae1e7c4044d7f814c8b7f109"
PREVIOUS_SOURCE_COUNT = 438
PREVIOUS_SOURCE_DIGEST = "2b97eb969de4d6ab49d75e34c1acb1493bb708ac72d195070773cf23e866f68f"
EARLIER_SCOPE = "data/completion_2026-12-10/current-scope.json"
EARLIER_SCOPE_SHA256 = "df6ceea5df8582d53960678b03d08cc1dd321813867b80123bd42389b2f93b40"
ARCHIVE = "data/research_continuation_2026-12-11/ci-portability/previous-composition"
ARCHIVED_SCOPE = ARCHIVE + "/research-scope-2026-12-11.json"
ARCHIVED_VERIFIER = ARCHIVE + "/scope.py"
ARCHIVED_WORKFLOW = ARCHIVE + "/research-evidence-2026-12-11.yml"
PROVENANCE_MANIFEST = ARCHIVE + "/manifest.json"
OLD_VERIFIER_SHA256 = "a682e087c2c17d357a0c167b358990a3cac087f0e3075bf06619bb7f022fac29"
OLD_WORKFLOW_SHA256 = "3d179253f0978d1cf645dd8558b7119bd6ded6be09ab068bd7bac6b457157816"
ALLOWED_REPLACEMENTS = (
    ".github/workflows/research-evidence-2026-12-11.yml",
    "completion_tools/scope.py",
)
IMMUTABLE_FILES_SHA256 = {
    PREVIOUS_SCOPE: PREVIOUS_SCOPE_SHA256,
    EARLIER_SCOPE: EARLIER_SCOPE_SHA256,
    ARCHIVED_SCOPE: PREVIOUS_SCOPE_SHA256,
    ARCHIVED_VERIFIER: OLD_VERIFIER_SHA256,
    ARCHIVED_WORKFLOW: OLD_WORKFLOW_SHA256,
    PROVENANCE_MANIFEST: "8164116b710f5f80616e1b6e58a67daa5789fef3a5fac07990a5702cc57d73ee",
}
NEW_SCOPE = "data/completion_2026-12-10/research-scope-2026-12-11-portability-v2.json"
SCHEMA = "keum.portability-scope-transition.v1"


def require(condition, message):
    if not condition:
        raise ValueError("Portability scope transition: " + message)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":")).encode()).hexdigest()


def _validate_inventory(inventory):
    require(isinstance(inventory, dict) and inventory, "missing source inventory")
    for name, expected in inventory.items():
        snapshots.safe_name(name)
        require(isinstance(expected, str) and re.fullmatch(r"[0-9a-f]{64}", expected),
                "invalid source hash: " + name)


def compare_current(root, current_sources):
    """Check the exact previous composition before a new freeze is written."""
    root = Path(root).resolve()
    _validate_inventory(current_sources)
    retained = {}
    for name, expected in IMMUTABLE_FILES_SHA256.items():
        raw = snapshots.safe_file(root, name).read_bytes()
        require(hashlib.sha256(raw).hexdigest() == expected,
                "immutable previous composition changed: " + name)
        retained[name] = raw
    require(retained[PREVIOUS_SCOPE] == retained[ARCHIVED_SCOPE],
            "previous 438-source manifest and archive differ")

    expected_archives = {
        PREVIOUS_SCOPE: {
            "archive": "research-scope-2026-12-11.json",
            "sha256": PREVIOUS_SCOPE_SHA256, "bytes": len(retained[ARCHIVED_SCOPE])},
        "completion_tools/scope.py": {
            "archive": "scope.py", "sha256": OLD_VERIFIER_SHA256,
            "bytes": len(retained[ARCHIVED_VERIFIER])},
        ".github/workflows/research-evidence-2026-12-11.yml": {
            "archive": "research-evidence-2026-12-11.yml", "sha256": OLD_WORKFLOW_SHA256,
            "bytes": len(retained[ARCHIVED_WORKFLOW])},
    }
    provenance = json.loads(retained[PROVENANCE_MANIFEST])
    require(provenance.get("schema") == "keum.research-portability-prior-composition.v1"
            and provenance.get("previous_commit") == PREVIOUS_COMMIT
            and provenance.get("previous_source_count") == PREVIOUS_SOURCE_COUNT
            and provenance.get("previous_scope_path") == PREVIOUS_SCOPE
            and provenance.get("files") == expected_archives
            and provenance.get("original_scope_replaced") is False
            and provenance.get("original_scientific_evidence_modified") is False,
            "archived prior composition provenance differs")

    previous = json.loads(retained[PREVIOUS_SCOPE])
    previous_sources = previous.get("files_sha256")
    _validate_inventory(previous_sources)
    require(previous.get("schema") == "keum.composed-research-scope.v1"
            and len(previous_sources) == PREVIOUS_SOURCE_COUNT
            and previous.get("source_digest_sha256") == digest(previous_sources) == PREVIOUS_SOURCE_DIGEST
            and previous_sources.get("completion_tools/scope.py") == OLD_VERIFIER_SHA256
            and previous_sources.get(".github/workflows/research-evidence-2026-12-11.yml") == OLD_WORKFLOW_SHA256,
            "previous 438-source inventory identity differs")
    removed = sorted(set(previous_sources) - set(current_sources))
    require(not removed, "previous source removed: " + ", ".join(removed))
    changed = sorted(name for name, expected in previous_sources.items()
                     if current_sources[name] != expected)
    unexpected = sorted(set(changed) - set(ALLOWED_REPLACEMENTS))
    require(not unexpected,
            "undeclared replacement of a previous 438-scope source: " + ", ".join(unexpected))
    added = sorted(set(current_sources) - set(previous_sources))
    return {
        "schema": SCHEMA, "status": "permitted_transition",
        "previous_commit": PREVIOUS_COMMIT, "previous_scope": PREVIOUS_SCOPE,
        "previous_scope_sha256": PREVIOUS_SCOPE_SHA256,
        "earlier_390_source_manifest_sha256": EARLIER_SCOPE_SHA256,
        "immutable_files_sha256": dict(sorted(IMMUTABLE_FILES_SHA256.items())),
        "previous_source_count": len(previous_sources),
        "current_source_count": len(current_sources),
        "protected_previous_source_count": PREVIOUS_SOURCE_COUNT - len(ALLOWED_REPLACEMENTS),
        "unchanged_previous_source_count": len(previous_sources) - len(changed),
        "previous_source_digest_sha256": PREVIOUS_SOURCE_DIGEST,
        "current_source_digest_sha256": digest(current_sources),
        "allowed_replacements": list(ALLOWED_REPLACEMENTS),
        "replaced_sources": {name: {"previous_sha256": previous_sources[name],
                                     "current_sha256": current_sources[name]} for name in changed},
        "added_sources_sha256": {name: current_sources[name] for name in added},
        "removed_sources": [], "historical_artifacts_modified": False,
        "original_scientific_sources_changed": False,
        "new_model_inference": False, "solver_calls": 0,
        "scope": "Exact preservation of the 438-source PR18 snapshot except the two named integration files; both earlier manifests and replaced bytes remain pinned. This source transition does not assert numerical or scientific acceptance.",
    }


def original_input_bindings(root, current_sources):
    """Protect prior composition bytes in the next freeze's input contract."""
    return compare_current(root, current_sources)["immutable_files_sha256"]


def verify(root=ROOT):
    """Bind the permitted transition to the separate portability freeze."""
    from completion_tools import scope

    root = Path(root).resolve()
    require(scope.EXTENSION.as_posix() == NEW_SCOPE, "a separate versioned portability freeze is required")
    manifest, _ = scope.verify_byte_scope(root)
    current = scope.source_files(root)
    report = compare_current(root, current)
    require(manifest.get("files_sha256") == current
            and manifest.get("source_digest_sha256") == report["current_source_digest_sha256"],
            "new freeze does not bind the exact current inventory")
    require(all(manifest.get("original_inputs_sha256", {}).get(name) == expected
                for name, expected in IMMUTABLE_FILES_SHA256.items()),
            "new freeze omits an immutable prior composition binding")
    additions = manifest.get("new_source_files")
    require(isinstance(additions, list) and all(isinstance(name, str) for name in additions)
            and len(additions) == len(set(additions))
            and set(report["added_sources_sha256"]).issubset(additions),
            "new freeze omits or duplicates a declared source addition")
    report.update(status="verified", new_scope=NEW_SCOPE,
                  new_scope_sha256=scope.file_sha(root, NEW_SCOPE),
                  both_previous_manifests_preserved=True,
                  original_436_sources_preserved=True,
                  all_additions_declared_in_new_freeze=True)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("preflight", "verify"))
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    try:
        if args.action == "preflight":
            from completion_tools import scope
            report = compare_current(args.root, scope.source_files(args.root))
        else:
            report = verify(args.root)
    except (OSError, ValueError, KeyError, TypeError) as error:
        report = {"schema": SCHEMA, "status": "failed", "error": str(error),
                  "new_model_inference": False, "solver_calls": 0}
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return int(report["status"] == "failed")


if __name__ == "__main__":
    raise SystemExit(main())
