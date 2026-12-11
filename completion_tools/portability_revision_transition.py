"""Preserve the published 444-source scope during the second portability revision.

Exactly five named source replacements and one named new source are permitted.
All 439 other sources, every prior input binding, the 390/438/444 manifests and
the archived replaced bytes remain exact. No workflow or scientific criterion
is changed by this transition. This verifier never writes a composition freeze.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re

from completion_tools import snapshots

ROOT = snapshots.ROOT
SCHEMA = "keum.portability-revision-scope-transition.v1"
PREVIOUS_COMMIT = "3b69160e8bf91a0bc5d428de41aee2ce6289d9cd"
PREVIOUS_SCOPE = "data/completion_2026-12-10/research-scope-2026-12-11-portability.json"
PREVIOUS_SCOPE_SHA256 = "67da7d6296ca8c858b4fc4a55a15bdac8d925bbbdc86991f0265870cc80f8420"
PREVIOUS_SOURCE_COUNT = 444
PREVIOUS_SOURCE_DIGEST = "3c95dd4cfaa83263f0c9ebe9099b1fa491c5cdbd09d589d9e23c78c644f52431"
EARLIER_SCOPES_SHA256 = {
    "data/completion_2026-12-10/current-scope.json": "df6ceea5df8582d53960678b03d08cc1dd321813867b80123bd42389b2f93b40",
    "data/completion_2026-12-10/research-scope-2026-12-11.json": "92fb6e47b48ca0aa1d8843fb7efe0784d5efe27cae1e7c4044d7f814c8b7f109",
}
ARCHIVE = "data/research_continuation_2026-12-11/ci-portability-simd/previous-composition"
ARCHIVED_SCOPE = ARCHIVE + "/research-scope-2026-12-11-portability.json"
PROVENANCE_MANIFEST = ARCHIVE + "/manifest.json"
REPLACED_SOURCE_SHA256 = {
    "completion_tools/scope.py": "f3c81e204d44c7e4ab5646b0cade23c70d5598418aa92ccee1a84bc0018c1790",
    "completion_tools/portability_scope_transition.py": "01fe6a88425ee8cb2ae52f8cd2be9f91f6f6533c7d95131b8150e7a338ce3387",
    "completion_tools/test_portability_scope_transition.py": "47f9cb0e9427817ead449dabe3d3a11ce07e865fce1877eac390c353dd559a99",
    "research_tools/independent_transport_audit.py": "1d565ca316e4aa39e6f4563046a1f5b6024c1878ecd20b198b4f0f6ce953e3b8",
    "research_tools/test_independent_transport_audit.py": "189cfea748b3b5b97471f686b7b304868399ee1ce042a11e997903e4141e04de",
}
ALLOWED_REPLACEMENTS = tuple(sorted(REPLACED_SOURCE_SHA256))
ALLOWED_ADDITIONS = ("completion_tools/portability_revision_transition.py",)
IMMUTABLE_FILES_SHA256 = {
    **EARLIER_SCOPES_SHA256,
    PREVIOUS_SCOPE: PREVIOUS_SCOPE_SHA256,
    ARCHIVED_SCOPE: PREVIOUS_SCOPE_SHA256,
    **{ARCHIVE + "/" + Path(name).name: value for name, value in REPLACED_SOURCE_SHA256.items()},
    PROVENANCE_MANIFEST: "0b0b1b63cadeb48f0714493eebc7f0cf1d9b32bcc3cedd77807965bc7e894abf",
}
NEW_SCOPE = "data/completion_2026-12-10/research-scope-2026-12-11-portability-v2.json"


def require(condition, message):
    if not condition:
        raise ValueError("Portability revision transition: " + message)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":")).encode()).hexdigest()


def _validate_inventory(inventory):
    require(type(inventory) is dict and inventory, "missing hash inventory")
    for name, expected in inventory.items():
        snapshots.safe_name(name)
        require(type(expected) is str and re.fullmatch(r"[0-9a-f]{64}", expected),
                "invalid hash: " + name)


def _compare_current(root, current_sources):
    root = Path(root).resolve()
    _validate_inventory(current_sources)
    retained = {}
    for name, expected in IMMUTABLE_FILES_SHA256.items():
        raw = snapshots.safe_file(root, name).read_bytes()
        require(hashlib.sha256(raw).hexdigest() == expected,
                "immutable previous composition changed: " + name)
        retained[name] = raw
    require(retained[PREVIOUS_SCOPE] == retained[ARCHIVED_SCOPE],
            "previous 444-source manifest and archive differ")

    archived_sources = {PREVIOUS_SCOPE: PREVIOUS_SCOPE_SHA256, **REPLACED_SOURCE_SHA256}
    expected_archives = {
        name: {"archive": Path(name).name, "sha256": value,
               "bytes": len(retained[ARCHIVE + "/" + Path(name).name])}
        for name, value in archived_sources.items()
    }
    provenance = json.loads(retained[PROVENANCE_MANIFEST])
    require(provenance.get("schema") == "keum.research-portability-simd-prior-composition.v1"
            and provenance.get("previous_commit") == PREVIOUS_COMMIT
            and provenance.get("previous_source_count") == PREVIOUS_SOURCE_COUNT
            and provenance.get("previous_scope_path") == PREVIOUS_SCOPE
            and provenance.get("files") == expected_archives
            and provenance.get("original_scope_replaced") is False
            and provenance.get("original_scientific_evidence_modified") is False,
            "archived prior composition provenance differs")

    previous = json.loads(retained[PREVIOUS_SCOPE])
    previous_sources = previous.get("files_sha256")
    previous_inputs = previous.get("original_inputs_sha256")
    _validate_inventory(previous_sources)
    _validate_inventory(previous_inputs)
    require(previous.get("schema") == "keum.composed-research-scope.v1"
            and len(previous_sources) == PREVIOUS_SOURCE_COUNT
            and previous.get("source_digest_sha256") == digest(previous_sources) == PREVIOUS_SOURCE_DIGEST
            and all(previous_sources.get(name) == value for name, value in REPLACED_SOURCE_SHA256.items()),
            "previous 444-source inventory identity differs")
    removed = sorted(set(previous_sources) - set(current_sources))
    require(not removed, "previous source removed: " + ", ".join(removed))
    changed = sorted(name for name, expected in previous_sources.items() if current_sources[name] != expected)
    unexpected = sorted(set(changed) - set(ALLOWED_REPLACEMENTS))
    require(not unexpected,
            "undeclared replacement of a previous 444-scope source: " + ", ".join(unexpected))
    added = sorted(set(current_sources) - set(previous_sources))
    require(added == list(ALLOWED_ADDITIONS),
            "source additions differ from the single declared revision verifier: " + ", ".join(added))

    bindings = dict(previous_inputs)
    for name, value in IMMUTABLE_FILES_SHA256.items():
        require(name not in bindings or bindings[name] == value, "conflicting inherited input binding")
        bindings[name] = value
    report = {
        "schema": SCHEMA, "status": "permitted_transition",
        "previous_commit": PREVIOUS_COMMIT, "previous_scope": PREVIOUS_SCOPE,
        "previous_scope_sha256": PREVIOUS_SCOPE_SHA256,
        "immutable_files_sha256": dict(sorted(IMMUTABLE_FILES_SHA256.items())),
        "previous_source_count": len(previous_sources), "current_source_count": len(current_sources),
        "protected_previous_source_count": PREVIOUS_SOURCE_COUNT - len(ALLOWED_REPLACEMENTS),
        "unchanged_previous_source_count": len(previous_sources) - len(changed),
        "previous_source_digest_sha256": PREVIOUS_SOURCE_DIGEST,
        "current_source_digest_sha256": digest(current_sources),
        "inherited_input_count": len(previous_inputs), "inherited_input_digest_sha256": digest(previous_inputs),
        "allowed_replacements": list(ALLOWED_REPLACEMENTS), "allowed_additions": list(ALLOWED_ADDITIONS),
        "replaced_sources": {name: {"previous_sha256": previous_sources[name],
                                     "current_sha256": current_sources[name]} for name in changed},
        "added_sources_sha256": {name: current_sources[name] for name in added},
        "removed_sources": [], "historical_artifacts_modified": False,
        "original_scientific_sources_changed": False, "workflows_changed": False,
        "new_model_inference": False, "solver_calls": 0,
        "scope": "Preserve all 444-source PR18 bindings, except five named portability integration replacements; exactly one revision verifier is added. The 439 other sources, all prior inputs, three published manifests and replaced bytes remain exact. This source transition asserts no numerical or scientific acceptance.",
    }
    return report, dict(sorted(bindings.items()))


def compare_current(root, current_sources):
    """Read-only preflight; never create or replace a composition freeze."""
    return _compare_current(root, current_sources)[0]


def original_input_bindings(root, current_sources):
    """Carry every published 444-scope input and the new archives into v2."""
    return _compare_current(root, current_sources)[1]


def verify(root=ROOT):
    from completion_tools import scope

    root = Path(root).resolve()
    require(scope.EXTENSION.as_posix() == NEW_SCOPE, "a separate v2 portability freeze is required")
    manifest, _ = scope.verify_byte_scope(root)
    current = scope.source_files(root)
    report, bindings = _compare_current(root, current)
    require(manifest.get("files_sha256") == current
            and manifest.get("source_digest_sha256") == report["current_source_digest_sha256"],
            "new freeze does not bind the exact current inventory")
    require(all(manifest.get("original_inputs_sha256", {}).get(name) == expected
                for name, expected in bindings.items()),
            "new freeze omits or changes an inherited or immutable input binding")
    additions = manifest.get("new_source_files")
    require(type(additions) is list and all(type(name) is str for name in additions)
            and len(additions) == len(set(additions))
            and set(ALLOWED_ADDITIONS).issubset(additions),
            "new freeze omits or duplicates the declared source addition")
    report.update(status="verified", new_scope=NEW_SCOPE,
                  new_scope_sha256=scope.file_sha(root, NEW_SCOPE),
                  all_three_previous_manifests_preserved=True,
                  original_439_sources_preserved=True,
                  every_previous_input_binding_preserved=True,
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
