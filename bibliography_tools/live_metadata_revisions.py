"""Replay separately reviewed live metadata revisions without changing history.

Only the two explicitly reviewed changes in the retained 11 December CI input
are accepted. The old ledger, failed report, all observed values, and original
provider identities survive. Any subsequent unreviewed assertion still makes
the corresponding decision stale through the existing remediation verifier.
"""
from __future__ import annotations

import argparse
import copy
from datetime import datetime
import gzip
import hashlib
import io
import json
from pathlib import Path
import zipfile

from . import metadata_remediation as mr
from concept_engine.metadata_conflicts import digest, field_assertions

ROOT = mr.ROOT
DIRECTORY = "data/research_followup_2026-12-11/bibliography/metadata-revision"
MANIFEST = DIRECTORY + "/review.json"
LEDGER = DIRECTORY + "/remediation-ledger.json"
SCHEMA = "keum.bibliography.live-metadata-revisions.v1"


def require(condition, reason):
    if not condition:
        raise ValueError("Live metadata revision: " + reason)


def checked(binding, root):
    return json.loads(mr.bound_bytes(binding, root))


def verify_archive(receipt, root):
    """Verify the complete failed CI ZIP and its retained diagnostic members."""
    payload = bytearray()
    for part in receipt["parts"]:
        raw = mr.bound_bytes(part, root)
        require(len(raw) == part["bytes"], "archive part size differs")
        payload.extend(raw)
    require(len(payload) == receipt["artifact_bytes"] and
            hashlib.sha256(payload).hexdigest() == receipt["artifact_sha256"],
            "original CI archive differs")
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        for member, binding in receipt["files"].items():
            stored = (Path(root) / binding["path"]).read_bytes()
            raw = gzip.decompress(stored) if binding["path"].endswith(".gz") else stored
            require(hashlib.sha256(stored).hexdigest() == binding["stored_sha256"] and
                    hashlib.sha256(raw).hexdigest() == binding["sha256"] and
                    len(raw) == binding["bytes"] and raw == archive.read(member),
                    "retained CI member differs: " + member)
    log = mr.bound_bytes(receipt["job_log"], root)
    require(len(log) == receipt["job_log"]["bytes"], "job log size differs")
    return {"artifact_id": receipt["artifact_id"], "artifact_sha256": receipt["artifact_sha256"],
            "members_verified": len(receipt["files"]), "conclusion_preserved": receipt["conclusion"]}


def validate(root=ROOT, manifest_path=MANIFEST):
    """Require exact old/new decisions, reviewed assertions, and failed input."""
    root = Path(root).resolve()
    review = mr.read_json(root / manifest_path)
    require(review.get("schema") == SCHEMA, "unsupported review schema")
    require(review.get("reviewer_kind") == "ai_assisted_metadata_review" and
            review.get("reviewer") and review.get("rationale"), "missing explicit review provenance")
    require(datetime.fromisoformat(review["reviewed_at"]).tzinfo is not None, "review timezone required")
    for key in ("human_reviews_added", "canonical_records_changed", "scientific_claims_approved", "doi_merges"):
        require(review.get(key) == 0, "review exceeds metadata scope")
    old_ledger = checked(review["predecessor_ledger"], root)
    require(review["predecessor_ledger"]["path"] == mr.DEFAULT_LEDGER, "wrong predecessor ledger")
    old_registry = checked(old_ledger["active_registry"], root)
    new_registry = checked(review["active_registry"], root)
    new_ledger = checked(review["live_ledger"], root)
    expected_ledger = copy.deepcopy(old_ledger)
    expected_ledger["active_registry"] = review["active_registry"]
    require(new_ledger == expected_ledger, "live ledger changes more than the active registry")
    before = checked(review["failed_input"], root)
    failed = checked(review["failed_after"], root)
    require(before.get("input_errors") == [] and failed.get("input_errors") == [],
            "reviewed failure contains input errors")
    receipt = checked(review["archive_receipt"], root)
    require(receipt["run_id"] == 48818009145 and receipt["artifact_id"] == 16543475407 and
            receipt["commit"] == "0cd224992f24c0ff30ab92be6607e4033676ba7a" and
            receipt["conclusion"] == "failure" and
            receipt["artifact_sha256"] == "37887be3510a27b42c8ec79c53b4043f46f1b60ff81630aa83ea7a9dc8bb6697",
            "unexpected original failed run")
    archive = verify_archive(receipt, root)
    for key, member in (("failed_input", "metadata-conflicts.json"),
                        ("failed_after", "remediation/metadata-after.json")):
        require(review[key]["path"] == receipt["files"][member]["path"] and
                review[key]["sha256"] == receipt["files"][member]["sha256"],
                "reviewed report is not the original archived member")
    old = {d["conflict_id"]: d for d in old_registry["decisions"]}
    new = {d["conflict_id"]: d for d in new_registry["decisions"]}
    require(len(new) == len(new_registry["decisions"]) and set(old) == set(new),
            "revision adds, removes, or duplicates decisions")
    revisions = review["revisions"]
    revised_ids = [r["conflict_id"] for r in revisions]
    require(len(revised_ids) == len(set(revised_ids)) == 2, "exactly two distinct reviews required")
    expected = copy.deepcopy(old_registry)
    findings = {f["conflict_id"]: f for f in before["findings"]}
    stale = {f["conflict_id"]: f for f in failed["findings"] if f["status"] == "resolution_stale"}
    require(set(stale) == set(revised_ids), "review no longer matches preserved failure")
    for revision in revisions:
        cid = revision["conflict_id"]
        original, revised, finding = old[cid], new[cid], findings[cid]
        require(digest(original) == revision["old_decision_sha256"] and
                digest(revised) == revision["new_decision_sha256"] and
                digest(finding) == revision["input_finding_sha256"] and
                digest(stale[cid]) == revision["failed_finding_sha256"], "decision or finding binding differs")
        require(stale[cid]["resolution"] == {
            "resolution_id": original["resolution_id"], "status": "stale", "reason": "field_observations_changed"},
            "revision targets a different failure")
        for key in ("conflict_id", "subject", "field", "selected_value", "merge_permitted",
                    "canonical_records_changed", "scientific_claims_approved", "human_reviews_added", "verification"):
            require(revised.get(key) == original.get(key), "revision changes reviewed outcome or identity: " + key)
        require(revised["resolution_id"] != original["resolution_id"] and
                revised["reviewed_at"] == review["reviewed_at"] and
                revised["reviewer"] == review["reviewer"] and
                revised["reviewer_kind"] == review["reviewer_kind"] and
                revised["rationale"] == revision["rationale"], "revision provenance differs")
        assertions = {digest(a): a for a in original["reviewed_field_assertions"] +
                      field_assertions(finding["observed_values"])}
        require({digest(a): a for a in revised["reviewed_field_assertions"]} == assertions and
                len(revised["reviewed_field_assertions"]) == len(assertions),
                "revision accepts assertions outside the exact reviewed union")
        for binding in original["required_bindings"]:
            require(binding in revised["required_bindings"], "revision drops original primary evidence")
        for binding in (review["failed_input"], review["failed_after"]):
            require(binding in revised["required_bindings"], "revision is not bound to failure diagnostics")
        if revised["verification"]["type"] == "publisher_deposited_identity_review":
            mr.verify_identity_resolution(revised, finding, root)
        else:
            mr.verify_resolution(revised, finding, root, "pinned_metadata_extraction")
        expected["decisions"] = [revised if d["conflict_id"] == cid else d for d in expected["decisions"]]
    require(new_registry == expected, "unreviewed registry content changed")
    return review, {"status": "verified", "reviewed_revisions": len(revisions),
                    "archive": archive, "human_reviews_added": 0,
                    "scientific_claims_approved": 0, "raw_sources_revalidated": False}


def apply(report, root=ROOT):
    review, validation = validate(root)
    before, initial_audit = mr.apply_remediation(report, root)
    after, audit = mr.apply_remediation(report, root, review["live_ledger"]["path"])
    revised_ids = {row["conflict_id"] for row in review["revisions"]}
    require(digest(before["observations"]) == digest(after["observations"]), "observations changed")
    require([f["conflict_id"] for f in before["findings"]] ==
            [f["conflict_id"] for f in after["findings"]], "findings changed or reordered")
    for left, right in zip(before["findings"], after["findings"]):
        if left["conflict_id"] not in revised_ids:
            require(left == right, "unreviewed finding changed")
    audit["live_revision_review"] = {**validation, "review_manifest": MANIFEST,
        "review_manifest_sha256": hashlib.sha256((Path(root) / MANIFEST).read_bytes()).hexdigest(),
        "previous_summary": before["summary"],
        "previous_stale_decisions": [d for d in initial_audit["decisions"] if d["status"] == "stale"],
        "new_network_requests": 0, "canonical_records_changed": 0, "doi_merges": 0}
    return after, audit


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    review, validation = validate()
    before = checked(review["failed_input"], ROOT)
    after, audit = apply(before)
    require(after["summary"]["stale_resolutions"] == 0 and not after.get("input_errors"),
            "reviewed replay still fails")
    result = {"schema": SCHEMA, "status": "verified_archived_replay", "validation": validation,
              "before": checked(review["failed_after"], ROOT)["summary"],
              "after": after["summary"], "new_network_requests": 0}
    if args.output:
        path = args.output.resolve()
        require(path.is_relative_to(ROOT / "build"), "verification output must be under build/")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
