"""Migrate checksum-bound historical selections, never infer missing snapshots.

A migration preserves the original review attribution and decision. It adds
explicit metadata expectations from an already pinned discovery snapshot; it
is not another editorial or full-text review. Unbound historical reports remain
read-only provenance and cannot be fed to an importer.
"""
from __future__ import annotations

import argparse
import copy
import gzip
import hashlib
import json
from datetime import date
from pathlib import Path

if __package__:
    from .review_identity import (SELECTION_SCHEMA, bound_candidates, candidate_doi,
        normalize, normalize_doi, validate_snapshot)
else:
    from review_identity import (SELECTION_SCHEMA, bound_candidates, candidate_doi,
        normalize, normalize_doi, validate_snapshot)


def migrate_selection(discovery_bytes, document, migrated_at):
    date.fromisoformat(migrated_at)
    if not isinstance(document, dict) or document.get("schema") not in {"keum.bibliography.editorial-selection.v1", "keum.bibliography.domain_selection.v1", "keum.bibliography-editorial-selection.v1"}:
        raise ValueError("Only explicitly checksum-bound v1 selections can be migrated")
    digest = validate_snapshot(discovery_bytes, document.get("source_artifact_sha256"))
    discovery = json.loads(discovery_bytes)
    candidates = discovery.get("candidates", [])
    lookup = {row["id"]: row for row in candidates}
    if len(lookup) != len(candidates):
        raise ValueError("Duplicate discovery candidate IDs")
    selections = document.get("selections")
    if not isinstance(selections, list):
        raise ValueError("Historical selection list required")
    migrated = copy.deepcopy(document)
    migrated.update(schema=SELECTION_SCHEMA, snapshot={
        "discovery_sha256": digest,
        "artifact_id": document.get("source_artifact_id", document.get("artifact_id")),
        "head_sha": document.get("source_commit"),
    }, migration={
        "migrated_at": migrated_at,
        "method": "Expected author/year copied from the exact discovery bytes already bound by the historical decision SHA-256; historical DOI/title checked before migration",
        "new_editorial_reviews": 0,
        "full_text_reviews_added": 0,
        "original_document_sha256": hashlib.sha256(json.dumps(document, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest(),
        "original_document_digest_format": "canonical-json-utf8 (not original file bytes)",
    })
    for selection in migrated["selections"]:
        row = lookup.get(selection.get("candidate_id"))
        if row is None:
            raise ValueError("Historical candidate is absent from the pinned snapshot")
        if not selection.get("candidate_doi") or not selection.get("candidate_title"):
            raise ValueError("ID-only historical selection cannot be migrated")
        if normalize_doi(selection["candidate_doi"]) != candidate_doi(row):
            raise ValueError("Historical selection DOI does not match the pinned candidate")
        if normalize(selection["candidate_title"]) != normalize(row.get("title")):
            raise ValueError("Historical selection title does not match the pinned candidate")
        for field in ("author", "year"):
            if "candidate_" + field in selection and str(selection["candidate_" + field]) != str(row.get(field)):
                raise ValueError("Historical selection " + field + " does not match the pinned candidate")
        selection.update(expected_doi=candidate_doi(row), expected_title=row.get("title"),
                         expected_author=row.get("author", ""), expected_year=row.get("year"))
    bound_candidates(discovery_bytes, migrated, SELECTION_SCHEMA, "selections")
    return migrated


def historical_inventory(directory):
    rows = []
    for path in sorted(Path(directory).glob("bibliography_discovery_review*.json")):
        raw = path.read_bytes()
        document = json.loads(raw)
        has_binding = isinstance(document.get("source_artifact_sha256"), str) and len(document["source_artifact_sha256"]) == 64
        rows.append({"path": path.name, "sha256": hashlib.sha256(raw).hexdigest(),
                     "schema": document.get("schema"), "artifact_id": document.get("artifact_id"),
                     "has_discovery_digest": has_binding,
                     "status": "historical_result_report_not_an_import_manifest",
                     "replay_status": "separate_bound_selection_and_snapshot_available" if path.name.endswith("batch45.json") else "blocked_missing_original_snapshot_binding_or_executable_decisions",
                     "reason": "Reports remain preserved; IDs are never rebound to a newer snapshot, and absent metadata/provenance is not reconstructed as a new review"})
    return {"schema": "keum.bibliography.historical-migration-audit.v1", "reports": rows,
            "report_count": len(rows), "new_editorial_reviews": 0, "full_text_reviews_added": 0,
            "policy": "Historical result reports cannot be imported. Only checksum-bound selections with matching recorded DOI/title can be migrated to v2."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--discovery", required=True, type=Path)
    parser.add_argument("--selection", required=True, type=Path)
    parser.add_argument("--migrated-at", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    raw = args.discovery.read_bytes()
    if args.discovery.suffix == ".gz":
        raw = gzip.decompress(raw)
    migrated = migrate_selection(raw, json.loads(args.selection.read_bytes()), args.migrated_at)
    with args.output.open("x", encoding="utf-8") as output:
        output.write(json.dumps(migrated, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"migrated": len(migrated["selections"]), "new_editorial_reviews": 0,
                      "source_artifact_sha256": migrated["snapshot"]["discovery_sha256"]}))


if __name__ == "__main__":
    main()
