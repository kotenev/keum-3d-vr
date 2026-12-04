"""Verify narrowly typed primary-metadata exceptions against exact source bytes.

This supplements missing deposited authors, distinguishes explicit publication
date roles, or selects a publication's literal byline while keeping a provider's
expanded name unverified. It never certifies person identity, changes a DOI or
title, deletes discovery conflicts, or promotes passage/scientific evidence.
"""
from __future__ import annotations

import copy
from datetime import date, datetime
import hashlib
import json
from pathlib import Path
import re
import tempfile

if __package__:
    from .bibliography_dedup import isbn13
    from .metadata_conflicts import verify_review_evidence
    from .primary_author_evidence import canonical_digest
    from .review_identity import candidate_doi, normalize, normalize_doi, require_https
    from .verify_bibliography_batch import metadata_check
else:
    from bibliography_dedup import isbn13
    from metadata_conflicts import verify_review_evidence
    from primary_author_evidence import canonical_digest
    from review_identity import candidate_doi, normalize, normalize_doi, require_https
    from verify_bibliography_batch import metadata_check


SCHEMA = "keum.bibliography.primary-metadata-review.v1"
MODES = frozenset({"raw_source", "pinned_metadata_extraction"})
DATE_ROLES = frozenset({"published-online", "published-print"})
EVIDENCE_FLAGS = ("full_text_reviewed", "scientific_evidence_for_claim", "independent_work_verified")


def _require(condition, message):
    if not condition:
        raise ValueError("Primary metadata review: " + message)


def _sha(value):
    return hashlib.sha256(value).hexdigest()


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _json(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            _require(key not in result, "duplicate JSON key")
            result[key] = value
        return result

    def nonfinite(value):
        raise ValueError("Primary metadata review: nonfinite JSON value")

    return json.loads(raw, object_pairs_hook=unique, parse_constant=nonfinite)


def _names(value):
    _require(isinstance(value, list) and value and all(_text(name) and normalize(name) for name in value),
             "explicit nonempty author list required")
    _require(len(set(normalize(name) for name in value)) == len(value), "duplicate author names")
    return [normalize(name) for name in value]


def _source_claims(decision, sources, field, role, value):
    ids = decision.get("evidence_ids")
    _require(isinstance(ids, list) and ids and len(ids) == len(set(ids)) and
             all(isinstance(sid, str) and sid in sources for sid in ids), "unknown or duplicate evidence IDs")
    for sid in ids:
        claims = [claim for claim in sources[sid]["assertions"]
                  if claim["field"] == field and claim["qualifier"] == role]
        if field == "author":
            matches = [claim for claim in claims if _names(claim["value"]) == _names(value)]
        else:
            matches = [claim for claim in claims if str(claim["value"]) == str(value)]
        _require(bool(matches), "selected " + field + " is not supported by every cited typed source")


def _crossref_authors(snapshot):
    return [" ".join(filter(None, (p.get("given"), p.get("family")))) or p.get("name", "")
            for p in snapshot["message"].get("author", [])]


def _year(value):
    _require(type(value) in (str, int) and re.fullmatch(r"\d{4}", str(value)), "invalid publication year")
    return str(value)


def _verify_sources(document, source_bytes, mode, identifier, title):
    entries = document.get("sources")
    _require(isinstance(entries, list) and entries, "reviewed primary sources required")
    sources, validations = {}, []
    _require(mode != "pinned_metadata_extraction" or not source_bytes,
             "pinned replay cannot imply a new raw-source verification")
    with tempfile.TemporaryDirectory(prefix="keum-primary-metadata-") as temporary:
        root = Path(temporary)
        for entry in entries:
            _require(isinstance(entry, dict) and _text(entry.get("evidence_id")) and
                     entry["evidence_id"] not in sources, "missing or duplicate primary source ID")
            _require(normalize_doi(entry.get("doi")) == identifier and
                     normalize(entry.get("title")) == normalize(title), "primary source DOI/title mismatch")
            _require(entry.get("source_representation") in {"raw_html", "raw_pdf", "raw_pubmed_xml"},
                     "new metadata exceptions require a preserved raw-source extraction")
            require_https(entry.get("source_url"))
            stamp = datetime.fromisoformat(entry.get("reviewed_at", "").replace("Z", "+00:00"))
            _require(stamp.tzinfo is not None, "source review timestamp requires timezone")
            checked = copy.deepcopy(entry)
            raw_hash = entry.get("raw_source_sha256")
            _require(isinstance(raw_hash, str) and re.fullmatch(r"[0-9a-f]{64}", raw_hash),
                     "source SHA-256 required")
            if mode == "raw_source":
                raw = (source_bytes or {}).get(raw_hash)
                _require(isinstance(raw, bytes) and _sha(raw) == raw_hash,
                         "initial approval requires actual matching raw source bytes")
                # The path is operational; the existing extraction digest binds
                # source bytes, DOI, title and literal locators independently.
                checked["raw_source_path"] = raw_hash + ".source"
                (root / checked["raw_source_path"]).write_bytes(raw)
            result = verify_review_evidence(checked, root=root, mode=mode)
            sources[entry["evidence_id"]] = entry
            validations.append({"evidence_id": entry["evidence_id"], "raw_source_sha256": raw_hash, **result})
    return sources, validations


def verify_primary_metadata(original, review, snapshot, evidence_bytes, source_bytes,
                            mode, discovery_sha256):
    """Verify one bound editorial decision without altering the discovery row."""
    _require(mode in MODES, "unsupported verification mode")
    binding = review.get("primary_metadata_review")
    _require(isinstance(binding, dict) and _text(binding.get("reason")), "explicit exception binding and reason required")
    evidence_sha = binding.get("snapshot_sha256")
    _require(isinstance(evidence_sha, str) and re.fullmatch(r"[0-9a-f]{64}", evidence_sha),
             "evidence snapshot SHA-256 required")
    raw = (evidence_bytes or {}).get(evidence_sha)
    _require(isinstance(raw, bytes) and _sha(raw) == evidence_sha, "evidence snapshot missing or changed")
    document = _json(raw)
    _require(isinstance(document, dict) and document.get("schema") == SCHEMA, "unsupported evidence schema")
    _require(document.get("candidate_id") == original.get("id") == review.get("candidate_id") and
             document.get("candidate_sha256") == canonical_digest(original), "complete original candidate binding mismatch")
    _require(isinstance(discovery_sha256, str) and re.fullmatch(r"[0-9a-f]{64}", discovery_sha256) and
             document.get("discovery_sha256") == discovery_sha256, "discovery snapshot binding mismatch")
    _require(_text(document.get("reason")) and _text(document.get("reviewer")) and
             document.get("reviewer") == review.get("reviewer") and
             document.get("reviewed_at") == review.get("reviewed_at"), "editorial provenance mismatch")
    date.fromisoformat(document.get("reviewed_at", ""))
    _require(document.get("concept_ids") == review.get("concept_ids") and bool(document.get("concept_ids")),
             "source review does not approve these thematic links")
    _require(all(document.get(flag) is False for flag in EVIDENCE_FLAGS), "metadata exception cannot promote evidence")
    _require("metadata_correction" not in review and "primary_author_evidence" not in review,
             "new exceptions cannot combine with legacy correction paths")
    _require(all(review.get(flag) is not True for flag in (*EVIDENCE_FLAGS, "person_identity_verified")),
             "review cannot promote person, work, full-text or scientific evidence")
    identifier = candidate_doi(original)
    _require(identifier is not None, "DOI-bound publication required")
    expected_crossref = {key: snapshot.get(key) for key in (
        "doi", "metadata_source", "response_sha256", "message_sha256", "retrieved_at")}
    _require(document.get("crossref") == expected_crossref, "exact Crossref snapshot binding mismatch")
    decisions = document.get("decisions")
    _require(isinstance(decisions, dict) and decisions and
             set(decisions) <= {"author", "publication_dates", "identity"} and
             all(isinstance(value, dict) for value in decisions.values()), "unsupported decision fields")
    _require(not ("author" in decisions and "identity" in decisions), "author replacement and identity preference cannot combine")
    # Even a valid primary extraction cannot suppress invalid DOI/title/type,
    # broken source provenance, a provider error, or an update/retraction cue.
    verdict = metadata_check(original, snapshot)
    allowed = set()
    if "author" in decisions:
        allowed.add("author_or_contributor_mismatch")
    if "publication_dates" in decisions:
        allowed.add("publication_year_mismatch")
    _require(verdict["status"] in {"metadata_verified", "held_for_review"} and
             set(verdict["reasons"]) <= allowed, "uncovered metadata failures: " + repr(verdict["reasons"]))
    deposited_type = snapshot["message"].get("type")
    compatible_types = {deposited_type}
    if deposited_type == "journal-article":
        compatible_types.add("article")
    _require(all(original.get(field) is None or original[field] in compatible_types
                 for field in ("type", "publication_type")),
             "metadata exception cannot resolve a discovery publication-type disagreement")
    sources, validations = _verify_sources(document, source_bytes, mode, identifier, original["title"])
    cited = review.get("metadata_sources") or [review.get("metadata_source")]
    _require(isinstance(cited, list) and snapshot["metadata_source"] in cited and
             all(entry["source_url"] in cited for entry in sources.values()), "review must cite every bound metadata source")
    selected_author, selected_year = original.get("author"), str(original.get("year"))
    resolved_identity = False
    if "author" in decisions:
        decision = decisions["author"]
        _require(set(decision) == {"kind", "selected_authors", "evidence_ids"}, "unsupported author decision fields")
        _require(decision.get("kind") == "supply_missing_crossref_authors", "unsupported author decision")
        _require(not snapshot["message"].get("author") and not snapshot["message"].get("editor"),
                 "author supplement requires an absent deposited contributor array")
        authors = decision.get("selected_authors")
        _names(authors)
        selected_author = "; ".join(authors)
        _require(normalize(selected_author) == normalize(original.get("author")),
                 "missing-author supplement cannot change the discovery byline")
        _source_claims(decision, sources, "author", "author", authors)
    if "publication_dates" in decisions:
        decision = decisions["publication_dates"]
        _require(set(decision) == {"kind", "selected_year", "selected_role", "roles"},
                 "unsupported publication-date decision fields")
        _require(decision.get("kind") == "distinguish_publication_date_roles", "unsupported publication-date decision")
        roles = decision.get("roles")
        _require(isinstance(roles, list) and len(roles) == 2 and
                 {row.get("role") for row in roles if isinstance(row, dict)} == DATE_ROLES,
                 "both explicit print and online date roles required")
        role_years = {}
        for role in roles:
            _require(isinstance(role, dict) and set(role) == {"role", "year", "evidence_ids"},
                     "unsupported publication-date role fields")
            year = _year(role.get("year"))
            role_years[role["role"]] = year
            _source_claims(role, sources, "year", role["role"], year)
        selected_year = _year(decision.get("selected_year"))
        _require(decision.get("selected_role") in DATE_ROLES and
                 role_years[decision["selected_role"]] == selected_year and
                 str(original["year"]) in set(role_years.values()), "selected or discovery year is not explained by date roles")
        for role in ("published-online", "published-print", "issued", "published"):
            parts = snapshot["message"].get(role, {}).get("date-parts") or []
            if parts and parts[0]:
                deposited = str(parts[0][0])
                _require(deposited in set(role_years.values()) and
                         (role not in DATE_ROLES or role_years[role] == deposited),
                         "date-role review contradicts an explicit deposited date")
    conflicts = original.get("identity_conflicts") or []
    blocked = bool(conflicts) or original.get("status") == "blocked_identity_conflict"
    if "identity" in decisions:
        decision = decisions["identity"]
        _require(set(decision) == {"kind", "expected_conflicts_sha256", "selected_authors",
                                  "unverified_name_variants", "evidence_ids", "person_identity_verified"},
                 "unsupported byline decision fields")
        _require(decision.get("kind") == "prefer_source_byline_without_person_identity_merge" and
                 decision.get("person_identity_verified") is False, "identity decision cannot certify person identity")
        _require(blocked and isinstance(conflicts, list) and conflicts and
                 all(isinstance(c, dict) and c.get("field") == "author" for c in conflicts),
                 "only explicit author conflicts are eligible for byline preference")
        _require(decision.get("expected_conflicts_sha256") == canonical_digest(conflicts),
                 "original identity-conflict binding mismatch")
        authors = decision.get("selected_authors")
        _names(authors)
        selected_author = "; ".join(authors)
        _require(normalize(selected_author) == normalize(original.get("author")) and
                 _names(authors) == _names(_crossref_authors(snapshot)),
                 "byline preference must retain the exact deposited author form")
        _source_claims(decision, sources, "author", "author", authors)
        variants = original.get("metadata_variants")
        _require(isinstance(variants, list) and variants, "complete provider variants required")
        observed_names = {normalize(original.get("author"))}
        publication_type = snapshot["message"].get("type")
        equivalent_types = {publication_type}
        if publication_type == "journal-article":
            equivalent_types.add("article")
        for variant in variants:
            _require(isinstance(variant, dict) and candidate_doi(variant) == identifier and
                     normalize(variant.get("title")) == normalize(original["title"]) and
                     str(variant.get("year")) == str(original["year"]) and
                     variant.get("type", variant.get("publication_type")) in equivalent_types,
                     "byline preference cannot resolve DOI/title/year/type variant disagreements")
            _require(_text(variant.get("author")), "provider author variant missing")
            observed_names.add(normalize(variant["author"]))
        conflicting_names = set()
        for conflict in conflicts:
            values = conflict.get("values")
            _require(isinstance(values, list) and values and all(_text(v) for v in values),
                     "explicit conflicting bylines required")
            conflicting_names.update(normalize(v) for v in values)
        _require(conflicting_names == observed_names, "conflict bylines do not match complete provider observations")
        aliases = decision.get("unverified_name_variants")
        _require(isinstance(aliases, list) and aliases and all(_text(v) for v in aliases) and
                 len(set(normalize(v) for v in aliases)) == len(aliases) and
                 set(normalize(v) for v in aliases) == observed_names - {normalize(selected_author)},
                 "all non-selected name forms must remain explicitly unverified")
        resolved_identity = True
    _require(not blocked or resolved_identity, "unresolved candidate identity conflicts")
    return {"candidate_id": original["id"], "mode": mode, "raw_source_revalidated": mode == "raw_source",
            "evidence_snapshot_sha256": evidence_sha, "candidate_sha256": canonical_digest(original),
            "discovery_sha256": discovery_sha256, "crossref": expected_crossref,
            "selected_author": selected_author, "selected_year": selected_year,
            "allowed_metadata_reasons": sorted(allowed), "identity_conflicts_resolved": resolved_identity,
            "original_status": original.get("status"), "original_identity_conflicts": copy.deepcopy(conflicts),
            "original_metadata_variants": copy.deepcopy(original.get("metadata_variants", [])),
            "metadata_variants_sha256": canonical_digest(original.get("metadata_variants", [])),
            "decisions": copy.deepcopy(decisions), "source_validations": validations,
            "person_identity_verified": False, "independent_work_verified": False,
            "full_text_reviewed": False, "scientific_evidence_for_claim": False,
            "scope": "Publication byline/date metadata only; provider aliases and original conflicts retained; no person authority or passage approval"}


def canonical_primary_review(proof):
    """Keep immutable provenance in records; runtime revalidation stays in reports."""
    result = {key: copy.deepcopy(value) for key, value in proof.items()
              if key not in {"mode", "raw_source_revalidated", "source_validations"}}
    result["sources"] = [{key: copy.deepcopy(value) for key, value in source.items()
                          if key in {"evidence_id", "raw_source_sha256", "source_representation", "source_authority",
                                     "extraction_sha256", "pubmed_id"}}
                         for source in proof["source_validations"]]
    return result


def validate_primary_metadata_result(original, row, review, snapshot, proof):
    """Limit every result field to the verified decision and unchanged deposit."""
    _require(candidate_doi(row) == candidate_doi(original) and
             normalize(row.get("title")) == normalize(original.get("title")), "DOI/title change is prohibited")
    _require(normalize(row.get("author")) == normalize(proof["selected_author"]) and
             str(row.get("year")) == proof["selected_year"], "result author/year differs from verified decision")
    message = snapshot["message"]
    expected = {"publisher": message.get("publisher"), "pages": message.get("page"),
                "volume": message.get("volume"), "issue": message.get("issue"),
                "article_number": message.get("article-number"), "publication_type": message.get("type"),
                "container_title": "; ".join(message.get("container-title") or [])}
    for field, value in expected.items():
        if field in row:
            _require(value is not None and row[field] == value, "rich metadata disagrees with unchanged Crossref: " + field)
    allowed_urls = {original.get("url"), message.get("URL"), "https://doi.org/" + candidate_doi(original)}
    _require(row.get("url") in allowed_urls, "result URL is not the bound publication locator")
    _require(row.get("contributor_role", "author") == "author" and "editor" not in row,
             "author evidence cannot reclassify contributors as editors")
    source_isbns = {isbn13(value) for value in message.get("ISBN", [])}
    for field in ("isbn", "isbns", "container_isbn"):
        if field not in row:
            continue
        values = [row[field]] if field == "isbn" else row[field]
        _require(source_isbns and all(isbn13(v) and isbn13(v) in source_isbns for v in values),
                 "ISBN lacks bound Crossref provenance")
        _require((field == "container_isbn") == (message.get("type") == "book-chapter"),
                 "ISBN has the wrong publication role")
