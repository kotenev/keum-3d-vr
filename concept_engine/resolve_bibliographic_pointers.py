"""Apply an explicit, hash-bound metadata review to existing bibliography IDs.

This validates a recorded decision and its inputs. It does not independently
prove the publisher/library metadata, read a book, or validate a KEUM claim.
The programmatic entry point is pure; the CLI defaults to validation only.
"""

import argparse
import copy
import hashlib
import json
import math
from pathlib import Path
import re
import tempfile


EVIDENCE_SCHEMA = "bibliography-pointer-evidence.v1"
PLAN_SCHEMA = "bibliography-pointer-canonical-updates.v1"
OPERATION = "update_metadata_of_existing_ids_only"
METADATA_FIELDS = frozenset({
    "author", "title", "year", "publication_type", "publisher", "edition",
    "volume", "series", "translator", "editor", "isbns", "url", "language", "version",
})
REVIEW_FIELDS = frozenset({
    "status", "reviewer", "reviewed_at", "review_method", "metadata_sources",
    "metadata_snapshot", "metadata_snapshot_sha256", "pointer_resolution_id",
    "original_record_sha256", "metadata_note", "locator", "relevance_note",
    "full_text_reviewed", "scientific_evidence_for_claim",
})
FORBIDDEN_PROMOTIONS = frozenset({
    "scientific_verified", "primary_verified", "full_text_reviewed",
    "scientific_evidence_for_claim", "page_claim_supported", "whole_work_read",
    "body_text_read", "concept_links_changed",
})


def canonical_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def sha256(value):
    return hashlib.sha256(value).hexdigest()


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key: " + key)
        result[key] = value
    return result


def _finite_float(value):
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("nonfinite JSON value")
    return result


def load_json_bytes(value):
    if not isinstance(value, bytes):
        raise ValueError("exact JSON bytes required")
    return json.loads(value, object_pairs_hook=_unique_pairs,
                      parse_float=_finite_float,
                      parse_constant=lambda _: (_ for _ in ()).throw(
                          ValueError("nonfinite JSON value")))


def _indexed(rows, key, label):
    if not isinstance(rows, list):
        raise ValueError(label + " must be a list")
    result = {}
    for row in rows:
        value = row.get(key) if isinstance(row, dict) else None
        if not isinstance(value, str) or not value.strip() or value in result:
            raise ValueError(label + " contains a missing or duplicate " + key)
        result[value] = row
    return result


def _nonempty(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(label + " must be nonempty text")


def _no_promotions(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if key in FORBIDDEN_PROMOTIONS and child is not False:
                raise ValueError("metadata review cannot promote " + key)
            _no_promotions(child)
    elif isinstance(value, list):
        for child in value:
            _no_promotions(child)


def _isbn(value):
    if not isinstance(value, str):
        return False
    digits = value.replace("-", "").replace(" ", "").upper()
    if re.fullmatch(r"\d{13}", digits):
        return sum(int(c) * (1 if i % 2 == 0 else 3)
                   for i, c in enumerate(digits)) % 10 == 0
    if re.fullmatch(r"\d{9}[\dX]", digits):
        return sum((10 - i) * (10 if c == "X" else int(c))
                   for i, c in enumerate(digits)) % 11 == 0
    return False


def stage(references, plan, *, evidence_bytes):
    """Return (updated_copy, report) after validating every input before edits.

    The manifest must itself pin the exact evidence bytes. Passing an arbitrary
    digest to this function is not a substitute. Complete original rows, not
    just IDs, are bound to the review; unrelated canonical rows may evolve.
    """
    if not isinstance(plan, dict) or plan.get("schema_version") != PLAN_SCHEMA:
        raise ValueError("unsupported pointer plan schema")
    if plan.get("operation") != OPERATION:
        raise ValueError("only existing-row metadata updates are supported")
    if not isinstance(evidence_bytes, bytes):
        raise ValueError("exact evidence_bytes are required")
    digest = sha256(evidence_bytes)
    if plan.get("evidence_sha256") != digest:
        raise ValueError("evidence snapshot SHA-256 mismatch")
    evidence = load_json_bytes(evidence_bytes)
    if not isinstance(evidence, dict) or evidence.get("schema_version") != EVIDENCE_SCHEMA:
        raise ValueError("unsupported pointer evidence schema")
    if not isinstance(references, dict):
        raise ValueError("references must be an object")
    originals = _indexed(references.get("records"), "id", "canonical records")
    decisions = _indexed(evidence.get("resolutions"), "id", "evidence resolutions")
    by_reference = _indexed(evidence.get("resolutions"), "reference_id", "resolution references")
    sources = _indexed(evidence.get("sources"), "id", "metadata sources")
    updates = _indexed(plan.get("canonical_updates"), "reference_id", "plan targets")
    _no_promotions(evidence)
    _no_promotions(plan.get("canonical_updates"))
    _nonempty(plan.get("evidence_path"), "evidence path")
    _nonempty(evidence.get("reviewer"), "reviewer")
    _nonempty(evidence.get("reviewed_at"), "review date")
    approved, blocked = set(), set()
    for rid, decision in by_reference.items():
        if rid not in originals:
            raise ValueError("resolution would add an unknown ID: " + rid)
        status = decision.get("status")
        if status == "resolved_metadata_pointer":
            approved.add(rid)
        elif status == "blocked_unidentified_materials":
            blocked.add(rid)
            if decision.get("canonical_updates") is not None:
                raise ValueError("blocked decision contains updates")
        else:
            raise ValueError("unknown pointer resolution status")
        original = decision.get("original_record")
        if (not isinstance(original, dict) or original.get("id") != rid or
                decision.get("original_record_sha256") != sha256(canonical_bytes(original))):
            raise ValueError("review original identity SHA-256 mismatch: " + rid)
        # A blocked original is also bound: resolving other rows must not silently
        # overwrite or pretend that a separately changed pointer is still held.
        if originals[rid] != original:
            raise ValueError("canonical original row changed: " + rid)
        source_ids = decision.get("source_ids")
        if (not isinstance(source_ids, list) or not source_ids or
                any(not isinstance(sid, str) for sid in source_ids) or
                len(source_ids) != len(set(source_ids)) or any(sid not in sources for sid in source_ids)):
            raise ValueError("missing, duplicate or unknown metadata source")
        for sid in source_ids:
            source = sources[sid]
            for key in ("url", "authority", "locator", "capture_mode"):
                _nonempty(source.get(key), "source " + key)
            if not source["url"].startswith(("https://", "http://")):
                raise ValueError("metadata source must have a public HTTP(S) URL")
    blocked_ids = plan.get("blocked_reference_ids")
    if (not isinstance(blocked_ids, list) or
            any(not isinstance(rid, str) for rid in blocked_ids) or
            len(blocked_ids) != len(set(blocked_ids)) or
            set(updates) != approved or set(blocked_ids) != blocked):
        raise ValueError("plan target set must match all approved and blocked decisions")
    if plan.get("identity_decisions") != evidence.get("identity_decisions"):
        raise ValueError("identity decisions differ from the bound evidence")
    validated = []
    for rid, item in updates.items():
        decision = decisions.get(item.get("resolution_id"))
        if decision is None or decision.get("reference_id") != rid:
            raise ValueError("plan resolution identity mismatch")
        original = originals[rid]
        if (item.get("expected_original_record") != original or
                item.get("expected_original_record_sha256") != sha256(canonical_bytes(original))):
            raise ValueError("plan original row SHA-256 mismatch: " + rid)
        changes = item.get("canonical_updates")
        if not isinstance(changes, dict) or set(changes) - (METADATA_FIELDS | {"verification", "review"}):
            raise ValueError("unauthorized canonical field update")
        selected = decision.get("selected_metadata")
        if not isinstance(selected, dict) or set(selected) - METADATA_FIELDS:
            raise ValueError("unauthorized reviewed metadata field")
        if {k: v for k, v in changes.items() if k not in {"verification", "review"}} != selected:
            raise ValueError("canonical metadata differs from the bound review")
        for key, value in selected.items():
            if key == "isbns":
                if (not isinstance(value, list) or not value or
                        not all(_isbn(i) for i in value) or len(value) != len(set(value))):
                    raise ValueError("invalid or duplicate ISBN")
            else:
                _nonempty(value, "metadata " + key)
        if not selected.get("url", "").startswith(("https://", "http://")):
            raise ValueError("selected metadata must provide a concrete HTTP(S) source URL")
        if changes.get("verification") != "editor-reviewed-metadata":
            raise ValueError("only metadata verification status is permitted")
        review = changes.get("review")
        if not isinstance(review, dict) or set(review) != REVIEW_FIELDS:
            raise ValueError("unexpected or missing review fields")
        required = {
            "status": "approved", "reviewer": evidence["reviewer"],
            "reviewed_at": evidence["reviewed_at"],
            "metadata_snapshot": plan["evidence_path"], "metadata_snapshot_sha256": digest,
            "pointer_resolution_id": decision["id"],
            "original_record_sha256": decision["original_record_sha256"],
            "metadata_sources": [sources[sid]["url"] for sid in decision["source_ids"]],
            "full_text_reviewed": False, "scientific_evidence_for_claim": False,
        }
        if any(review.get(k) != v for k, v in required.items()):
            raise ValueError("review provenance does not match the bound evidence")
        for key in REVIEW_FIELDS - set(required):
            _nonempty(review.get(key), "review " + key)
        validated.append((rid, changes))
    # No mutation of caller objects occurs before or after this point.
    result = copy.deepcopy(references)
    result_rows = {row["id"]: row for row in result["records"]}
    for rid, changes in validated:
        result_rows[rid].update(copy.deepcopy(changes))
    report = {
        "status": "validated", "evidence_sha256": digest,
        "updated_count": len(validated), "updated_ids": [rid for rid, _ in validated],
        "blocked_ids": sorted(blocked), "reference_count_before": len(originals),
        "reference_count_after": len(result["records"]),
        "added_ids": [], "deleted_ids": [], "concept_link_changes": 0,
        "scientific_or_page_verification_promotions": 0,
        "identity_decisions_applied": False,
        "source_bytes_revalidated": False,
        "validation_scope": "pinned metadata-review replay; no new publisher retrieval or semantic proof",
    }
    return result, report


def verify_applied(references, plan, *, evidence_bytes):
    """Verify already-published rows against an explicit replay; never update.

    Only approved rows are replaced with their recorded originals in a private
    replay baseline. The live rows are then compared in full with the replay.
    Missing/duplicated IDs and a changed blocked row still fail closed.
    """
    if not isinstance(references, dict):
        raise ValueError("references must be an object")
    current = _indexed(references.get("records"), "id", "canonical records")
    evidence = load_json_bytes(evidence_bytes)
    decisions = _indexed(evidence.get("resolutions"), "reference_id", "resolution references")
    baseline = copy.deepcopy(references)
    rows = {r["id"]: r for r in baseline["records"]}
    for rid, decision in decisions.items():
        if rid not in rows:
            raise ValueError("applied reference ID is missing: " + rid)
        if decision.get("status") == "resolved_metadata_pointer":
            original = decision.get("original_record")
            if not isinstance(original, dict):
                raise ValueError("missing recorded original row")
            rows[rid].clear()
            rows[rid].update(copy.deepcopy(original))
    expected, report = stage(baseline, plan, evidence_bytes=evidence_bytes)
    expected_rows = {r["id"]: r for r in expected["records"]}
    approved_ids = list(report["updated_ids"])
    for rid in approved_ids:
        if current[rid] != expected_rows[rid]:
            raise ValueError("applied canonical row differs from recorded replay: " + rid)
    report.update(status="verified_applied", verified_count=len(approved_ids),
                  verified_ids=approved_ids, updated_count=0, updated_ids=[])
    return report


def _write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        handle.write(data)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--references", type=Path, default=Path("data/references.json"))
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--output", type=Path, help="write a staged copy to a separate path")
    mode.add_argument("--apply", action="store_true", help="explicitly update the references input after all checks")
    mode.add_argument("--verify-applied", action="store_true", help="verify published rows against exact recorded replay; no updates")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args(argv)
    if args.output and args.output.resolve() == args.references.resolve():
        parser.error("--output must be separate from --references; use --apply for an explicit canonical update")
    protected = {args.references.resolve(), args.plan.resolve(), args.evidence.resolve()}
    if args.report and args.report.resolve() in protected:
        parser.error("report path must not overwrite an input")
    if args.output and (args.output.resolve() in protected or
                        (args.report and args.output.resolve() == args.report.resolve())):
        parser.error("staged output path must not overwrite an input or report")
    references, plan = load_json_bytes(args.references.read_bytes()), load_json_bytes(args.plan.read_bytes())
    if args.verify_applied:
        report = verify_applied(references, plan, evidence_bytes=args.evidence.read_bytes())
        result = None
    else:
        result, report = stage(references, plan, evidence_bytes=args.evidence.read_bytes())
    report["mode"] = ("verify_applied" if args.verify_applied else "apply" if args.apply
                      else "staged_copy" if args.output else "dry_run")
    if args.output:
        _write_json(args.output, result)
    elif args.apply:
        _write_json(args.references, result)
    if args.report:
        _write_json(args.report, report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
