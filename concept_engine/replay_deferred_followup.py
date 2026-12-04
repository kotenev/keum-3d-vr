"""Replay a narrow publisher-year amendment and additional located passages.

Every preceding package is checked against its unchanged historical checkpoint.
Only one explicit year choice and append-only metadata provenance are permitted;
the contrary deposit, original review and all scientific flags are preserved.
Stored checks describe earlier source reading. Offline replay never rereads it.
"""
from __future__ import annotations

import argparse
import copy
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re

from . import replay_primary_review as previous
from .metadata_conflicts import normalize, verify_review_evidence
from .page_review import audit as page_audit, location_counts, validate_reviews
from .primary_author_evidence import canonical_digest
from .review_identity import normalize_doi
from .validate_bibliography import validate


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BUNDLE = "data/deferred_followup_2026-12-04/bundle.json"
SCHEMA = "keum.bibliography.deferred-followup.v1"
INPUTS = frozenset({"baseline", "amendment", "evidence", "registry", "initial_metadata_check",
                    "passages", "page_source_check"})
AMENDMENT_FIELDS = frozenset({"schema", "id", "reference_id", "doi", "before_record_sha256", "selected_year",
    "selected_role", "reason", "reviewer", "reviewed_at", "evidence_sha256", "registry_sha256"})
canonical_bytes = previous.canonical_bytes


def _require(condition, message):
    if not condition:
        raise ValueError("Deferred follow-up replay: " + message)


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def amend_year(references, amendment, evidence, registry, bindings, initial):
    """Construct only a reviewed year choice, retaining both provider assertions."""
    _require(isinstance(amendment, dict) and set(amendment) == AMENDMENT_FIELDS and
             amendment["schema"] == "keum.bibliography.publisher-year-amendment.v1",
             "unsupported amendment fields or schema")
    previous._no_promotions(amendment)
    for field in ("id", "reference_id", "reason", "reviewer", "reviewed_at"):
        _require(isinstance(amendment[field], str) and amendment[field].strip(), field + " is required")
    stamp = datetime.fromisoformat(amendment["reviewed_at"].replace("Z", "+00:00"))
    _require(stamp.tzinfo is not None, "review timestamp needs a timezone")
    records = [row for row in references["records"] if row["id"] == amendment["reference_id"]]
    _require(len(records) == 1, "amendment must select exactly one existing record")
    before = records[0]
    _require(canonical_digest(before) == amendment["before_record_sha256"], "original record binding mismatch")
    doi = normalize_doi(before.get("doi"))
    _require(doi is not None and doi == normalize_doi(amendment["doi"]) == normalize_doi(evidence.get("doi")),
             "amendment or source DOI mismatch")
    _require(normalize(before["title"]) == normalize(evidence.get("title")), "source title mismatch")
    _require(amendment["evidence_sha256"] == bindings["evidence"]["sha256"] and
             amendment["registry_sha256"] == bindings["registry"]["sha256"], "source snapshot binding mismatch")
    _require(evidence.get("source_authority") == "publisher" and
             evidence.get("source_representation") in {"raw_html", "raw_pdf"},
             "year amendment needs a raw publisher extraction")
    checked = verify_review_evidence(evidence, mode="pinned_metadata_extraction")
    _require(isinstance(initial, dict) and set(initial) == {"schema", "evidence_sha256", "verification"} and
             initial["schema"] == "keum.metadata-initial-check.v1" and
             initial["evidence_sha256"] == bindings["evidence"]["sha256"], "initial metadata check binding mismatch")
    raw_check = copy.deepcopy(initial["verification"])
    _require(isinstance(raw_check, dict) and raw_check.get("mode") == "raw_source" and
             raw_check.get("raw_source_revalidated") is True, "initial check must have read actual source bytes")
    if evidence["source_representation"] == "raw_pdf":
        pages = sorted({locator["page"] for locator in [*evidence["identity_locators"],
                         *(claim["locator"] for claim in evidence["assertions"])]})
        _require(raw_check.pop("pdf_pages_checked", None) == pages and raw_check.get("scope") ==
                 "Exact bibliographic metadata text locators only; no scientific passage approval or visual content review",
                 "initial PDF metadata pages or scope mismatch")
        # A pinned extraction does not execute Poppler or claim to reread pages.
        raw_check["scope"] = checked["scope"]
    raw_check.update(mode="pinned_metadata_extraction", raw_source_revalidated=False)
    _require(raw_check == checked, "initial metadata check differs from reproducible extraction")
    selected, role = amendment["selected_year"], amendment["selected_role"]
    _require(isinstance(selected, str) and re.fullmatch(r"\d{4}", selected) and selected != str(before["year"]),
             "selected year must be an explicit changed four-digit year")
    _require(role in {"published-print", "published-online"} and any(
        claim["field"] == "year" and str(claim["value"]) == selected and claim["qualifier"] == role
        for claim in evidence["assertions"]), "selected year lacks a matching typed publisher assertion")
    _require(isinstance(registry, dict) and registry.get("status") == "ok" and isinstance(registry.get("message"), dict),
             "complete successful registry response required")
    message = registry["message"]
    _require(normalize_doi(message.get("DOI")) == doi and
             any(normalize(title) == normalize(before["title"]) for title in message.get("title", [])) and
             message.get("type") == before.get("publication_type"), "contrary registry publication identity mismatch")
    deposit = message.get(role, {}).get("date-parts")
    _require(isinstance(deposit, list) and deposit and isinstance(deposit[0], list) and deposit[0] and
             type(deposit[0][0]) is int and str(deposit[0][0]) == str(before["year"]),
             "original year must be the same-role contrary registry observation")
    history = before.get("metadata_amendments", [])
    _require(isinstance(history, list) and all(isinstance(item, dict) for item in history) and
             amendment["id"] not in {item.get("id") for item in history}, "duplicate or malformed amendment history")
    note = {"id": amendment["id"], "kind": "reviewed_publisher_year_choice",
        "before_record_sha256": amendment["before_record_sha256"], "original_year": str(before["year"]),
        "selected_year": selected, "selected_role": role, "reviewer": amendment["reviewer"],
        "reviewed_at": amendment["reviewed_at"], "reason": amendment["reason"],
        "publisher_evidence": copy.deepcopy(bindings["evidence"]),
        "publisher_source_url": evidence["source_url"], "publisher_raw_source_sha256": evidence["raw_source_sha256"],
        "publisher_extraction_sha256": evidence["extraction_sha256"],
        "contrary_registry": {"snapshot": copy.deepcopy(bindings["registry"]),
            "source_url": "https://api.crossref.org/works/" + doi, "role": role,
            "year": str(deposit[0][0]), "status": "provider_disagreement_retained"},
        "full_text_reviewed": False, "scientific_evidence_for_claim": False,
        "human_approved": False, "independent_work_verified": False}
    result = copy.deepcopy(references)
    after = next(row for row in result["records"] if row["id"] == before["id"])
    after["year"] = selected
    after["metadata_amendments"] = copy.deepcopy(history) + [note]
    return result, checked


def replay(root=ROOT, bundle=DEFAULT_BUNDLE, *, checkpoint_bytes=None):
    root = Path(root).resolve()
    helpers = previous.previous
    current_checked = checkpoint_bytes is None
    if not current_checked:
        _require(isinstance(checkpoint_bytes, dict) and set(checkpoint_bytes) == helpers.CHECKPOINT_NAMES and
                 all(isinstance(value, bytes) for value in checkpoint_bytes.values()), "invalid explicit checkpoint")
    bundle_path = helpers._path(root, str(bundle))
    raw_bundle = bundle_path.read_bytes()
    document = helpers._json(raw_bundle)
    _require(isinstance(document, dict) and set(document) == {"schema", "previous_bundle", "inputs", "expected"} and
             document["schema"] == SCHEMA, "bundle fields or schema mismatch")
    prior = document["previous_bundle"]
    _require(isinstance(prior, dict) and set(prior) == {"path", "sha256"}, "invalid previous bundle binding")
    prior_raw = previous._binding(root, prior, "previous bundle")
    bindings = document["inputs"]
    _require(isinstance(bindings, dict) and set(bindings) == INPUTS, "input set mismatch")
    raw = {key: previous._binding(root, binding, key) for key, binding in bindings.items()}
    values = {key: helpers._json(value) for key, value in raw.items()}
    paths = [bundle_path, helpers._path(root, prior["path"])]
    paths += [helpers._path(root, binding["path"]) for binding in bindings.values()]
    protected = {helpers._path(root, "data/" + name + ".json") for name in helpers.CHECKPOINT_NAMES}
    _require(len(paths) == len(set(paths)) and not (set(paths) & protected), "inputs must be distinct from canonical paths")
    baseline = values["baseline"]
    _require(isinstance(baseline, dict) and set(baseline) == helpers.CHECKPOINT_NAMES, "baseline checkpoint fields mismatch")
    checkpoint = {name: canonical_bytes(value) for name, value in baseline.items()}
    _, _, _, prior_report = previous.replay(root=root, bundle=prior["path"], checkpoint_bytes=checkpoint)
    _require(prior_report["bundle_sha256"] == _sha(prior_raw) and prior_report["current_canonical_checked"] is False,
             "historical replay scope mismatch")
    references, metadata_proof = amend_year(baseline["references"], values["amendment"], values["evidence"],
                                          values["registry"], bindings, values["initial_metadata_check"])
    catalog, ledger = copy.deepcopy(baseline["catalog"]), copy.deepcopy(baseline["page_attributions"])
    passages = values["passages"]
    _require(isinstance(passages, dict) and set(passages) == {"schema", "reviews"} and
             passages["schema"] == "keum.page-attribution-additions.v1" and isinstance(passages["reviews"], list),
             "passage additions schema mismatch")
    additions = passages["reviews"]
    _require(additions and all(isinstance(row, dict) and row.get("status") == "verified" and
             row.get("review_method") == "ai_assisted_source_review" and
             isinstance(row.get("locator"), dict) and row["locator"].get("kind") == "pdf_page" for row in additions),
             "added passages must be explicit AI-assisted PDF reviews")
    previous._no_promotions(additions)
    validate_reviews(additions, catalog, references)
    ledger["reviews"].extend(copy.deepcopy(additions))
    pages = page_audit(catalog, references, ledger["reviews"])
    page_proof = previous._page_check(values["page_source_check"], additions)
    summary = validate(catalog, references)
    expected = document["expected"]
    fields = {name + "_sha256" for name in helpers.CHECKPOINT_NAMES} | {"amended_records", "added_passage_count"}
    _require(isinstance(expected, dict) and set(expected) == fields and
             type(expected["amended_records"]) is int and expected["amended_records"] == 1 and
             type(expected["added_passage_count"]) is int and expected["added_passage_count"] == len(additions),
             "expected fields or counts mismatch")
    hashes = {}
    for name, value in (("catalog", catalog), ("references", references), ("page_attributions", ledger)):
        digest = _sha(canonical_bytes(value))
        _require(expected[name + "_sha256"] == digest, name + " replay SHA-256 mismatch")
        compared = (helpers._path(root, "data/" + name + ".json").read_bytes() if current_checked else checkpoint_bytes[name])
        _require(_sha(compared) == digest, name + " canonical/checkpoint bytes differ from reviewed replay")
        hashes[name + "_sha256"] = digest
    return catalog, references, ledger, {"schema": "keum.bibliography.deferred-replay.v1",
        "status": "verified_exact_replay", "bundle_sha256": _sha(raw_bundle), "previous_replay": prior_report,
        "input_sha256": {name: _sha(content) for name, content in raw.items()}, **hashes, **summary,
        "amended_records": 1, "added_reference_records": 0, "added_thematic_links": 0,
        "added_passage_count": len(additions), "added_concept_reference_pairs": len({(r["concept_id"], r["reference_id"]) for r in additions}),
        "added_source_locations": location_counts(additions), "historical_passage_rows_preserved": len(baseline["page_attributions"]["reviews"]),
        "page_attribution_audit": pages, "metadata_replay": metadata_proof, "historical_page_source_check": page_proof,
        "current_canonical_checked": current_checked,
        "comparison_scope": "current_canonical" if current_checked else "supplied_checkpoint",
        "source_bytes_revalidated": False, "canonical_files_written": 0,
        "human_passage_reviews_added": 0, "scientific_claims_verified": 0,
        "scope": "Exact historical amendment and passage replay; no new raw-source reading, human review or scientific approval"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", default=DEFAULT_BUNDLE)
    parser.add_argument("--checkpoint")
    args = parser.parse_args(argv)
    try:
        checkpoint = previous.previous.load_checkpoint(ROOT, args.checkpoint) if args.checkpoint else None
        _, _, _, report = replay(bundle=args.bundle, checkpoint_bytes=checkpoint)
    except (ValueError, KeyError, TypeError, OSError, EOFError) as error:
        print(json.dumps({"status": "replay_failed", "error": str(error), "canonical_files_written": 0}, ensure_ascii=False))
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
