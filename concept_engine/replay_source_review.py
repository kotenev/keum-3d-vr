"""Replay append-only source readings, one publication and a recorded DOI alias.

Each older bundle is checked against its own unchanged checkpoint. Source bytes
were read during the dated review; offline replay checks exact stored provenance,
not fresh HTTP responses, human certification, or scientific truth.
"""
from __future__ import annotations

import argparse
from collections import Counter
import copy
from datetime import datetime
import hashlib
import json
from pathlib import Path

from . import replay_deferred_followup as previous
from .metadata_conflicts import RESOLUTION_SCHEMA, verify_resolution
from .page_review import audit as page_audit, location_counts, validate_reviews
from .review_identity import normalize, normalize_doi
from .validate_bibliography import validate
from .verify_bibliography_batch import metadata_check

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BUNDLE = "data/source_review_2026-12-06/bundle.json"
SCHEMA = "keum.bibliography.source-review-followup.v1"
INPUTS = {"baseline", "reference_addition", "reference_snapshot", "reference_response", "passages",
          "page_source_check", "alias_evidence", "alias_initial_check", "alias_resolution", "metadata_before"}
REVIEW_FIELDS = {"reviewer", "reviewed_at", "concept_ids", "source_type", "domain", "relevance_note",
                "primary_source_url", "primary_source_sha256", "primary_source_scope", "human_approved",
                "full_text_reviewed", "scientific_evidence_for_claim", "independent_work_verified"}
canonical_bytes = previous.canonical_bytes
helpers = previous.previous.previous


def _require(condition, message):
    if not condition:
        raise ValueError("Source-review replay: " + message)


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def add_reference(catalog, references, addition, snapshot, response, snapshot_binding):
    """Derive literal bibliographic fields from one bound Crossref response."""
    _require(isinstance(addition, dict) and set(addition) == {"schema", "candidate", "review"} and
             addition["schema"] == "keum.bibliography.source-addition.v1", "reference addition fields mismatch")
    candidate, review = addition["candidate"], addition["review"]
    _require(isinstance(candidate, dict) and set(candidate) == {"doi", "title", "author", "year"},
             "candidate fields mismatch")
    _require(isinstance(review, dict) and set(review) == REVIEW_FIELDS, "review fields mismatch")
    previous.previous._no_promotions(addition)
    for key in REVIEW_FIELDS - {"concept_ids", "human_approved", "full_text_reviewed",
                               "scientific_evidence_for_claim", "independent_work_verified"}:
        _require(isinstance(review[key], str) and review[key].strip(), "review provenance missing: " + key)
    stamp = datetime.fromisoformat(review["reviewed_at"].replace("Z", "+00:00"))
    _require(stamp.tzinfo is not None, "review timestamp needs a timezone")
    _require(response.get("status") == "ok" and response.get("message-type") == "work" and
             response.get("message") == snapshot.get("message"), "Crossref response differs from snapshot")
    proof = metadata_check(candidate, snapshot)
    _require(proof["status"] == "metadata_verified", "reference metadata not verified: " + str(proof))
    identifier = normalize_doi(candidate["doi"])
    _require(identifier == candidate["doi"], "new DOI must be normalized")
    existing = references["records"]
    _require(identifier not in {normalize_doi(row.get("doi")) for row in existing} and
             normalize(candidate["title"]) not in {normalize(row["title"]) for row in existing},
             "existing DOI/title requires separate work-identity review")
    concepts = {row["id"]: row for row in catalog}
    ids = review["concept_ids"]
    _require(isinstance(ids, list) and ids and len(ids) == len(set(ids)) and
             all(type(cid) is int and cid in concepts for cid in ids), "explicit valid concept IDs required")
    message = snapshot["message"]
    _require(review["source_type"] == "scientific-article" and message["type"] == "journal-article",
             "this package imports journal-article metadata only")
    _require(review["primary_source_url"].startswith("https://") and
             len(review["primary_source_sha256"]) == 64, "bound primary source required")
    record = {"id": "REV-DOI-" + _sha(identifier.encode())[:16], "doi": identifier,
        "url": "https://doi.org/" + identifier, "title": " ".join(message["title"]),
        "author": "; ".join(" ".join(filter(None, (a.get("given"), a.get("family")))) or a.get("name", "")
                            for a in message["author"]),
        "year": str(candidate["year"]), "source_type": review["source_type"], "domain": review["domain"],
        "verification": "editor-reviewed-metadata", "scope": review["relevance_note"],
        "publication_type": message["type"], "publisher": message["publisher"],
        "container_title": "; ".join(message["container-title"]),
        "volume": message["volume"], "issue": message["issue"], "article_number": message["article-number"],
        "review": {**copy.deepcopy(review), "status": "approved", "review_method": "ai_assisted_source_review",
            "metadata_snapshot": copy.deepcopy(snapshot_binding), "metadata_source": snapshot["metadata_source"],
            "metadata_response_sha256": snapshot["response_sha256"],
            "metadata_message_sha256": snapshot["message_sha256"], "metadata_retrieved_at": snapshot["retrieved_at"]}}
    catalog, references = copy.deepcopy(catalog), copy.deepcopy(references)
    references["records"].append(record)
    references["count"] = len(references["records"])
    for concept in catalog:
        if concept["id"] in ids:
            concept["bibliography"]["reference_ids"].append(record["id"])
    return catalog, references, record, proof


def source_check(wrapper, additions):
    """Check historical mixed PDF/JATS results without claiming a fresh read."""
    _require(isinstance(wrapper, dict) and set(wrapper) == {"schema", "review_sha256", "source_check"} and
             wrapper["schema"] == "keum.page-attribution-initial-check.v1", "source check wrapper mismatch")
    expected = {row["id"]: _sha(canonical_bytes(row)) for row in additions}
    _require(wrapper["review_sha256"] == expected, "source check review bindings mismatch")
    check = wrapper["source_check"]
    count = len(additions)
    _require(check.get("schema") == "keum.page-source-checks.v1" and check.get("ledger_modified") is False,
             "historical source-check schema or scope mismatch")
    for key, value in (("checked_reviews", count), ("matched_count", count), ("blocked_count", 0),
                       ("failed_source_representations", 0), ("scientific_claims_approved", 0), ("new_passage_reviews", 0)):
        _require(type(check.get(key)) is int and check[key] == value, "source check count mismatch: " + key)
    statuses = {"pdf_page": "matched_page_excerpt", "jats_table": "matched_table_excerpt"}
    _require(check.get("status_counts") == dict(Counter(statuses[r["locator"]["kind"]] for r in additions)),
             "source check status counts mismatch")
    results = check.get("results")
    _require(isinstance(results, list) and len(results) == count and
             {r.get("review_id") for r in results} == set(expected), "source check identities mismatch")
    lookup = {row["review_id"]: row for row in results}
    for row in additions:
        result, locator = lookup[row["id"]], row["locator"]
        fields = {"status": statuses[locator["kind"]], "digest_match": True,
            "observed_sha256": row["source_sha256"], "reference_id": row["reference_id"],
            "concept_id": row["concept_id"], "source_url": row["source_url"], "locator_kind": locator["kind"],
            "source_version_pinned": True, "scientific_support_established": False,
            "whole_work_reviewed": False, "ledger_modified": False, "passage_anchor_representation": "exact_token_digest"}
        if locator["kind"] == "pdf_page":
            fields.update(pdf_page_index=locator["pdf_page_index"], actual_pdf_page_count=locator["pdf_page_count"],
                excerpt_match="exact_normalized_text_on_declared_page", printed_page_label_verified=False,
                section_locator_verified=False, paragraph_locator_verified=False)
        else:
            fields.update(article_doi=row["doi"], table_id=locator["table_id"], table_label=locator["table_label"],
                table_identity_verified=True, excerpt_match="exact_normalized_text_within_declared_table",
                numerical_claim_verified=False, page_location_claimed=False)
        _require(all(type(result.get(key)) is type(value) and result[key] == value for key, value in fields.items())
                 and not {"error", "http_status"} & set(result), "source check result mismatch: " + row["id"])
    _require(check.get("unique_source_representations") == len({(r["source_url"], r["locator"]["kind"]) for r in additions}),
             "source representation count mismatch")
    return {"status": "historical_initial_report_verified", "checked_reviews": count, "matched_count": count,
            "source_bytes_revalidated": False, "review_sha256": expected,
            "scope": "Exact earlier PDF/JATS result bindings only; source bytes and visual locators were not reread"}


def replay(root=ROOT, bundle=DEFAULT_BUNDLE, *, checkpoint_bytes=None):
    root = Path(root).resolve()
    if checkpoint_bytes is not None:
        _require(isinstance(checkpoint_bytes, dict) and set(checkpoint_bytes) == helpers.CHECKPOINT_NAMES and
                 all(isinstance(value, bytes) for value in checkpoint_bytes.values()), "invalid explicit checkpoint")
    bundle_path = helpers._path(root, str(bundle))
    bundle_raw = bundle_path.read_bytes()
    document = helpers._json(bundle_raw)
    _require(isinstance(document, dict) and set(document) == {"schema", "previous_bundle", "inputs", "expected"}
             and document["schema"] == SCHEMA, "bundle fields mismatch")
    prior, bindings = document["previous_bundle"], document["inputs"]
    _require(isinstance(prior, dict) and set(prior) == {"path", "sha256"}, "previous binding mismatch")
    prior_raw = previous.previous._binding(root, prior, "previous bundle")
    _require(isinstance(bindings, dict) and set(bindings) == INPUTS, "input set mismatch")
    raw = {name: previous.previous._binding(root, binding, name) for name, binding in bindings.items()}
    values = {name: helpers._json(value) for name, value in raw.items()}
    paths = [bundle_path, helpers._path(root, prior["path"])] + [helpers._path(root, b["path"]) for b in bindings.values()]
    protected = {helpers._path(root, "data/" + name + ".json") for name in helpers.CHECKPOINT_NAMES}
    _require(len(paths) == len(set(paths)) and not set(paths) & protected, "inputs alias each other or canonical files")
    baseline = values["baseline"]
    _require(isinstance(baseline, dict) and set(baseline) == helpers.CHECKPOINT_NAMES, "baseline fields mismatch")
    checkpoint = {name: canonical_bytes(value) for name, value in baseline.items()}
    _, _, _, prior_report = previous.replay(root=root, bundle=prior["path"], checkpoint_bytes=checkpoint)
    _require(prior_report["bundle_sha256"] == _sha(prior_raw) and prior_report["current_canonical_checked"] is False,
             "historical replay scope mismatch")
    _require(values["reference_snapshot"]["response_sha256"] == _sha(raw["reference_response"]),
             "raw Crossref response binding mismatch")
    catalog, references, record, metadata_proof = add_reference(baseline["catalog"], baseline["references"],
        values["reference_addition"], values["reference_snapshot"], values["reference_response"], bindings["reference_snapshot"])
    passage_doc = values["passages"]
    _require(isinstance(passage_doc, dict) and set(passage_doc) == {"schema", "reviews"} and
             passage_doc["schema"] == "keum.page-attribution-additions.v1", "passage additions schema mismatch")
    additions = passage_doc["reviews"]
    _require(isinstance(additions, list) and additions and all(isinstance(row, dict) and row.get("status") == "verified"
             and row.get("review_method") == "ai_assisted_source_review" and
             row.get("locator", {}).get("kind") in {"pdf_page", "jats_table"} for row in additions),
             "only explicit AI-assisted PDF/JATS readings may be added")
    previous.previous._no_promotions(additions)
    ledger = copy.deepcopy(baseline["page_attributions"])
    ledger["reviews"].extend(copy.deepcopy(additions))
    validate_reviews(ledger["reviews"], catalog, references)
    for row in additions:
        if row["reference_id"] == record["id"]:
            _require(row["source_sha256"] == record["review"]["primary_source_sha256"] and
                     row["source_url"] == record["review"]["primary_source_url"], "new reference primary source mismatch")
    page_proof = source_check(values["page_source_check"], additions)
    decisions = values["alias_resolution"]
    _require(set(decisions) == {"schema", "decisions"} and
             decisions["schema"] == RESOLUTION_SCHEMA and len(decisions["decisions"]) == 1,
             "only one explicit DOI alias decision is permitted")
    decision = decisions["decisions"][0]
    _require(decision["verification"] == {"type": "doi_resolver_alias", "evidence": bindings["alias_evidence"]["path"],
             "initial_check": bindings["alias_initial_check"]["path"]} and
             decision["required_bindings"] == [bindings["alias_evidence"], bindings["alias_initial_check"]],
             "alias decision is not bound to package inputs")
    matching = [f for f in values["metadata_before"]["findings"] if f["conflict_id"] == decision["conflict_id"]]
    _require(len(matching) == 1 and matching[0]["status"] == "unresolved", "original unresolved alias finding required")
    alias_proof = verify_resolution(decision, matching[0], root, "pinned_metadata_extraction")
    expected = document["expected"]
    fields = {name + "_sha256" for name in helpers.CHECKPOINT_NAMES} | {"added_reference_records", "added_thematic_links", "added_passage_count", "resolved_doi_alias_findings"}
    _require(isinstance(expected, dict) and set(expected) == fields, "expected fields mismatch")
    counts = {"added_reference_records": 1, "added_thematic_links": len(record["review"]["concept_ids"]),
              "added_passage_count": len(additions), "resolved_doi_alias_findings": 1}
    _require(all(type(expected[key]) is int and expected[key] == value for key, value in counts.items()), "expected count mismatch")
    hashes = {}
    for name, value in (("catalog", catalog), ("references", references), ("page_attributions", ledger)):
        digest = _sha(canonical_bytes(value))
        compared = (helpers._path(root, "data/" + name + ".json").read_bytes() if checkpoint_bytes is None else checkpoint_bytes[name])
        _require(expected[name + "_sha256"] == digest == _sha(compared), name + " differs from exact reviewed replay")
        hashes[name + "_sha256"] = digest
    return catalog, references, ledger, {"schema": "keum.bibliography.source-review-replay.v1",
        "status": "verified_exact_replay", "bundle_sha256": _sha(bundle_raw), "previous_replay": prior_report,
        "input_sha256": {name: _sha(content) for name, content in raw.items()}, **hashes, **validate(catalog, references), **counts,
        "added_concept_reference_pairs": len({(r["concept_id"], r["reference_id"]) for r in additions}),
        "added_source_locations": location_counts(additions), "historical_passage_rows_preserved": len(baseline["page_attributions"]["reviews"]),
        "page_attribution_audit": page_audit(catalog, references, ledger["reviews"]), "metadata_replay": metadata_proof,
        "doi_alias_replay": alias_proof, "historical_page_source_check": page_proof,
        "current_canonical_checked": checkpoint_bytes is None,
        "comparison_scope": "current_canonical" if checkpoint_bytes is None else "supplied_checkpoint",
        "source_bytes_revalidated": False, "canonical_files_written": 0, "human_passage_reviews_added": 0,
        "scientific_claims_verified": 0, "records_merged": 0,
        "scope": "Exact append-only historical replay and one recorded DOI alias; no source rereading, independent human approval or scientific certification"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", default=DEFAULT_BUNDLE)
    parser.add_argument("--checkpoint")
    args = parser.parse_args(argv)
    try:
        checkpoint = helpers.load_checkpoint(ROOT, args.checkpoint) if args.checkpoint else None
        _, _, _, report = replay(bundle=args.bundle, checkpoint_bytes=checkpoint)
    except (ValueError, KeyError, TypeError, OSError, EOFError) as error:
        print(json.dumps({"status": "replay_failed", "error": str(error), "canonical_files_written": 0}, ensure_ascii=False))
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
