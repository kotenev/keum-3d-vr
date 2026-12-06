"""Validate located passages and generate review tasks without promoting claims.

``verified`` means a reviewer located a passage in the specified source/version.
It does not mean the scientific or esoteric proposition has been established.
Metadata, OCR matching, passage review and claim approval are separate stages.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import unicodedata
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
GENERATOR = "keum.page_review.v2"
RELATIONS = {"documents_author_claim", "scientific_comparison", "supports_claim",
             "contradicts_claim", "historical_context", "mathematical_definition"}
REVIEW_METHODS = {"human_source_review", "ai_assisted_source_review"}
STATUSES = {"verified", "pending_full_text_review", "rejected"}


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _timestamp(value):
    if not _text(value):
        raise ValueError("reviewed_at must be an ISO timestamp with timezone")
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("Invalid review timestamp") from exc
    if stamp.tzinfo is None:
        raise ValueError("Review timestamp lacks timezone")


def _https(value):
    if not _text(value):
        raise ValueError("Source URL is missing")
    parsed = urlparse(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Source URL must be an HTTPS URL without credentials")


def _records(refs):
    return refs["records"] if isinstance(refs, dict) else refs


def validate_review(row, catalog=None, refs=None):
    """Check structure/provenance; source text still needs an actual review.

    Unknown identities and unlinked pairs are rejected when registries are supplied.
    A nonempty string such as ``page='unknown'`` is no longer a valid locator.
    """
    if not isinstance(row, dict) or row.get("status") not in STATUSES:
        raise ValueError("Unknown passage review status")
    if row["status"] != "verified":
        return False
    required = ("id", "reference_id", "edition", "statement", "reviewer",
                "scope_note", "source_identity_note")
    if not all(_text(row.get(k)) for k in required):
        raise ValueError("Verified review lacks evidence/provenance")
    # A short exact token-window digest can locate a reviewed passage without
    # republishing its wording. It is not a semantic or fuzzy-text match.
    if "excerpt_digest" in row:
        anchor = row["excerpt_digest"]
        if "excerpt" in row or not isinstance(anchor, dict) or set(anchor) != {"method", "sha256", "word_count"}:
            raise ValueError("Use exactly one excerpt representation")
        if anchor["method"] != "sha256_nfkc_whitespace_dehyphenated_tokens_v1" or \
                not isinstance(anchor["sha256"],str) or not re.fullmatch(r"[0-9a-f]{64}",anchor["sha256"]) or \
                type(anchor["word_count"]) is not int or not 1 <= anchor["word_count"] <= 40:
            raise ValueError("Invalid exact excerpt digest")
    elif not _text(row.get("excerpt")):
        raise ValueError("Verified review requires a short excerpt or exact excerpt digest")
    if type(row.get("concept_id")) is not int or row["concept_id"] <= 0:
        raise ValueError("Invalid concept ID")
    if row.get("relation") not in RELATIONS:
        raise ValueError("Unknown evidence relation")
    if row.get("review_method") not in REVIEW_METHODS:
        raise ValueError("OCR or metadata matching is not a source review")
    if row.get("evidence_scope") != "located_passage_only":
        raise ValueError("A passage cannot validate a whole work or theory")
    if row.get("scientific_support_for_concept") is not False:
        raise ValueError("Scientific support needs a separate claim appraisal")
    if row.get("whole_work_reviewed") is not False:
        raise ValueError("This schema records passages, not whole-work review")
    _timestamp(row.get("reviewed_at"))
    _https(row.get("source_url"))
    locator = row.get("locator")
    if not isinstance(locator, dict):
        raise ValueError("Missing structured locator")
    if locator.get("kind") == "pdf_page":
        index, total = locator.get("pdf_page_index"), locator.get("pdf_page_count")
        if type(index) is not int or type(total) is not int or not 0 <= index < total:
            raise ValueError("PDF locator must use a valid zero-based page index")
        if not _text(locator.get("printed_page")):
            raise ValueError("PDF locator lacks the observed printed page label")
        if not _text(locator.get("section")):
            raise ValueError("PDF locator lacks a section or passage description")
        if not isinstance(row.get("source_sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", row["source_sha256"]):
            raise ValueError("PDF source lacks a SHA-256 fingerprint")
        if row.get("visual_locator_checked") is not True:
            raise ValueError("PDF page label must be visually checked")
    elif locator.get("kind") == "html_section":
        if not _text(locator.get("section")):
            raise ValueError("HTML locator lacks a section heading")
        if locator.get("pdf_page_index") is not None or locator.get("printed_page") is not None:
            raise ValueError("HTML source must not invent page numbers")
        if not _text(locator.get("paragraph_hint")):
            raise ValueError("HTML locator lacks a paragraph locator")
    elif locator.get("kind") == "jats_table":
        if set(locator) != {"kind", "section", "table_id", "table_label"} or not all(
                _text(locator.get(key)) for key in ("section", "table_id", "table_label")):
            raise ValueError("JATS table requires an exact table ID and observed label")
        if locator["section"] != locator["table_label"] or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]*", locator["table_id"]):
            raise ValueError("Invalid JATS table locator")
        if not isinstance(row.get("source_sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", row["source_sha256"]):
            raise ValueError("JATS source lacks a SHA-256 fingerprint")
        if not _text(row.get("doi")):
            raise ValueError("JATS article DOI is required")
    else:
        raise ValueError("Unknown locator kind")
    if refs is not None:
        lookup = {r["id"]: r for r in _records(refs)}
        if row["reference_id"] not in lookup:
            raise ValueError("Unknown reference ID")
        registered_doi = lookup[row["reference_id"]].get("doi")
        if registered_doi and (not isinstance(row.get("doi"), str) or row["doi"].casefold() != registered_doi.casefold()):
            raise ValueError("Source DOI differs from registered work")
    if catalog is not None:
        concepts = {c["id"]: c for c in catalog}
        concept = concepts.get(row["concept_id"])
        if not concept or row["reference_id"] not in concept["bibliography"]["reference_ids"]:
            raise ValueError("Passage references an unknown or unlinked concept/source pair")
    return True


def validate_reviews(rows, catalog=None, refs=None):
    ids = set()
    verified = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Passage review must be an object")
        rid = row.get("id")
        if not _text(rid) or rid in ids:
            raise ValueError("Missing or duplicate passage ID")
        ids.add(rid)
        if validate_review(row, catalog, refs):
            verified.append(row)
    return verified


def queue(catalog, refs, reviews=()):
    lookup = {r["id"]: r for r in _records(refs)}
    passages = defaultdict(list)
    for row in validate_reviews(reviews, catalog, refs):
        passages[(row["concept_id"], row["reference_id"])].append(row["id"])
    tasks = []
    for concept in catalog:
        for rid in concept["bibliography"]["reference_ids"]:
            if rid not in lookup:
                raise ValueError(f"Unknown reference {rid}")
            evidence_ids = sorted(passages[(concept["id"], rid)])
            tasks.append({"generated_by": GENERATOR, "task_id": f"page:{concept['id']}:{rid}",
                          "concept_id": concept["id"], "concept": concept["name"],
                          "reference_id": rid, "title": lookup[rid]["title"],
                          "url": lookup[rid]["url"], "metadata_status": lookup[rid].get("verification"),
                          "evidence_ids": evidence_ids, "claim_approval": "not_implied",
                          "status": "passage_located" if evidence_ids else "pending_full_text_review"})
    return tasks


def location_counts(verified):
    # Several concept attributions can refer to one page of one source. Keep
    # these denominators separate instead of inflating the amount read.
    locations = {(("sha256", r["source_sha256"]) if r.get("source_sha256")
                  else ("url", r["source_url"].split("#", 1)[0]),
                  r["locator"]["kind"], r["locator"].get("pdf_page_index")
                  if r["locator"]["kind"] == "pdf_page" else r["locator"]["section"])
                 for r in verified}
    result = {"unique_source_locations": len(locations),
            "unique_pdf_pages": sum(location[1] == "pdf_page" for location in locations),
            "unique_html_sections": sum(location[1] == "html_section" for location in locations)}
    if any(location[1] == "jats_table" for location in locations):
        result["unique_jats_tables"] = sum(location[1] == "jats_table" for location in locations)
    return result


def audit(catalog, refs, reviews):
    verified = validate_reviews(reviews, catalog, refs)
    tasks = queue(catalog, refs, reviews)
    located = sum(bool(t["evidence_ids"]) for t in tasks)
    return {"schema": "keum.page-review-audit.v1", "generated_by": GENERATOR, "thematic_links": len(tasks),
            "located_passages": len(verified), "links_with_passages": located,
            "located_passages_counting_unit": "attribution review rows, not distinct pages or works",
            **location_counts(verified),
            "pending_links": len(tasks) - located,
            "references_with_passages": len({r["reference_id"] for r in verified}),
            "concepts_with_passages": len({r["concept_id"] for r in verified}),
            "locator_types": dict(sorted(Counter(r["locator"]["kind"] for r in verified).items())),
            "review_methods": dict(sorted(Counter(r["review_method"] for r in verified).items())),
            "scientific_claims_approved_by_this_audit": 0,
            "policy": "Located passages are not whole-work reviews, independent replications, or proof of KEUM claims."}


def normalized_passage_text(value):
    value = unicodedata.normalize("NFKC", value).replace("\u00ad", "")
    value = re.sub(r"(?<=\w)[-‐]\s*\n\s*(?=\w)", "", value)
    return " ".join(value.split())


def make_excerpt_digest(text):
    """Fingerprint a short, actually reviewed anchor; does not approve a row."""
    normalized = normalized_passage_text(text)
    count = len(normalized.split())
    if not 1 <= count <= 40:
        raise ValueError("An exact excerpt anchor must contain 1 to 40 words")
    return {"method":"sha256_nfkc_whitespace_dehyphenated_tokens_v1",
            "sha256":hashlib.sha256(normalized.encode()).hexdigest(),"word_count":count}


def passage_text_matches(row, text):
    """Check a quote against supplied page/section text; never changes review status.

    This tolerates layout whitespace and line-end hyphenation, not fuzzy semantics.
    The caller must supply text from the claimed locator, not arbitrary full text.
    """
    normalized = normalized_passage_text(text)
    if "excerpt_digest" in row:
        anchor = row["excerpt_digest"]
        count = anchor.get("word_count") if isinstance(anchor,dict) else None
        if type(count) is not int or not 1 <= count <= 40 or \
                anchor.get("method") != "sha256_nfkc_whitespace_dehyphenated_tokens_v1":
            return False
        words = normalized.split()
        return any(hashlib.sha256(" ".join(words[start:start+count]).encode()).hexdigest() == anchor.get("sha256")
                   for start in range(len(words)-count+1))
    return bool(row.get("excerpt")) and normalized_passage_text(row["excerpt"]) in normalized


def write_generated(outputs, protected_paths=(), refresh=False):
    """Idempotent generation; refreshing explicitly replaces only recognized outputs.

    An unchanged output is left byte-for-byte intact. Reviewed ledgers, unknown
    files, aliases of inputs and outputs, and queues with editorial fields are
    never overwritten, including with refresh=True.
    """
    protected = {Path(p).resolve() for p in protected_paths}
    destinations = [Path(p).resolve() for p, _ in outputs]
    if len(set(destinations)) != len(destinations) or set(destinations) & protected:
        raise ValueError("Output paths must differ from each other and protected input ledgers")
    planned = []
    queue_keys = {"generated_by", "task_id", "concept_id", "concept", "reference_id", "title",
                  "url", "metadata_status", "evidence_ids", "claim_approval", "status"}
    for path, data in outputs:
        path = Path(path)
        if path.exists():
            try:
                previous = json.loads(path.read_text(encoding="utf-8"))
            except (ValueError, UnicodeError) as exc:
                raise ValueError(f"Refusing to overwrite an unrecognized file: {path}") from exc
            if previous == data:
                continue
            recognized = (
                isinstance(previous, dict) and previous.get("schema") == "keum.page-review-audit.v1"
                and previous.get("generated_by") == GENERATOR
            ) or (
                isinstance(previous, list) and bool(previous)
                and all(isinstance(row, dict) and set(row) == queue_keys
                        and row.get("generated_by") == GENERATOR
                        and row.get("status") in ("pending_full_text_review", "passage_located")
                        and row.get("claim_approval") == "not_implied" for row in previous)
            )
            if not refresh or not recognized:
                raise ValueError(f"Existing output differs; use a new path or --refresh-generated for recognized generated files: {path}")
        planned.append((path, json.dumps(data, ensure_ascii=False, indent=2) + "\n"))
    # Validate all destinations before replacing any file.
    for path, text in planned:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--reviews", type=Path, default=ROOT / "data/page_attributions.json")
    p.add_argument("--output", type=Path, default=ROOT / "build/bibliography/page-review.json")
    p.add_argument("--audit-output", type=Path, default=ROOT / "build/bibliography/page-review-audit.json")
    p.add_argument("--validate-only", action="store_true")
    p.add_argument("--refresh-generated", action="store_true", help="Refresh recognized generated queue/audit outputs after inputs change")
    args = p.parse_args()
    catalog = json.loads((ROOT / "data/catalog.json").read_text(encoding="utf-8"))
    refs = json.loads((ROOT / "data/references.json").read_text(encoding="utf-8"))
    document = json.loads(args.reviews.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or document.get("schema") != "keum.page-attributions.v1" or not isinstance(document.get("reviews"), list):
        raise SystemExit("Unknown passage ledger schema")
    reviews = document["reviews"]
    report = audit(catalog, refs, reviews)
    if not args.validate_only:
        protected = [args.reviews, ROOT / "data/catalog.json", ROOT / "data/references.json", ROOT / "data/knowledge_claims.json"]
        try:
            write_generated([(args.output, queue(catalog, refs, reviews)), (args.audit_output, report)], protected, args.refresh_generated)
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
