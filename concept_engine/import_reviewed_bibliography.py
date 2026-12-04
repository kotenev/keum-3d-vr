"""Stage snapshot-bound editorial bibliography additions without canonical writes.

The library and CLI use the same exact-byte, identity and provenance checks.
Candidate IDs are local to one discovery snapshot and never authorize an import
by themselves. Page locators and scientific claim approvals are separate work.
"""
from __future__ import annotations

import argparse
import copy
import gzip
import hashlib
import json
from pathlib import Path

if __package__:
    from .bibliography_dedup import isbn13
    from .primary_author_evidence import MODES as PRIMARY_MODES, validate_author_only_result, verify_primary_author
    from .primary_metadata_review import canonical_primary_review, validate_primary_metadata_result, verify_primary_metadata
    from .review_identity import (REVIEW_SCHEMA, bound_candidates, candidate_doi,
        normalize, normalize_doi, require_https, validate_candidate,
        validate_provenance, validate_snapshot)
    from .validate_bibliography import validate
    from .verify_bibliography_batch import apply_corrections, metadata_check
else:
    from bibliography_dedup import isbn13
    from primary_author_evidence import MODES as PRIMARY_MODES, validate_author_only_result, verify_primary_author
    from primary_metadata_review import canonical_primary_review, validate_primary_metadata_result, verify_primary_metadata
    from review_identity import (REVIEW_SCHEMA, bound_candidates, candidate_doi,
        normalize, normalize_doi, require_https, validate_candidate,
        validate_provenance, validate_snapshot)
    from validate_bibliography import validate
    from verify_bibliography_batch import apply_corrections, metadata_check

ROOT = Path(__file__).resolve().parents[1]
OVERRIDE_FIELDS = {"title", "author", "year", "url", "doi", "publisher", "isbn", "isbns",
                   "publication_type", "container_title", "container_isbn", "pages", "volume", "issue",
                   "article_number", "contributor_role", "editor"}


def reviewed_record(row, review):
    """Apply explicit metadata corrections only after raw identity validation."""
    validate_provenance(review)
    sources = review.get("metadata_sources") or [review.get("metadata_source")]
    if not isinstance(sources, list) or not sources:
        raise ValueError("Metadata source URLs required")
    for url in sources:
        require_https(url)
    updates = review.get("reviewed_metadata", {})
    if not isinstance(updates, dict) or set(updates) - OVERRIDE_FIELDS:
        raise ValueError("Unsupported reviewed metadata override")
    if updates and (not isinstance(review.get("metadata_note"), str) or not review["metadata_note"].strip()):
        raise ValueError("Reviewed metadata overrides require an explicit sourced rationale")
    # Stable field order is required for exact-byte replay across Python processes.
    result = {key: copy.deepcopy(row[key]) for key in sorted(OVERRIDE_FIELDS) if row.get(key) is not None}
    result.update(copy.deepcopy(updates))
    if "doi" in updates and normalize_doi(updates["doi"]) != candidate_doi(row):
        raise ValueError("DOI identity changes require a separate editorial identity review")
    if candidate_doi(result) != candidate_doi(row):
        raise ValueError("Reviewed metadata changes DOI identity")
    for key in ("title", "author", "year", "url"):
        if not result.get(key) or isinstance(result[key], bool):
            raise ValueError("Incomplete reviewed metadata: " + key)
    require_https(result["url"])
    for key in ("isbns", "container_isbn"):
        if key in result and (not isinstance(result[key], list) or not result[key] or any(not isbn13(i) for i in result[key])):
            raise ValueError("Invalid reviewed ISBN list")
    if "isbn" in result and not isbn13(result["isbn"]):
        raise ValueError("Invalid reviewed ISBN")
    if result.get("publication_type") == "book-chapter" and ("isbn" in result or "isbns" in result):
        raise ValueError("A chapter's container ISBN cannot identify the chapter")
    doi = candidate_doi(result)
    if doi:
        result["doi"] = doi
    result["year"] = str(result["year"])
    return result


def duplicate_candidates(row, records):
    """Hold possible duplicates for work/edition review; never merge by title."""
    doi = candidate_doi(row)
    title, author = normalize(row.get("title")), normalize(row.get("author"))
    found = []
    for existing in records:
        existing_doi = candidate_doi(existing)
        old_title, old_author = normalize(existing.get("title")), normalize(existing.get("author"))
        if doi and existing_doi == doi:
            found.append({"reference_id": existing["id"], "reason": "existing_doi_requires_identity_review"})
        elif title and old_title == title and author == old_author:
            found.append({"reference_id": existing["id"], "reason": "same_title_author_requires_work_review"})
        elif author and author == old_author and str(row.get("year")) == str(existing.get("year")):
            short, long = sorted((title, old_title), key=len)
            if len(short.split()) >= 3 and long.startswith(short + " "):
                found.append({"reference_id": existing["id"], "reason": "possible_subtitle_variant_requires_work_review"})
    return found


def verified_metadata_snapshots(manifest, metadata_bytes):
    binding = manifest.get("metadata_snapshot")
    if binding is None:
        if metadata_bytes is not None:
            raise ValueError("Metadata bytes require a manifest digest binding")
        return None
    if not isinstance(binding, dict):
        raise ValueError("Invalid metadata snapshot binding")
    try:
        validate_snapshot(metadata_bytes, binding.get("sha256"))
    except ValueError as exc:
        raise ValueError("Metadata snapshot integrity failure: " + str(exc)) from exc
    value = json.loads(metadata_bytes)
    snapshots = value.get("snapshots", value)
    if not isinstance(snapshots, dict):
        raise ValueError("Metadata snapshots must be a DOI mapping")
    return snapshots


def stage(catalog, references, discovery_bytes, review_manifest, *, metadata_bytes=None,
          primary_evidence_bytes=None, primary_source_bytes=None, primary_mode="raw_source"):
    """Stage approved rows from the exact snapshot named by a v2 manifest.

    Callers must pass the original (decompressed, if stored as gzip) JSON bytes.
    A parsed discovery object or an unbound review list fails closed.
    """
    if primary_mode not in PRIMARY_MODES:
        raise ValueError("Unknown primary evidence mode")
    if not isinstance(review_manifest, dict) or review_manifest.get("schema") != REVIEW_SCHEMA:
        raise ValueError("Snapshot-bound v2 review manifest required; migrate eligible historical decisions first")
    metadata_snapshots = verified_metadata_snapshots(review_manifest, metadata_bytes)
    candidates, reviews, digest = bound_candidates(discovery_bytes, review_manifest, REVIEW_SCHEMA, "reviews",
        primary_metadata_context={"metadata_snapshots": metadata_snapshots, "evidence_bytes": primary_evidence_bytes,
                                  "source_bytes": primary_source_bytes, "mode": primary_mode})
    catalog, references = copy.deepcopy(catalog), copy.deepcopy(references)
    concepts = {x["id"]: x for x in catalog}
    accepted, decisions, primary_verifications, metadata_verifications = [], [], [], []
    for review in reviews:
        if review.get("status") != "approved":
            decisions.append({"candidate_id": review["candidate_id"], "status": "not_approved"})
            continue
        ids = review.get("concept_ids", [])
        if not ids or any(type(i) is not int or i not in concepts for i in ids) or len(set(ids)) != len(ids):
            raise ValueError("Explicit unique valid concept IDs required")
        original = candidates[review["candidate_id"]]
        verification_candidate = original
        correction = review.get("metadata_correction")
        primary_binding = review.get("primary_author_evidence")
        primary_proof = None
        metadata_proof = None
        if "primary_metadata_review" in review:
            if metadata_snapshots is None or "metadata_correction" in review or "primary_author_evidence" in review:
                raise ValueError("Primary metadata exceptions require bound metadata and cannot combine with legacy corrections")
            metadata_proof = verify_primary_metadata(original, review,
                metadata_snapshots.get(candidate_doi(original), {}), primary_evidence_bytes,
                primary_source_bytes, primary_mode, digest)
            metadata_verifications.append(metadata_proof)
        if primary_binding is not None:
            if metadata_snapshots is None or correction is not None:
                raise ValueError("Primary author exceptions require bound metadata and cannot be combined with other corrections")
            snapshot = metadata_snapshots.get(candidate_doi(original), {})
            primary_proof = verify_primary_author(original, review, snapshot,
                primary_evidence_bytes, primary_source_bytes, primary_mode)
            primary_verifications.append(primary_proof)
        if correction is not None:
            if metadata_snapshots is None or not isinstance(correction, dict):
                raise ValueError("Explicit author/year corrections require a bound metadata snapshot")
            corrected_rows, _ = apply_corrections(
                [original], [review],
                {"source_artifact_sha256": digest, "corrections": [correction]},
                metadata_snapshots, digest)
            verification_candidate = corrected_rows[0]
        if metadata_snapshots is not None:
            snapshot = metadata_snapshots.get(candidate_doi(original), {})
            verdict = metadata_check(verification_candidate, snapshot)
            allowed_reasons = ({"author_or_contributor_mismatch"} if primary_proof else
                               set(metadata_proof["allowed_metadata_reasons"]) if metadata_proof else set())
            unresolved = [reason for reason in verdict["reasons"]
                          if verdict["status"] != "held_for_review" or reason not in allowed_reasons]
            if unresolved:
                raise ValueError("Candidate fails bound metadata verification: " + repr(unresolved))
            for review_field, snapshot_field in (("metadata_response_sha256", "response_sha256"),
                                                  ("metadata_message_sha256", "message_sha256"),
                                                  ("metadata_retrieved_at", "retrieved_at")):
                if review.get(review_field) != snapshot.get(snapshot_field):
                    raise ValueError("Editorial review disagrees with bound metadata: " + review_field)
            if snapshot.get("metadata_source") not in (review.get("metadata_sources") or [review.get("metadata_source")]):
                raise ValueError("Editorial review does not cite the bound metadata source")
        row = reviewed_record(original, review)
        if metadata_snapshots is not None:
            verdict = metadata_check(row, snapshot)
            unresolved = [reason for reason in verdict["reasons"]
                          if verdict["status"] != "held_for_review" or reason not in allowed_reasons]
            if unresolved:
                raise ValueError("Reviewed metadata overrides fail bound verification: " + repr(unresolved))
            if primary_proof is not None:
                validate_author_only_result(original, row, review, snapshot, primary_proof)
            if metadata_proof is not None:
                validate_primary_metadata_result(original, row, review, snapshot, metadata_proof)
            if row.get("publication_type") and row["publication_type"] != snapshot["message"].get("type"):
                raise ValueError("Reviewed publication type disagrees with bound metadata")
        duplicates = duplicate_candidates(row, references["records"])
        if duplicates:
            decisions.append({"candidate_id": review["candidate_id"], "status": "held_identity_review", "matches": duplicates})
            continue
        doi = candidate_doi(row)
        identity = doi or json.dumps([normalize(row["title"]), normalize(row["author"]), row["year"], row["url"]], ensure_ascii=False)
        rid = ("REV-DOI-" if doi else "REV-META-") + hashlib.sha256(identity.encode()).hexdigest()[:16]
        if any(record["id"] == rid for record in references["records"]):
            raise ValueError("Generated reference ID collision")
        record = {**row, "id": rid, "source_type": review["source_type"], "domain": review["domain"],
                  "verification": "editor-reviewed-metadata", "scope": review["relevance_note"],
                  "review": {**copy.deepcopy(review), "source_artifact_sha256": digest,
                             "review_method": "AI-assisted metadata and thematic relevance review",
                             "locator": "Bibliographic metadata only; no page-level evidence",
                             "full_text_reviewed": False, "scientific_evidence_for_claim": False}}
        if metadata_proof is not None:
            record["review"]["primary_metadata_decision"] = canonical_primary_review(metadata_proof)
        references["records"].append(record)
        for concept_id in ids:
            concepts[concept_id]["bibliography"]["reference_ids"].append(rid)
        accepted.append(rid)
        decisions.append({"candidate_id": review["candidate_id"], "status": "accepted", "reference_id": rid})
    references["count"] = len(references["records"])
    summary = validate(catalog, references)
    return catalog, references, {"schema": "keum.bibliography.import.v2", "source_artifact_sha256": digest,
        "accepted": accepted, "accepted_count": len(accepted), "held_count": sum(d["status"] == "held_identity_review" for d in decisions),
        "decisions": decisions, "primary_author_evidence_verification": primary_verifications,
        "primary_metadata_review_verification": metadata_verifications,
        "full_text_reviews_added": 0, "scientific_claims_verified": 0, **summary}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--discovery", type=Path, required=True)
    parser.add_argument("--discovery-sha256", help="Optional additional digest; the manifest binding is always required")
    parser.add_argument("--reviews", type=Path, required=True)
    parser.add_argument("--metadata-snapshot", type=Path, help="Required when the review manifest binds a metadata snapshot")
    parser.add_argument("--primary-evidence", type=Path, nargs="*", default=[], help="Pinned metadata-only primary evidence JSON snapshots")
    parser.add_argument("--primary-source", type=Path, nargs="*", default=[], help="Actual HTML/PDF or typed NLM XML bytes required for new metadata exceptions")
    parser.add_argument("--primary-mode", choices=sorted(PRIMARY_MODES), default="raw_source",
                        help="Select pinned_metadata_extraction explicitly only to replay a previously approved extraction")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.resolve().is_relative_to((ROOT / "data").resolve()):
        parser.error("Staging output must not overwrite the canonical data directory")
    raw = args.discovery.read_bytes()
    if args.discovery.suffix == ".gz":
        raw = gzip.decompress(raw)
    if args.discovery_sha256:
        validate_snapshot(raw, args.discovery_sha256)
    def load(path):
        return json.loads(path.read_text(encoding="utf-8"))
    def byte_map(paths):
        values = [path.read_bytes() for path in paths]
        return {hashlib.sha256(value).hexdigest(): value for value in values}
    catalog, references, report = stage(load(ROOT / "data/catalog.json"), load(ROOT / "data/references.json"), raw, load(args.reviews),
        metadata_bytes=args.metadata_snapshot.read_bytes() if args.metadata_snapshot else None,
        primary_evidence_bytes=byte_map(args.primary_evidence), primary_source_bytes=byte_map(args.primary_source),
        primary_mode=args.primary_mode)
    args.output.mkdir(parents=True, exist_ok=False)
    for name, value in (("catalog.json", catalog), ("references.json", references), ("import-report.json", report)):
        (args.output / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
