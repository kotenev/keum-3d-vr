"""Replay the reviewed phyllotaxis additions without writing canonical files.

Every input is byte-bound. Imported metadata is checked by the existing strict
importer; one existing book receives a separately recorded metadata correction
and one explicit thematic link. This is metadata replay, never source reading,
page attribution, independent work verification or scientific approval.
"""
from __future__ import annotations

import argparse
import copy
from datetime import date
import gzip
import hashlib
import json
from pathlib import Path
import re

if __package__:
    from .import_reviewed_bibliography import OVERRIDE_FIELDS, stage
    from .review_identity import candidate_doi, normalize, normalize_doi, require_https
    from .validate_bibliography import validate
    from .verify_bibliography_batch import metadata_check
else:
    from import_reviewed_bibliography import OVERRIDE_FIELDS, stage
    from review_identity import candidate_doi, normalize, normalize_doi, require_https
    from validate_bibliography import validate
    from verify_bibliography_batch import metadata_check


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BUNDLE = "data/bibliography_phyllotaxis_followup_2026-12-04/bundle.json"
SCHEMA = "keum.bibliography.phyllotaxis-followup.v1"
INPUT_NAMES = frozenset({"baseline", "discovery_ci", "discovery_targeted", "metadata",
                         "review_ci", "review_targeted", "existing_record_update"})
CHECKPOINT_NAMES = frozenset({"catalog", "references", "page_attributions"})
FORBIDDEN_PROMOTIONS = frozenset({
    "scientific_evidence_for_claim", "primary_source_verified", "full_text_reviewed",
    "page_claim_supported", "whole_work_reviewed", "whole_work_read", "body_text_read",
    "scientific_verified", "primary_verified", "semantic_proof_verified",
})
EXISTING_ID = "BIO-PRUSINKIEWICZ"
EXISTING_DOI = "10.1007/978-1-4613-8476-2"
EXISTING_CONCEPT = 577


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical_bytes(value):
    """Use exactly the canonical registry serialization, including final LF."""
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def _json(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            _require(key not in result, "duplicate JSON key: " + key)
            result[key] = value
        return result

    def invalid(value):
        raise ValueError("nonfinite JSON value: " + value)

    return json.loads(raw, object_pairs_hook=unique, parse_constant=invalid)


def _path(root, name):
    _require(isinstance(name, str) and bool(name.strip()), "input path required")
    path = Path(name)
    _require(not path.is_absolute() and ".." not in path.parts and "\\" not in name,
             "input path must be repository-relative without traversal")
    result = (root / path).resolve()
    _require(result.is_relative_to(root), "input path escapes repository")
    return result


def _binding(root, binding, label):
    _require(isinstance(binding, dict), label + " binding required")
    expected = binding.get("sha256")
    _require(isinstance(expected, str) and re.fullmatch(r"[a-f0-9]{64}", expected),
             label + " needs a SHA-256 digest")
    stored = _path(root, binding.get("path")).read_bytes()
    if "stored_sha256" in binding:
        _require(_sha(stored) == binding["stored_sha256"], label + " stored SHA-256 mismatch")
    compression = binding.get("compression")
    _require(compression in (None, "gzip"), label + " unsupported compression")
    raw = gzip.decompress(stored) if compression == "gzip" else stored
    _require(_sha(raw) == expected, label + " SHA-256 mismatch")
    return raw


def _no_promotions(value):
    if isinstance(value, dict):
        for name, child in value.items():
            if name in FORBIDDEN_PROMOTIONS:
                _require(child is False, "metadata replay cannot promote " + name)
            _no_promotions(child)
    elif isinstance(value, list):
        for child in value:
            _no_promotions(child)


def _existing_update(catalog, references, update, snapshots, metadata_binding):
    _require(isinstance(update, dict) and update.get("schema") == "keum.metadata-correction.v1",
             "unsupported existing-record update schema")
    _require(update.get("independent_new_work") is False,
             "existing book update cannot count as an independent new work")
    for field in ("reviewer", "reviewed_at", "reason"):
        _require(isinstance(update.get(field), str) and bool(update[field].strip()),
                 "existing update lacks " + field)
    try:
        date.fromisoformat(update["reviewed_at"])
    except ValueError as exc:
        raise ValueError("existing update requires ISO review date") from exc
    source_binding = update.get("metadata_snapshot")
    _require(isinstance(source_binding, dict) and
             source_binding.get("path") == metadata_binding.get("path") and
             source_binding.get("sha256") == metadata_binding.get("sha256"),
             "existing update disagrees with bound metadata snapshot")
    _no_promotions(update)
    original, corrected = update.get("original"), update.get("corrected")
    _require(isinstance(original, dict) and isinstance(corrected, dict) and
             original.get("id") == EXISTING_ID and corrected.get("id") == EXISTING_ID,
             "existing update must preserve the reviewed book ID")
    records = {row["id"]: row for row in references["records"]}
    _require(records.get(EXISTING_ID) == original, "existing original record differs from staged registry")
    allowed = OVERRIDE_FIELDS | {"verification", "review", "metadata_review"}
    changed = {key for key in set(original) | set(corrected)
               if original.get(key) != corrected.get(key) or (key in original) != (key in corrected)}
    _require(changed <= allowed, "existing update changes non-bibliographic fields")
    _require(set(original) <= set(corrected), "existing update deletes recorded fields")
    _require(corrected.get("verification") in {original.get("verification"), "editor-reviewed-metadata"},
             "existing update may approve only metadata verification")
    _require(normalize(corrected.get("title")) == normalize(original.get("title")) and
             str(corrected.get("year")) == str(original.get("year")) and
             corrected.get("url") == original.get("url"),
             "existing update must preserve the book title, original year and author-hosted URL")
    doi = normalize_doi(update.get("doi"))
    _require(doi == EXISTING_DOI and candidate_doi(corrected) == doi and
             candidate_doi(original) in (None, doi), "existing DOI identity mismatch")
    require_https(corrected.get("url"))
    snapshot = snapshots.get(doi, {})
    verdict = metadata_check(corrected, snapshot)
    _require(verdict["status"] == "metadata_verified",
             "existing metadata verification failed: " + repr(verdict["reasons"]))
    _require(corrected.get("publication_type") == snapshot["message"].get("type"),
             "existing publication type disagrees with bound metadata")
    review = corrected.get("metadata_review", corrected.get("review"))
    _require(isinstance(review, dict), "existing update lacks metadata review")
    _require(review.get("reviewer") == update["reviewer"] and
             review.get("reviewed_at") == update["reviewed_at"],
             "existing metadata review provenance mismatch")
    for review_field, snapshot_field in (("metadata_response_sha256", "response_sha256"),
                                          ("metadata_message_sha256", "message_sha256"),
                                          ("metadata_retrieved_at", "retrieved_at")):
        _require(review.get(review_field) == snapshot.get(snapshot_field),
                 "existing metadata review binding mismatch: " + review_field)
    sources = review.get("metadata_sources") or [review.get("metadata_source")]
    _require(isinstance(sources, list) and snapshot["metadata_source"] in sources,
             "existing metadata review must cite bound Crossref source")
    for source in sources:
        require_https(source)
    _require(review.get("full_text_reviewed") is False and
             review.get("scientific_evidence_for_claim") is False,
             "existing metadata review must keep explicit evidence limitations")
    link = update.get("concept_link")
    _require(isinstance(link, dict) and type(link.get("concept_id")) is int and
             link["concept_id"] == EXISTING_CONCEPT and link.get("reference_id") == EXISTING_ID,
             "existing link must identify the reviewed book and concept 577")
    concept = next(row for row in catalog if row["id"] == EXISTING_CONCEPT)
    before = concept["bibliography"]["reference_ids"]
    _require(link.get("before") == before, "existing link baseline differs from staged registry")
    _require(EXISTING_ID not in before and link.get("after") == before + [EXISTING_ID],
             "existing link update must append exactly one new thematic link")
    result_catalog, result_references = copy.deepcopy(catalog), copy.deepcopy(references)
    next(row for row in result_references["records"] if row["id"] == EXISTING_ID).update(corrected)
    next(row for row in result_catalog if row["id"] == EXISTING_CONCEPT)["bibliography"]["reference_ids"] = list(link["after"])
    return result_catalog, result_references


def load_checkpoint(root, name):
    """Decode an explicit repository checkpoint; replay still checks old hashes.

    JSON formatting and gzip packaging are not the checkpoint identity. Each of
    its three parsed values is serialized with the canonical registry format.
    """
    root = Path(root).resolve()
    path = _path(root, name)
    stored = path.read_bytes()
    raw = gzip.decompress(stored) if path.suffix == ".gz" else stored
    values = _json(raw)
    _require(isinstance(values, dict) and set(values) == CHECKPOINT_NAMES,
             "checkpoint must contain exactly catalog, references and page_attributions")
    _require(isinstance(values["catalog"], list) and
             isinstance(values["references"], dict) and
             isinstance(values["page_attributions"], dict),
             "checkpoint values must be a catalog list and reference/page-ledger objects")
    return {name: canonical_bytes(value) for name, value in values.items()}


def replay(root=ROOT, bundle=DEFAULT_BUNDLE, *, checkpoint_bytes=None):
    """Return exact reconstructed catalog, references and a read-only audit.

    For gzip bindings, sha256 identifies decompressed bytes; stored_sha256 may
    additionally bind the archive. Existing link.before is the state *after*
    both sequential imports. By default the current canonical files must match
    the replay. An explicit checkpoint containing three byte strings checks that
    historical state against the same expected hashes; it does not inspect current files.
    """
    root = Path(root).resolve()
    if checkpoint_bytes is not None:
        _require(isinstance(checkpoint_bytes, dict) and set(checkpoint_bytes) == CHECKPOINT_NAMES,
                 "checkpoint must contain exactly catalog, references and page_attributions")
        _require(all(isinstance(value, bytes) for value in checkpoint_bytes.values()),
                 "checkpoint values must be bytes")
    current_checked = checkpoint_bytes is None
    comparison_scope = "current_canonical" if current_checked else "supplied_checkpoint"
    bundle_raw = _path(root, str(bundle)).read_bytes()
    document = _json(bundle_raw)
    _require(isinstance(document, dict) and document.get("schema") == SCHEMA, "unsupported followup bundle schema")
    inputs = document.get("inputs")
    _require(isinstance(inputs, dict) and set(inputs) == INPUT_NAMES, "followup bundle input set mismatch")
    raw = {name: _binding(root, binding, name) for name, binding in inputs.items()}
    values = {name: _json(content) for name, content in raw.items()}
    baseline = values["baseline"]
    _require(isinstance(baseline, dict) and set(baseline) == {"catalog", "references"}, "invalid replay baseline")
    validate(baseline["catalog"], baseline["references"])
    metadata = values["metadata"]
    _require(isinstance(metadata, dict), "metadata must be a DOI mapping")
    catalog, references = baseline["catalog"], baseline["references"]
    reports = []
    for name in ("ci", "targeted"):
        manifest = values["review_" + name]
        binding = manifest.get("metadata_snapshot", {})
        _require(binding.get("sha256") == inputs["metadata"]["sha256"] and
                 binding.get("path") == inputs["metadata"]["path"],
                 name + " review must bind the bundle metadata")
        _require(manifest.get("snapshot", {}).get("path") == inputs["discovery_" + name]["path"],
                 name + " review discovery path mismatch")
        _require(manifest.get("reviews") and all(r.get("status") == "approved" for r in manifest["reviews"]),
                 name + " executable review must contain approved decisions only")
        _no_promotions(manifest["reviews"])
        catalog, references, report = stage(catalog, references, raw["discovery_" + name], manifest,
                                            metadata_bytes=raw["metadata"])
        _require(report["held_count"] == 0 and report["accepted_count"] == len(manifest["reviews"]),
                 name + " replay did not accept exactly the reviewed additions")
        reports.append(report)
    catalog, references = _existing_update(catalog, references, values["existing_record_update"],
                                             metadata, inputs["metadata"])
    summary = validate(catalog, references)
    # Inspect the complete final catalogue scope, rather than only changed rows.
    for old, new in zip(baseline["catalog"], catalog):
        expected = copy.deepcopy(old)
        expected["bibliography"]["reference_ids"] = new["bibliography"]["reference_ids"]
        _require(expected == new, "replay changes catalog content outside bibliography links")
    expected = document.get("expected")
    _require(isinstance(expected, dict), "followup expected result required")
    accepted = sum(report["accepted_count"] for report in reports)
    added_links = summary["thematic_links"] - sum(len(c["bibliography"]["reference_ids"]) for c in baseline["catalog"])
    _require(type(expected.get("accepted_count")) is int and expected["accepted_count"] == accepted,
             "accepted count differs from bundle")
    _require(type(expected.get("added_link_count")) is int and expected["added_link_count"] == added_links,
             "added link count differs from bundle")
    result_hashes = {}
    for name, value in (("catalog", catalog), ("references", references)):
        digest = _sha(canonical_bytes(value))
        _require(digest == expected.get("canonical_" + name + "_sha256"), name + " replay SHA-256 mismatch")
        compared = (_path(root, "data/" + name + ".json").read_bytes() if current_checked
                    else checkpoint_bytes[name])
        _require(_sha(compared) == digest,
                 name + (" canonical bytes differ from reviewed replay" if current_checked
                         else " supplied checkpoint bytes differ from reviewed replay"))
        result_hashes[name + "_sha256"] = digest
    compared_pages = (_path(root, "data/page_attributions.json").read_bytes() if current_checked
                      else checkpoint_bytes["page_attributions"])
    _require(_sha(compared_pages) == expected.get("page_attributions_sha256"),
             "page-attribution ledger differs from bundle" if current_checked
             else "page-attribution supplied checkpoint differs from bundle")
    return catalog, references, {
        "schema": "keum.bibliography.phyllotaxis-replay.v1", "status": "verified_exact_replay",
        "bundle_sha256": _sha(bundle_raw), "input_sha256": {name: _sha(content) for name, content in raw.items()},
        **result_hashes, **summary, "accepted_count": accepted,
        "accepted_reference_ids": [rid for report in reports for rid in report["accepted"]],
        "added_link_count": added_links, "existing_record_updated": EXISTING_ID,
        "existing_record_new_work_count": 0, "full_text_reviews_added": 0,
        "scientific_claims_verified": 0, "page_attributions_unchanged": True,
        "canonical_files_written": 0, "source_bytes_revalidated": False,
        "current_canonical_checked": current_checked, "comparison_scope": comparison_scope,
        "scope": ("Exact metadata and thematic-link replay against " +
                  ("current canonical files" if current_checked else
                   "a supplied historical checkpoint; current canonical files were not checked") +
                  "; no new source reading, page attribution or independent work count"),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", default=DEFAULT_BUNDLE, help="Repository-relative bound review bundle")
    parser.add_argument("--checkpoint", help="Repository-relative JSON or JSON.gz with catalog, references and page_attributions; all three canonical values must match the original bundle hashes")
    args = parser.parse_args(argv)
    try:
        checkpoint = load_checkpoint(ROOT, args.checkpoint) if args.checkpoint is not None else None
        _, _, report = replay(root=ROOT, bundle=args.bundle, checkpoint_bytes=checkpoint)
    except (ValueError, KeyError, TypeError, OSError, EOFError, StopIteration) as exc:
        print(json.dumps({"status": "replay_failed", "error": str(exc), "canonical_files_written": 0}, ensure_ascii=False))
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
