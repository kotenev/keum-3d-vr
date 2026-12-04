"""Replay a bound primary-metadata import and append-only passage ledger.

The preceding package is verified against its historical checkpoint. This
package must then reconstruct all three current canonical files exactly. The
stored initial metadata/PDF checks are evidence of an earlier operation, never
a new source download, PDF reading, human review or scientific claim approval.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urldefrag
import zlib

if __package__:
    from . import replay_phyllotaxis_followup as previous
    from .import_reviewed_bibliography import stage
    from .page_review import audit as page_audit, location_counts, validate_reviews
    from .primary_author_evidence import canonical_digest
    from .primary_metadata_review import canonical_primary_review
    from .review_identity import candidate_doi, normalize_doi
    from .validate_bibliography import validate
else:
    import replay_phyllotaxis_followup as previous
    from import_reviewed_bibliography import stage
    from page_review import audit as page_audit, location_counts, validate_reviews
    from primary_author_evidence import canonical_digest
    from primary_metadata_review import canonical_primary_review
    from review_identity import candidate_doi, normalize_doi
    from validate_bibliography import validate


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BUNDLE = "data/bibliography_primary_review_2026-12-04/bundle.json"
SCHEMA = "keum.bibliography.primary-review-followup.v1"
INPUT_NAMES = frozenset({"baseline", "discovery", "metadata", "review_manifest",
                         "passages", "page_source_check", "initial_import_report"})
BUNDLE_FIELDS = frozenset({"schema", "previous_bundle", "inputs", "metadata_evidence", "expected"})
EXPECTED_FIELDS = frozenset({"catalog_sha256", "references_sha256", "page_attributions_sha256",
                            "accepted_count", "added_link_count", "added_passage_count"})
BINDING_FIELDS = frozenset({"path", "sha256", "compression", "stored_sha256"})
canonical_bytes = previous.canonical_bytes


def _require(condition, message):
    if not condition:
        raise ValueError("Primary review replay: " + message)


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _digest(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def _binding(root, binding, label):
    _require(isinstance(binding, dict) and {"path", "sha256"} <= set(binding) <= BINDING_FIELDS,
             label + " binding has missing or unknown fields")
    _require(_digest(binding["sha256"]), label + " SHA-256 required")
    if "stored_sha256" in binding:
        _require(_digest(binding["stored_sha256"]), label + " stored SHA-256 required")
    return previous._binding(root, binding, label)


def _no_promotions(value):
    previous._no_promotions(value)
    if isinstance(value, dict):
        for key, child in value.items():
            if key in {"human_approved", "human_reviewed", "person_identity_verified", "independent_work_verified"}:
                _require(child is False, "replay cannot promote " + key)
            _no_promotions(child)
    elif isinstance(value, list):
        for child in value:
            _no_promotions(child)


def _approved_manifest(manifest, inputs, evidence_bindings, discovery):
    _require(isinstance(manifest, dict) and
             {"schema", "snapshot", "metadata_snapshot", "reviews"} <= set(manifest) <=
             {"schema", "snapshot", "metadata_snapshot", "reviews", "excluded"},
             "review manifest has missing or unknown fields")
    _require(manifest.get("snapshot") == {
        "path": inputs["discovery"]["path"], "discovery_sha256": inputs["discovery"]["sha256"]},
        "review discovery path or digest mismatch")
    binding = manifest.get("metadata_snapshot")
    _require(isinstance(binding, dict) and {"path", "sha256"} <= set(binding) <= BINDING_FIELDS and
             all(binding.get(key) == inputs["metadata"].get(key) for key in set(binding) | {"path", "sha256"}),
             "review metadata binding mismatch")
    reviews = manifest.get("reviews")
    _require(isinstance(reviews, list) and reviews and
             all(isinstance(row, dict) and row.get("status") == "approved" for row in reviews),
             "executable manifest must contain approved decisions only")
    used = set()
    for row in reviews:
        _require(not ({"primary_author_evidence", "metadata_correction"} & set(row)),
                 "legacy proof bindings are not part of this package")
        proof = row.get("primary_metadata_review")
        if proof is not None:
            _require(isinstance(proof, dict) and {"snapshot_sha256", "reason"} <= set(proof) <=
                     {"snapshot_sha256", "reason", "snapshot_path"}, "unsupported metadata proof binding")
            digest = proof["snapshot_sha256"]
            _require(_digest(digest) and digest in evidence_bindings and digest not in used,
                     "missing, duplicate or unbound metadata proof")
            if "snapshot_path" in proof:
                _require(proof["snapshot_path"] == evidence_bindings[digest]["path"],
                         "metadata proof path mismatch")
            used.add(digest)
    _require(used == set(evidence_bindings), "unused metadata evidence binding")
    excluded = manifest.get("excluded", [])
    _require(isinstance(excluded, list), "excluded decisions must be a list")
    candidates = discovery.get("candidates") if isinstance(discovery, dict) else None
    _require(isinstance(candidates, list) and all(isinstance(row, dict) for row in candidates),
             "discovery candidates must be objects")
    candidates = {row.get("id"): row for row in candidates}
    excluded_ids = set()
    approved_ids = {row.get("candidate_id") for row in reviews}
    for row in excluded:
        _require(isinstance(row, dict) and set(row) == {"candidate_id", "expected_doi", "original_candidate_sha256",
                 "status", "reason", "unverified_name_variant", "original_identity_conflicts"},
                 "unsupported excluded-decision fields")
        cid = row["candidate_id"]
        _require(isinstance(cid, str) and cid in candidates and cid not in excluded_ids | approved_ids,
                 "excluded identity is missing, duplicate or also approved")
        original = candidates[cid]
        _require(row["status"] == "held_identity_review" and
                 isinstance(row["reason"], str) and bool(row["reason"].strip()),
                 "excluded decision cannot authorize an import")
        _require(row["original_candidate_sha256"] == canonical_digest(original) and
                 normalize_doi(row["expected_doi"]) == candidate_doi(original) and
                 row["original_identity_conflicts"] == original.get("identity_conflicts") and
                 bool(row["original_identity_conflicts"]), "excluded decision original snapshot binding mismatch")
        names = {name for conflict in original["identity_conflicts"] for name in conflict.get("values", [])}
        _require(isinstance(row["unverified_name_variant"], str) and row["unverified_name_variant"] in names,
                 "excluded name variant is absent from original conflicts")
        excluded_ids.add(cid)
    _no_promotions(reviews)
    return reviews


def _append_only(catalog, references, baseline, accepted):
    old_catalog, old_refs = baseline["catalog"], baseline["references"]
    _require(len(catalog) == len(old_catalog), "catalog row count changed")
    _require(references["records"][:len(old_refs["records"])] == old_refs["records"],
             "an existing reference was changed, removed or reordered")
    _require([r["id"] for r in references["records"][len(old_refs["records"]):]] == accepted,
             "reference additions differ from accepted decisions")
    _require({k: v for k, v in references.items() if k not in {"records", "count"}} ==
             {k: v for k, v in old_refs.items() if k not in {"records", "count"}},
             "reference registry metadata changed")
    for old, new in zip(old_catalog, catalog):
        before, after = old["bibliography"]["reference_ids"], new["bibliography"]["reference_ids"]
        _require(after[:len(before)] == before and set(after[len(before):]) <= set(accepted),
                 "existing thematic links changed or unapproved links were added")
        unchanged = copy.deepcopy(old)
        unchanged["bibliography"]["reference_ids"] = after
        _require(unchanged == new, "catalog content outside bibliography additions changed")


def _initial_import(initial, replayed):
    _require(isinstance(initial, dict) and initial.get("schema") == "keum.bibliography.import.v2",
             "initial import report schema mismatch")
    stable_initial, stable_replay = copy.deepcopy(initial), copy.deepcopy(replayed)
    for report, mode, raw_checked in ((stable_initial, "raw_source", True),
                                      (stable_replay, "pinned_metadata_extraction", False)):
        proofs = report.get("primary_metadata_review_verification")
        _require(isinstance(proofs, list), "initial import lacks primary metadata proof results")
        for proof in proofs:
            _require(isinstance(proof, dict) and proof.get("mode") == mode and
                     proof.get("raw_source_revalidated") is raw_checked,
                     "initial and replay metadata verification modes differ from their declared roles")
            sources = proof.get("source_validations")
            _require(isinstance(sources, list) and sources and all(isinstance(source, dict) and
                     source.get("mode") == mode and source.get("raw_source_revalidated") is raw_checked
                     for source in sources), "initial and replay raw-source results are not explicit")
            _require(all(source.get("source_representation") != "raw_pubmed_xml" or
                         source.get("publisher_source_revalidated") is False for source in sources),
                     "PubMed XML cannot imply publisher source revalidation")
        report["primary_metadata_review_verification"] = [canonical_primary_review(proof) for proof in proofs]
    _require(stable_initial == stable_replay,
             "initial import report differs from replay beyond raw-source verification runtime")


def _page_check(wrapper, additions):
    _require(isinstance(wrapper, dict) and set(wrapper) == {"schema", "review_sha256", "source_check"} and
             wrapper["schema"] == "keum.page-attribution-initial-check.v1",
             "initial page-check wrapper schema or fields mismatch")
    expected = {row["id"]: _sha(canonical_bytes(row)) for row in additions}
    _require(wrapper["review_sha256"] == expected, "initial page check is not bound to the exact added review rows")
    checked = wrapper["source_check"]
    _require(isinstance(checked, dict) and checked.get("schema") == "keum.page-source-checks.v1",
             "initial source-check report schema mismatch")
    count = len(additions)
    for key, value in (("checked_reviews", count), ("matched_count", count), ("blocked_count", 0),
                       ("failed_source_representations", 0), ("scientific_claims_approved", 0),
                       ("new_passage_reviews", 0)):
        _require(type(checked.get(key)) is int and checked[key] == value,
                 "initial page-check count mismatch: " + key)
    _require(checked.get("ledger_modified") is False and
             checked.get("status_counts") == ({"matched_page_excerpt": count} if count else {}),
             "initial source check contains blocked results or changed ledger")
    results = checked.get("results")
    _require(isinstance(results, list) and len(results) == count and
             all(isinstance(row, dict) for row in results), "initial page-check result count mismatch")
    ids = [row.get("review_id") for row in results]
    _require(all(isinstance(rid, str) for rid in ids) and len(set(ids)) == count and
             set(ids) == set(expected), "initial page-check result identities mismatch")
    lookup = {row["review_id"]: row for row in results}
    for row in additions:
        result, locator = lookup[row["id"]], row["locator"]
        fields = {"status": "matched_page_excerpt", "digest_match": True,
                  "observed_sha256": row["source_sha256"], "pdf_page_index": locator["pdf_page_index"],
                  "actual_pdf_page_count": locator["pdf_page_count"], "reference_id": row["reference_id"],
                  "concept_id": row["concept_id"], "source_url": row["source_url"], "locator_kind": "pdf_page",
                  "source_version_pinned": True, "scientific_support_established": False,
                  "whole_work_reviewed": False, "ledger_modified": False,
                  "excerpt_match": "exact_normalized_text_on_declared_page",
                  "printed_page_label_verified": False, "section_locator_verified": False,
                  "paragraph_locator_verified": False,
                  "passage_anchor_representation": "exact_token_digest" if "excerpt_digest" in row else "short_excerpt"}
        for key, value in fields.items():
            _require(type(result.get(key)) is type(value) and result[key] == value,
                     "initial page-check result mismatch for " + row["id"] + ": " + key)
        _require("error" not in result and "http_status" not in result,
                 "a matched page check cannot contain an error")
    representations = {(urldefrag(row["source_url"])[0], row["locator"]["kind"]) for row in additions}
    _require(type(checked.get("unique_source_representations")) is int and
             checked["unique_source_representations"] == len(representations),
             "initial source representation count mismatch")
    return {"status": "historical_initial_report_verified", "checked_reviews": count,
            "matched_count": count, "blocked_count": 0, "source_bytes_revalidated": False,
            "review_sha256": expected,
            "scope": "Exact earlier PDF-check results and review bindings; PDF bytes and visual locators were not re-read"}


def replay(root=ROOT, bundle=DEFAULT_BUNDLE, *, checkpoint_bytes=None):
    """Return three registries and an audit, checking current bytes by default.

    An explicit checkpoint preserves this package's exact historical result
    after later extensions; its bytes must match the same expected hashes.
    """
    root = Path(root).resolve()
    if checkpoint_bytes is not None:
        _require(isinstance(checkpoint_bytes, dict) and set(checkpoint_bytes) == previous.CHECKPOINT_NAMES and
                 all(isinstance(value, bytes) for value in checkpoint_bytes.values()),
                 "checkpoint must contain exactly catalog, references and page_attributions bytes")
    current_checked = checkpoint_bytes is None
    bundle_path = previous._path(root, str(bundle))
    bundle_raw = bundle_path.read_bytes()
    document = previous._json(bundle_raw)
    _require(isinstance(document, dict) and set(document) == BUNDLE_FIELDS and document.get("schema") == SCHEMA,
             "bundle schema or fields mismatch")
    prior = document["previous_bundle"]
    _require(isinstance(prior, dict) and set(prior) == {"path", "sha256"}, "previous bundle binding mismatch")
    prior_raw = _binding(root, prior, "previous bundle")
    inputs = document["inputs"]
    _require(isinstance(inputs, dict) and set(inputs) == INPUT_NAMES, "bundle input set mismatch")
    raw = {name: _binding(root, binding, name) for name, binding in inputs.items()}
    values = {name: previous._json(content) for name, content in raw.items()}
    baseline = values["baseline"]
    _require(isinstance(baseline, dict) and set(baseline) == previous.CHECKPOINT_NAMES,
             "baseline must contain exactly the historical catalog, references and page ledger")
    checkpoint = {name: canonical_bytes(value) for name, value in baseline.items()}
    _, _, prior_report = previous.replay(root=root, bundle=prior["path"], checkpoint_bytes=checkpoint)
    _require(prior_report["bundle_sha256"] == _sha(prior_raw) and
             prior_report["current_canonical_checked"] is False and
             prior_report["comparison_scope"] == "supplied_checkpoint", "previous replay scope mismatch")
    validate(baseline["catalog"], baseline["references"])
    ledger = baseline["page_attributions"]
    _require(isinstance(ledger, dict) and ledger.get("schema") == "keum.page-attributions.v1" and
             isinstance(ledger.get("reviews"), list), "historical passage ledger schema mismatch")
    validate_reviews(ledger["reviews"], baseline["catalog"], baseline["references"])
    evidence = document["metadata_evidence"]
    _require(isinstance(evidence, list), "metadata evidence must be a list of bindings")
    evidence_bytes, evidence_bindings = {}, {}
    paths = [bundle_path, previous._path(root, prior["path"])]
    paths.extend(previous._path(root, binding["path"]) for binding in inputs.values())
    for binding in evidence:
        content = _binding(root, binding, "metadata evidence")
        digest = _sha(content)
        _require(digest not in evidence_bytes, "duplicate metadata evidence digest")
        parsed = previous._json(content)
        _require(isinstance(parsed, dict) and parsed.get("schema") == "keum.bibliography.primary-metadata-review.v1",
                 "metadata evidence document schema mismatch")
        evidence_bytes[digest], evidence_bindings[digest] = content, binding
        paths.append(previous._path(root, binding["path"]))
    protected = {previous._path(root, "data/" + name + ".json") for name in previous.CHECKPOINT_NAMES}
    _require(len(paths) == len(set(paths)) and not (set(paths) & protected),
             "bundle, inputs and proof paths must be distinct from each other and current canonical files")
    reviews = _approved_manifest(values["review_manifest"], inputs, evidence_bindings, values["discovery"])
    catalog, references, import_report = stage(baseline["catalog"], baseline["references"], raw["discovery"],
        values["review_manifest"], metadata_bytes=raw["metadata"], primary_evidence_bytes=evidence_bytes,
        primary_mode="pinned_metadata_extraction")
    _require(import_report["held_count"] == 0 and import_report["accepted_count"] == len(reviews),
             "replay did not accept exactly the approved additions")
    _append_only(catalog, references, baseline, import_report["accepted"])
    _initial_import(values["initial_import_report"], import_report)
    passages = values["passages"]
    _require(isinstance(passages, dict) and set(passages) == {"schema", "reviews"} and
             passages["schema"] == "keum.page-attribution-additions.v1" and
             isinstance(passages["reviews"], list), "passage additions schema or fields mismatch")
    additions = passages["reviews"]
    _require(all(isinstance(row, dict) and row.get("status") == "verified" and
                 row.get("review_method") == "ai_assisted_source_review" and
                 isinstance(row.get("locator"), dict) and row["locator"].get("kind") == "pdf_page"
                 for row in additions), "added passages must be explicit AI-assisted PDF reviews")
    _no_promotions(additions)
    validate_reviews(additions, catalog, references)
    result_ledger = copy.deepcopy(ledger)
    result_ledger["reviews"].extend(copy.deepcopy(additions))
    validated_pages = page_audit(catalog, references, result_ledger["reviews"])
    checked_pages = _page_check(values["page_source_check"], additions)
    summary = validate(catalog, references)
    added_links = summary["thematic_links"] - sum(len(row["bibliography"]["reference_ids"]) for row in baseline["catalog"])
    expected = document["expected"]
    _require(isinstance(expected, dict) and set(expected) == EXPECTED_FIELDS, "expected result fields mismatch")
    for key, value in (("accepted_count", import_report["accepted_count"]),
                       ("added_link_count", added_links), ("added_passage_count", len(additions))):
        _require(type(expected[key]) is int and expected[key] == value, key + " differs from bundle")
    hashes = {}
    for name, value in (("catalog", catalog), ("references", references), ("page_attributions", result_ledger)):
        digest = _sha(canonical_bytes(value))
        _require(_digest(expected[name + "_sha256"]) and expected[name + "_sha256"] == digest,
                 name + " replay SHA-256 mismatch")
        compared = (previous._path(root, "data/" + name + ".json").read_bytes() if current_checked
                    else checkpoint_bytes[name])
        _require(_sha(compared) == digest, name + (" current canonical bytes differ from reviewed replay"
                 if current_checked else " supplied checkpoint bytes differ from reviewed replay"))
        hashes[name + "_sha256"] = digest
    return catalog, references, result_ledger, {
        "schema": "keum.bibliography.primary-review-replay.v1", "status": "verified_exact_replay",
        "bundle_sha256": _sha(bundle_raw), "previous_bundle_sha256": _sha(prior_raw), "previous_replay": prior_report,
        "input_sha256": {name: _sha(content) for name, content in raw.items()},
        "metadata_evidence_sha256": sorted(evidence_bytes), **hashes, **summary,
        "accepted_reference_ids": import_report["accepted"], "accepted_count": import_report["accepted_count"],
        "approved_import_held_count": import_report["held_count"],
        "excluded_count": len(values["review_manifest"].get("excluded", [])),
        "excluded_candidate_ids": [row["candidate_id"] for row in values["review_manifest"].get("excluded", [])],
        "added_link_count": added_links, "added_passage_count": len(additions),
        "historical_passage_rows_preserved": len(ledger["reviews"]),
        "added_passage_counting_unit": "attribution review rows, not distinct pages or independent works",
        "added_concept_reference_pairs": len({(row["concept_id"], row["reference_id"]) for row in additions}),
        "added_referenced_records": len({row["reference_id"] for row in additions}),
        "added_source_locations": location_counts(additions), "page_attribution_audit": validated_pages,
        "historical_page_source_check": checked_pages, "initial_import_report_verified": True,
        "metadata_replay_mode": "pinned_metadata_extraction", "current_canonical_checked": current_checked,
        "comparison_scope": "current_canonical" if current_checked else "supplied_checkpoint",
        "source_bytes_revalidated": False,
        "canonical_files_written": 0, "full_text_reviews_added": 0, "human_passage_reviews_added": 0,
        "scientific_claims_verified": 0,
        "scope": ("Exact chained metadata and passage-ledger replay against " +
                  ("current canonical files" if current_checked else
                   "a supplied historical checkpoint; current canonical files were not checked") +
                  "; historical source checks only, no new PDF/source reading, human approval or scientific claim appraisal"),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", default=DEFAULT_BUNDLE, help="Repository-relative bound review bundle")
    parser.add_argument("--checkpoint", help="Repository-relative JSON or JSON.gz with all three canonical values; the original bundle hashes still apply")
    args = parser.parse_args(argv)
    try:
        checkpoint = previous.load_checkpoint(ROOT, args.checkpoint) if args.checkpoint is not None else None
        _, _, _, report = replay(root=ROOT, bundle=args.bundle, checkpoint_bytes=checkpoint)
    except (ValueError, KeyError, TypeError, OSError, EOFError, StopIteration, zlib.error) as exc:
        print(json.dumps({"status": "replay_failed", "error": str(exc), "canonical_files_written": 0}, ensure_ascii=False))
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
