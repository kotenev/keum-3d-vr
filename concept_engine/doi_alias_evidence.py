"""Verify a recorded DOI resolver alias, without merging bibliographic records.

A shared title alone is insufficient. Both DOI resolver requests must reach the
same publisher resource, whose complete selected citation metadata must agree.
Independent requests to Crossref must return the same canonical DOI and article
identity. Raw mode rereads bound response bytes; pinned mode checks only an
earlier extraction. Neither mode reenacts or authenticates the HTTP exchange.
"""
from __future__ import annotations

from datetime import datetime
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

if __package__:
    from .primary_author_evidence import canonical_digest
    from .review_identity import normalize, normalize_doi
else:
    from primary_author_evidence import canonical_digest
    from review_identity import normalize, normalize_doi

SCHEMA = "keum.metadata.doi-resolver-alias.v1"
FIELDS = ("citation_doi", "citation_title", "citation_author", "citation_journal_title", "citation_issn",
          "citation_volume", "citation_issue", "citation_firstpage", "citation_lastpage")
TOP_FIELDS = {"schema", "alias_doi", "canonical_doi", "reviewer", "reviewed_at", "rationale",
              "publisher_responses", "registry_responses", "extraction_sha256"}
RESPONSE_FIELDS = {"requested_url", "resolved_url", "retrieved_at", "http_status",
                   "raw_source_path", "raw_source_sha256", "metadata"}


def _require(condition, reason):
    if not condition:
        raise ValueError("doi_alias_" + reason)


def _stamp(value):
    _require(isinstance(value, str), "timestamp_required")
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    _require(stamp.tzinfo is not None, "timestamp_requires_timezone")
    return stamp


def _url(value):
    _require(isinstance(value, str), "url_required")
    parts = urlsplit(value)
    _require(parts.scheme == "https" and parts.hostname and not parts.username and not parts.password
             and not parts.fragment and parts.port in {None, 443}, "public_https_url_required")
    return parts


def extraction(document):
    # Local cache paths do not change the recorded bibliographic assertions.
    result = {key: document.get(key) for key in TOP_FIELDS - {"extraction_sha256"}}
    for collection in ("publisher_responses", "registry_responses"):
        result[collection] = [{key: value for key, value in row.items() if key != "raw_source_path"}
                              for row in document.get(collection, [])]
    return result


class _Meta(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.values = {}

    def handle_starttag(self, tag, attrs):
        if tag.lower() != "meta":
            return
        values = dict(attrs)
        name = values.get("name", "").casefold()
        if name in FIELDS:
            self.values.setdefault(name, []).append(values.get("content", ""))


def publisher_metadata(raw):
    _require(0 < len(raw) < 8 * 1024 * 1024, "publisher_response_size_invalid")
    parser = _Meta()
    parser.feed(raw.decode("utf-8"))
    return parser.values


def registry_metadata(raw):
    _require(0 < len(raw) < 8 * 1024 * 1024, "registry_response_size_invalid")
    def unique(pairs):
        value = {}
        for key, child in pairs:
            _require(key not in value, "duplicate_registry_key")
            value[key] = child
        return value
    document = json.loads(raw, object_pairs_hook=unique)
    _require(document.get("status") == "ok" and document.get("message-type") == "work",
             "successful_crossref_work_required")
    message = document.get("message", {})
    _require(isinstance(message, dict), "crossref_message_invalid")
    return {key: message.get(key) for key in ("DOI", "title", "author", "container-title", "ISSN", "volume",
                                             "issue", "page", "type")}


def _raw(root, row):
    relative = Path(row["raw_source_path"])
    _require(not relative.is_absolute() and ".." not in relative.parts and "\\" not in str(relative),
             "relative_cache_path_required")
    path = (root / relative).resolve()
    _require(path.is_relative_to(root), "cache_path_escapes_root")
    raw = path.read_bytes()
    _require(hashlib.sha256(raw).hexdigest() == row["raw_source_sha256"], "raw_hash_mismatch")
    return raw


def verify_alias(document, root, mode="raw_source"):
    """Verify the two narrowly identified DOI aliases and retained provenance."""
    root = Path(root).resolve()
    _require(mode in {"raw_source", "pinned_metadata_extraction"}, "unsupported_mode")
    _require(isinstance(document, dict) and set(document) == TOP_FIELDS and document["schema"] == SCHEMA,
             "schema_or_fields_invalid")
    alias, canonical = document["alias_doi"], document["canonical_doi"]
    _require(normalize_doi(alias) == alias and normalize_doi(canonical) == canonical and alias != canonical,
             "two_distinct_normalized_dois_required")
    for key in ("reviewer", "rationale"):
        _require(isinstance(document[key], str) and document[key].strip(), "review_provenance_required")
    reviewed = _stamp(document["reviewed_at"])
    _require(document["extraction_sha256"] == canonical_digest(extraction(document)), "extraction_hash_mismatch")
    publisher, registry = document["publisher_responses"], document["registry_responses"]
    for collection, prefix in ((publisher, "https://doi.org/"), (registry, "https://api.crossref.org/works/")):
        _require(isinstance(collection, list) and len(collection) == 2 and
                 all(isinstance(row, dict) and set(row) == RESPONSE_FIELDS for row in collection),
                 "two_exact_responses_required")
        _require({row["requested_url"] for row in collection} == {prefix + alias, prefix + canonical},
                 "both_dois_must_be_requested")
        for row in collection:
            _url(row["requested_url"])
            _url(row["resolved_url"])
            _require(type(row["http_status"]) is int and row["http_status"] == 200,
                     "successful_response_required")
            _require(_stamp(row["retrieved_at"]) <= reviewed, "review_precedes_acquisition")
            _require(isinstance(row["raw_source_sha256"], str) and
                     re.fullmatch(r"[0-9a-f]{64}", row["raw_source_sha256"]), "raw_hash_required")
            _require(isinstance(row["raw_source_path"], str) and bool(row["raw_source_path"]), "cache_path_required")
    _require(len({row["resolved_url"] for row in publisher}) == 1, "publisher_targets_differ")
    _require(_url(publisher[0]["resolved_url"]).hostname not in {"doi.org", "api.crossref.org"},
             "publisher_resource_required")
    _require(all(row["resolved_url"] == "https://api.crossref.org/works/" + canonical for row in registry),
             "registry_targets_not_canonical")
    for row in publisher:
        meta = row["metadata"]
        _require(isinstance(meta, dict) and set(meta) == set(FIELDS) and
                 all(isinstance(value, list) and value and
                     all(isinstance(item, str) and item.strip() for item in value) for value in meta.values()),
                 "complete_publisher_metadata_required")
        _require(all(len(meta[key]) == 1 for key in FIELDS if key not in {"citation_author", "citation_issn"}) and
                 len(set(meta["citation_author"])) == len(meta["citation_author"]), "ambiguous_citation_metadata")
        _require(meta["citation_doi"] == [canonical], "publisher_doi_not_canonical")
        if mode == "raw_source":
            _require(publisher_metadata(_raw(root, row)) == meta, "publisher_extraction_mismatch")
    _require(publisher[0]["metadata"] == publisher[1]["metadata"], "publisher_identities_differ")
    expected = publisher[0]["metadata"]
    for row in registry:
        meta = row["metadata"]
        _require(isinstance(meta, dict) and set(meta) == {"DOI", "title", "author", "container-title", "ISSN", "volume",
                                                       "issue", "page", "type"}, "registry_fields_invalid")
        _require(meta["DOI"] == canonical and meta["type"] == "journal-article", "registry_identity_invalid")
        _require(isinstance(meta["title"], list) and len(meta["title"]) == 1 and
                 normalize(meta["title"][0]) == normalize(expected["citation_title"][0]), "registry_title_mismatch")
        _require(isinstance(meta["container-title"], list) and len(meta["container-title"]) == 1 and
                 isinstance(meta["container-title"][0], str) and meta["container-title"][0].strip(),
                 "registry_journal_required")
        # A publisher may omit a journal subtitle. Preserve that literal
        # difference; exact nonempty ISSN sets bind the journal identity.
        _require(isinstance(meta["ISSN"], list) and meta["ISSN"] and
                 all(isinstance(value, str) and re.fullmatch(r"\d{4}-\d{3}[\dX]", value)
                     for value in [*meta["ISSN"], *expected["citation_issn"]]) and
                 set(meta["ISSN"]) == set(expected["citation_issn"]), "registry_issn_mismatch")
        authors = meta["author"]
        _require(isinstance(authors, list) and authors and all(isinstance(a, dict) and
                 isinstance(a.get("given"), str) and isinstance(a.get("family"), str) for a in authors),
                 "registry_ordered_authors_required")
        names = [normalize(a["given"] + " " + a["family"]) for a in authors]
        _require(names == [normalize(a) for a in expected["citation_author"]], "registry_authors_mismatch")
        _require(meta["volume"] == expected["citation_volume"][0] and meta["issue"] == expected["citation_issue"][0]
                 and meta["page"] == expected["citation_firstpage"][0] + "-" + expected["citation_lastpage"][0],
                 "registry_location_mismatch")
        if mode == "raw_source":
            _require(registry_metadata(_raw(root, row)) == meta, "registry_extraction_mismatch")
    _require(registry[0]["metadata"] == registry[1]["metadata"], "registry_identities_differ")
    return {"type": "doi_resolver_alias", "mode": mode, "alias_doi": alias, "canonical_doi": canonical,
            "extraction_sha256": document["extraction_sha256"], "raw_source_revalidated": mode == "raw_source",
            "http_requests_reexecuted": False, "record_merge_permitted": False,
            "canonical_records_changed": 0, "scientific_claims_approved": 0,
            "publisher_journal_title": expected["citation_journal_title"][0],
            "registry_journal_title": registry[0]["metadata"]["container-title"][0],
            "journal_issn": sorted(expected["citation_issn"]),
            "scope": "Recorded DOI alias and identical publisher/registry article identity only; HTTP provenance is a dated observation, not an authenticated redirect replay or work-count proof"}
