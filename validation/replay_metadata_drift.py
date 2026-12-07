"""Replay the archived bibliography drift without making new network claims."""
from __future__ import annotations

import argparse
import copy
import gzip
import hashlib
import json
from pathlib import Path
import zipfile

from concept_engine.metadata_conflicts import (
    ROOT, RESOLUTION_SCHEMA, Source, build_audit, default_sources, digest,
    load_source, verify_review_evidence,
)
from concept_engine.audit_online_bibliography import audit_metadata_conflicts

MANIFEST = Path("data/bibliography_drift_2026-12-07/manifest.json")
MANIFEST_SHA256 = "ff1e8a8b7636dfd328689f0607ebee503bb42f8a36c693d962af4fa79148ccae"
BASE_REGISTRY = "data/metadata_conflict_resolutions_2026-12-03.json"
FOLLOWUP_REGISTRY = "data/metadata_conflict_followup_resolutions_2026-12-03.json"
ALIAS_REGISTRY = "data/source_review_2026-12-06/doi-alias-resolution.json"
REVIEW_EVIDENCE = (
    "data/metadata_conflict_followup_evidence_2026-12-03.json",
    "data/metadata_conflict_additional_evidence_2026-12-04.json",
    "data/bibliography_primary_review_2026-12-04/metadata-index-evidence.json",
    "data/deferred_followup_2026-12-04/metadata-evidence.json",
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def verified_inputs(root=ROOT):
    root = Path(root)
    raw = (root / MANIFEST).read_bytes()
    require(sha(raw) == MANIFEST_SHA256, "Drift review manifest changed")
    manifest = json.loads(raw)
    archive_path = root / manifest["artifact"]["path"]
    archive_raw = archive_path.read_bytes()
    require(sha(archive_raw) == manifest["artifact"]["sha256"] and
            len(archive_raw) == manifest["artifact"]["size_bytes"],
            "Original failed-run artifact changed")
    with zipfile.ZipFile(archive_path) as archive:
        names = archive.namelist()
        require(len(names) == len(set(names)) and
                set(names) == set(manifest["artifact"]["members"]),
                "Original artifact member set changed")
        members = {name: archive.read(name) for name in names}
    for name, binding in manifest["artifact"]["members"].items():
        require(sha(members[name]) == binding["sha256"] and
                len(members[name]) == binding["size_bytes"],
                "Original artifact member changed: " + name)
    for name, expected in manifest["new_files_sha256"].items():
        require(sha((root / MANIFEST.parent / name).read_bytes()) == expected,
                "Reviewed metadata input changed: " + name)
    target = manifest["target"]
    old_raw = (root / target["previous_registry_path"]).read_bytes()
    require(sha(old_raw) == target["previous_registry_sha256"],
            "Historical resolution registry changed")
    old = json.loads(old_raw)
    require(len(old["decisions"]) == 1, "Unexpected predecessor decision coverage")
    previous = old["decisions"][0]
    require(digest(previous) == target["previous_decision_sha256"] and
            previous["resolution_id"] == target["previous_resolution_id"],
            "Historical resolution decision changed")
    active = json.loads((root / manifest["active_registry"]).read_bytes())
    require(len(active["decisions"]) == 1 and active["withdrawals"] == old["withdrawals"],
            "Unrelated decisions or withdrawals changed")
    decision = active["decisions"][0]
    require(decision["conflict_id"] == previous["conflict_id"] == target["conflict_id"] and
            decision["resolution_id"] == target["new_resolution_id"] and
            decision["selected_value"] == previous["selected_value"],
            "Byline review changed scope or selected publisher value")
    supersedes = decision["supersedes"]
    require(supersedes["decision_sha256"] == digest(previous) and
            supersedes["resolution_id"] == previous["resolution_id"] and
            supersedes["field_evidence_sha256"] == previous["evidence_sha256"] and
            supersedes["registry_path"] == target["previous_registry_path"] and
            supersedes["registry_sha256"] == target["previous_registry_sha256"],
            "New decision does not bind its exact predecessor")
    require({digest(a) for a in previous["reviewed_field_assertions"]} <=
            {digest(a) for a in decision["reviewed_field_assertions"]},
            "Historical provider assertions were dropped")
    evidence = load_source(root / manifest["review_evidence"])
    require(len(evidence.data["records"]) == 1, "Unexpected publisher review coverage")
    publisher_check = verify_review_evidence(evidence.data["records"][0], root,
                                             "pinned_metadata_extraction")
    require(publisher_check["raw_source_revalidated"] is False,
            "Retrieved publisher excerpt cannot claim raw publisher bytes")
    original = json.loads(members["metadata-conflicts.json"])
    stale = [row for row in original["findings"] if row["status"] == "resolution_stale"]
    require(len(stale) == 1 and stale[0]["conflict_id"] == target["conflict_id"] and
            stale[0]["resolution"]["reason"] == "field_observations_changed",
            "Original scheduled failure was relabelled or lost")
    require(json.loads(members["online-audit.json"])["problems"] == ["missing_artifact:csl"],
            "Original secondary missing-export failure changed")
    discovery = Source(manifest["artifact"]["path"] + "!discovery.json",
                       members["discovery.json"], json.loads(members["discovery.json"]))
    return manifest, discovery, old, active, publisher_check


def audit_current(discovery, registry_names, evidence_names, root=ROOT):
    defaults = default_sources(root)
    registries = [load_source(root / name) for name in registry_names]
    combined = {"schema": RESOLUTION_SCHEMA,
                "decisions": [d for registry in registries for d in registry.data["decisions"]],
                "withdrawals": [w for registry in registries for w in registry.data.get("withdrawals", [])]}
    report = build_audit(discovery=discovery, references=load_source(root / "data/references.json"),
        metadata=[load_source(path) for path in defaults["metadata"]],
        primary=[load_source(path) for path in defaults["primary"]],
        corrections=[load_source(path) for path in defaults["corrections"]],
        review_evidence=[load_source(root / name) for name in evidence_names],
        resolutions=combined, root=root, evidence_mode="pinned_metadata_extraction")
    report["resolution_registry"] = {"mode": "checked", "path": registries[0].label,
                                     "sha256": registries[0].sha256}
    bindings = [{"path": registry.label, "sha256": registry.sha256} for registry in registries[1:]]
    report["additional_resolution_registries"] = bindings
    counts, problems = audit_metadata_conflicts(report,
        references_sha256=report["references_input"]["sha256"], discovery_sha256=discovery.sha256,
        resolution_registry_sha256=registries[0].sha256,
        expected_resolution_ids=[decision["conflict_id"] for decision in combined["decisions"]],
        record_count=report["references_input"]["record_count"],
        additional_registry_bindings=bindings, resolution_document=combined)
    return report, {"counts": counts, "problems": problems}


def replay(root=ROOT):
    root = Path(root)
    manifest, discovery, old, active, publisher_check = verified_inputs(root)
    target = manifest["target"]
    before, before_check = audit_current(discovery,
        [BASE_REGISTRY, FOLLOWUP_REGISTRY, target["previous_registry_path"], ALIAS_REGISTRY],
        REVIEW_EVIDENCE, root)
    after, after_check = audit_current(discovery,
        [BASE_REGISTRY, FOLLOWUP_REGISTRY, manifest["active_registry"], ALIAS_REGISTRY],
        [*REVIEW_EVIDENCE, manifest["review_evidence"]], root)
    byline_before = next(f for f in before["findings"] if f["conflict_id"] == target["conflict_id"])
    byline_after = next(f for f in after["findings"] if f["conflict_id"] == target["conflict_id"])
    require(byline_before["status"] == "resolution_stale" and
            before_check["problems"] == ["metadata_conflict_stale_resolutions"],
            "Historical active decision must still fail on the changed assertion")
    require(not after_check["problems"] and byline_after["status"] == "resolved" and
            byline_after["resolution"]["resolution_id"] == target["new_resolution_id"],
            "New review failed the independently recounted metadata gate")
    require(after["summary"]["canonical_records_changed"] == after["summary"]["claims_promoted"] == 0,
            "Bibliographic replay must not promote claims or change canonical data")
    summary = {"schema": "keum.metadata-drift-replay.v1", "status": "passed",
        "source_run": copy.deepcopy(manifest["workflow_run"]),
        "source_archive_sha256": manifest["artifact"]["sha256"],
        "discovery_sha256": discovery.sha256, "references_input": after["references_input"],
        "old_decision_preserved": True, "original_failure_preserved": True,
        "before": {"summary": before["summary"], "metadata_gate": before_check},
        "after": {"summary": after["summary"], "metadata_gate": after_check},
        "byline": {"selected_value": byline_after["selected_value"],
                   "resolution_id": target["new_resolution_id"], "publisher_check": publisher_check},
        "new_online_provider_run": False, "full_online_reconciliation_status": "not_run",
        "independent_human_validation": False,
        "scope": "Exact archived discovery replay on current canonical inputs; fresh publisher metadata excerpt reviewed separately. No person-identity equivalence, scientific claims or whole-online-workflow pass asserted."}
    return summary, before, after


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build/bibliography-drift-replay")
    args = parser.parse_args(argv)
    require(not args.output.resolve().is_relative_to((ROOT / "data").resolve()),
            "Replay output cannot overwrite preserved evidence")
    try:
        summary, before, after = replay()
    except (ValueError, KeyError, TypeError, OSError, zipfile.BadZipFile) as exc:
        summary = {"schema": "keum.metadata-drift-replay.v1", "status": "failed", "error": str(exc)}
        args.output.mkdir(parents=True, exist_ok=True)
        (args.output / "replay.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
        print(json.dumps(summary, ensure_ascii=False))
        return 2
    args.output.mkdir(parents=True, exist_ok=True)
    for name, value in (("before.json.gz", before), ("after.json.gz", after)):
        raw = (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()
        (args.output / name).write_bytes(gzip.compress(raw, mtime=0))
    (args.output / "replay.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"status": summary["status"], "before_stale": before["summary"]["stale_resolutions"],
                      "after_stale": after["summary"]["stale_resolutions"], "output": str(args.output)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
