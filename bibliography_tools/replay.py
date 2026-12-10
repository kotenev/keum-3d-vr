"""Replay the new located readings while preserving the complete old checkpoint."""
from __future__ import annotations

import argparse
import copy
from collections import Counter
import hashlib
import json
from pathlib import Path

from concept_engine import replay_source_review as historical
from concept_engine.page_review import audit, validate_reviews, location_counts

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = Path("data/bibliography_remediation_2026-12-10")
BASE_PAGES = DIRECTORY / "baseline/predecessor/data/page_attributions.json"
ADDITIONS = DIRECTORY / "passages/additions.json"
INITIAL_CHECK = DIRECTORY / "passages/initial-check.json"
BASE_SHA = "421cdc4f081ab7e3c1bb0d5e13a8c6c9065e1c789528c01032a0c0ea68f3ca1b"
canonical_bytes = historical.canonical_bytes


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError("Bibliography passage replay: " + message)


def require_fields(result, expected, message):
    """JSON booleans must never stand in for page indices or counted results."""
    require(all(key in result and type(result[key]) is type(value) and result[key] == value
                for key, value in expected.items()), message)


def verify_source_proof(wrapper, reviews):
    require(isinstance(wrapper, dict) and set(wrapper) == {"schema", "review_sha256", "source_check"} and
            wrapper["schema"] == "keum.page-attribution-initial-check.v1", "initial source check wrapper differs")
    expected = {row["id"]: sha(canonical_bytes(row)) for row in reviews}
    require(len(expected) == len(reviews) and wrapper["review_sha256"] == expected,
            "initial source check is not bound to every exact new review")
    check = wrapper["source_check"]
    require(isinstance(check, dict) and check.get("schema") == "keum.page-source-checks.v1" and
            check.get("ledger_modified") is False,
            "source checker schema or ledger scope differs")
    count = len(reviews)
    for key, value in (("checked_reviews", count), ("matched_count", count), ("blocked_count", 0),
                       ("failed_source_representations", 0), ("scientific_claims_approved", 0),
                       ("new_passage_reviews", 0)):
        require(type(check.get(key)) is int and check[key] == value, "initial check count differs: " + key)
    rows = check.get("results")
    require(isinstance(rows, list) and all(isinstance(r, dict) for r in rows) and len(rows) == count and
            len({r.get("review_id") for r in rows}) == count and
            {r.get("review_id") for r in rows} == set(expected), "missing or duplicate source check result")
    index = {r["review_id"]: r for r in rows}
    statuses = {"pdf_page": "matched_page_excerpt", "html_section": "matched_section_excerpt",
                "jats_table": "matched_table_excerpt"}
    for review in reviews:
        result = index[review["id"]]
        kind = review["locator"]["kind"]
        require(kind in statuses, "unsupported source locator")
        require_fields(result, {"status": statuses[kind], "reference_id": review["reference_id"],
                "concept_id": review["concept_id"], "source_url": review["source_url"], "locator_kind": kind},
                "source check result identity differs")
        require_fields(result, {"scientific_support_established": False, "whole_work_reviewed": False,
                "ledger_modified": False}, "source check falsely promotes scientific or whole-work status")
        require(isinstance(review.get("source_sha256"), str) and len(review["source_sha256"]) == 64,
                "new source bytes must be explicitly pinned")
        require_fields(result, {"observed_sha256": review["source_sha256"], "source_version_pinned": True,
                "digest_match": True}, "new source bytes must be explicitly pinned")
        require("error" not in result and "http_status" not in result,
                "successful source check contains a failure")
        require_fields(result, {"passage_anchor_representation":
                "exact_token_digest" if review.get("excerpt_digest") else "short_excerpt"},
                "source anchor representation differs")
        if kind == "pdf_page":
            require_fields(result, {"pdf_page_index": review["locator"]["pdf_page_index"],
                "actual_pdf_page_count": review["locator"]["pdf_page_count"]}, "PDF location differs")
            require_fields(result, {"excerpt_match": "exact_normalized_text_on_declared_page",
                "printed_page_label_verified": False, "section_locator_verified": False,
                "paragraph_locator_verified": False}, "PDF excerpt or locator certification differs")
        elif kind == "html_section":
            require_fields(result, {"heading_match": "exact_normalized_heading",
                "excerpt_match": "exact_normalized_text_within_heading_scope",
                "paragraph_locator_verified": False, "page_location_claimed": False},
                "HTML excerpt or locator certification differs")
        elif kind == "jats_table":
            require_fields(result, {"article_doi": review["doi"], "table_id": review["locator"]["table_id"],
                "table_label": review["locator"]["table_label"], "table_identity_verified": True,
                "excerpt_match": "exact_normalized_text_within_declared_table",
                "numerical_claim_verified": False, "page_location_claimed": False},
                "JATS table identity, excerpt or certification differs")
    statuses_expected = dict(Counter(statuses[r["locator"]["kind"]] for r in reviews))
    require(isinstance(check.get("status_counts"), dict) and set(check["status_counts"]) == set(statuses_expected),
            "source status summary differs from complete rows")
    require_fields(check["status_counts"], statuses_expected,
            "source status summary differs from complete rows")
    require_fields(check, {"unique_source_representations":
            len({(r["source_url"].split("#", 1)[0], r["locator"]["kind"]) for r in reviews})},
            "source representation count differs")
    return {"status": "verified_historical_acquisition", "checked_reviews": count,
            "matched_count": count, "source_bytes_revalidated_in_this_replay": False,
            "source_check_sha256": sha(canonical_bytes(check)),
            "scientific_claims_approved": 0, "independent_human_reviews_added": 0}


def extend(base, additions, catalog, references):
    require(isinstance(additions, dict) and set(additions) == {"schema", "reviews"} and
            additions["schema"] == "keum.page-attribution-additions.v1", "addition schema differs")
    rows = additions["reviews"]
    require(isinstance(rows, list) and rows, "no new source readings")
    old = {row["id"] for row in base["reviews"]}
    require(not old.intersection(row.get("id") for row in rows), "new review reuses a historical identity")
    for row in rows:
        require(row.get("status") == "verified" and row.get("review_method") == "ai_assisted_source_review" and
                row.get("scientific_support_for_concept") is False and row.get("whole_work_reviewed") is False,
                "new reading cannot imply human, whole-work or scientific approval")
    historical.previous.previous._no_promotions(additions)
    merged = copy.deepcopy(base)
    merged["reviews"].extend(copy.deepcopy(rows))
    validate_reviews(merged["reviews"], catalog, references)
    return merged


def replay(root=ROOT, check_current=True):
    root = Path(root).resolve()
    base_raw = (root / BASE_PAGES).read_bytes()
    require(sha(base_raw) == BASE_SHA, "published 93-row checkpoint changed")
    checkpoint = {"catalog": (root / "data/catalog.json").read_bytes(),
                  "references": (root / "data/references.json").read_bytes(), "page_attributions": base_raw}
    catalog, references, base, old = historical.replay(root=root, checkpoint_bytes=checkpoint)
    require(old["current_canonical_checked"] is False and old["comparison_scope"] == "supplied_checkpoint",
            "historical replay scope was relabelled")
    additions_raw = (root / ADDITIONS).read_bytes()
    additions = json.loads(additions_raw)
    merged = extend(base, additions, catalog, references)
    proof_raw = (root / INITIAL_CHECK).read_bytes()
    proof = verify_source_proof(json.loads(proof_raw), additions["reviews"])
    if check_current:
        require((root / "data/page_attributions.json").read_bytes() == canonical_bytes(merged),
                "current attribution ledger differs from exact append-only replay")
    old_pairs = {(r["concept_id"], r["reference_id"]) for r in base["reviews"]}
    new_pairs = {(r["concept_id"], r["reference_id"]) for r in additions["reviews"]}
    old_sources = {r["reference_id"] for r in base["reviews"]}
    new_sources = {r["reference_id"] for r in additions["reviews"]}
    report = {"schema": "keum.bibliography-remediation-source-replay.v1", "status": "verified_exact_replay",
              "historical_source_review": old, "historical_passages_preserved": len(base["reviews"]),
              "added_passage_count": len(additions["reviews"]), "newly_covered_pairs": len(new_pairs - old_pairs),
              "newly_covered_sources": len(new_sources - old_sources),
              "added_source_locations": location_counts(additions["reviews"]),
              "page_attribution_audit": audit(catalog, references, merged["reviews"]),
              "initial_source_check": proof, "input_sha256": {str(BASE_PAGES): sha(base_raw),
                  str(ADDITIONS): sha(additions_raw), str(INITIAL_CHECK): sha(proof_raw)},
              "result_sha256": sha(canonical_bytes(merged)), "current_canonical_checked": check_current,
              "source_bytes_revalidated": False, "canonical_files_written": 0,
              "human_passage_reviews_added": 0, "scientific_claims_verified": 0, "records_merged": 0}
    return merged, report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    _, report = replay()
    if args.output:
        output = args.output.resolve()
        require(output.is_relative_to(ROOT / "build"), "replay output must be under build/")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(canonical_bytes(report))
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
