"""Offline, provenance-preserving audit of contradictory bibliography metadata.

This registry compares assertions, not the truth or scientific value of works.
It never merges identifiers, edits canonical records, or chooses a preferred
provider. Explicit reviewed decisions are replayed only while their evidence is
unchanged. Missing values and documented publication variants remain distinct
from contradictory assertions.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property
import gzip
import hashlib
import html
from html.parser import HTMLParser
from itertools import combinations
import json
from pathlib import Path
import re
import subprocess
import unicodedata
from urllib.parse import urlsplit, urlunsplit

if __package__:
    from .bibliographic_index_evidence import reviewed_index_extraction, verify_pubmed_xml
    from .doi_alias_evidence import verify_alias
    from .primary_author_evidence import canonical_digest, verify_primary_author
    from .review_identity import REVIEW_SCHEMA, bound_candidates, normalize_doi
    from .verify_bibliography_batch import message_digest, metadata_check
else:
    from bibliographic_index_evidence import reviewed_index_extraction, verify_pubmed_xml
    from doi_alias_evidence import verify_alias
    from primary_author_evidence import canonical_digest, verify_primary_author
    from review_identity import REVIEW_SCHEMA, bound_candidates, normalize_doi
    from verify_bibliography_batch import message_digest, metadata_check

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "keum.bibliography.metadata-conflicts.v1"
RESOLUTION_SCHEMA = "keum.bibliography.metadata-conflict-resolutions.v1"
EVIDENCE_SCHEMA = "keum.bibliography.metadata-conflict-primary-evidence.v1"
FIELDS = ("doi", "title", "author", "type", "year", "edition")
UNKNOWN = {"", "n d", "nd", "unknown", "none", "null", "ongoing", "not available"}
TYPE_LABELS = {"article", "journal article", "proceedings article", "review", "review article", "book review",
               "book", "monograph", "textbook", "reference book", "edited book", "chapter", "book chapter",
               "book part", "reference entry", "dissertation", "thesis", "preprint", "dataset", "software",
               "report", "standard", "peer review", "editorial", "erratum", "retraction"}


def digest(value):
    return canonical_digest(value)


def normalize(value):
    value = re.sub(r"<[^>]+>", "", html.unescape(str(value or "")))
    value = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(re.findall(r"[^\W_]+", value))


def safe_url(value):
    """Report locator URLs without credentials, fragments or query secrets."""
    if not isinstance(value, str):
        return None
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    if parsed.scheme not in {"https", "http"} or not parsed.hostname:
        return None
    return urlunsplit((parsed.scheme, parsed.hostname, parsed.path, "", ""))


def doi(value):
    try:
        return normalize_doi(value)
    except (ValueError, TypeError):
        return None


def known(value):
    if isinstance(value, list):
        return bool(value) and any(known(v) for v in value)
    return value is not None and normalize(value) not in UNKNOWN


def type_label(value):
    return normalize(value).removeprefix("info eu repo semantics ")


@dataclass(frozen=True)
class Source:
    label: str
    raw: bytes
    data: dict

    @cached_property
    def sha256(self):
        return hashlib.sha256(self.raw).hexdigest()


def source(label, data):
    """Convenient deterministic source wrapper for callers and unit fixtures."""
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return Source(str(label), raw, json.loads(raw))


def load_source(path):
    path = Path(path)
    raw = path.read_bytes()
    if path.suffix == ".gz":
        raw = gzip.decompress(raw)
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("Source document must be an object")
    absolute = path.resolve()
    label = str(absolute.relative_to(ROOT.resolve())) if absolute.is_relative_to(ROOT.resolve()) else str(absolute)
    return Source(label, raw, value)


class _MetadataHTML(HTMLParser):
    """Minimal deterministic extraction for explicit metadata locators only."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta = defaultdict(list)
        self.text = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in {"script", "style"}:
            self.skip += 1
        if tag == "meta" and "content" in attrs:
            key = attrs.get("name") or attrs.get("property")
            if key:
                self.meta[key.casefold()].append(attrs["content"])

    def handle_endtag(self, tag):
        if tag in {"script", "style"} and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.text.append(data.strip())


def reviewed_extraction(entry):
    if entry.get("source_representation") == "raw_pubmed_xml":
        return reviewed_index_extraction(entry)
    return {key: entry.get(key) for key in ("evidence_id", "doi", "title", "source_url",
            "source_representation", "raw_source_sha256", "identity_locators", "assertions")}


def _assertion_matches_literal(entry, claim):
    """Bind the asserted value to its typed locator, not merely to nearby text.

    These are syntactic checks on an explicitly reviewed extraction. They do
    not infer person identity or establish that a source's assertion is true.
    """
    field, value, role, loc = claim["field"], claim["value"], claim["qualifier"], claim["locator"]
    kind = loc.get("type")
    supported = False
    if kind == "retrieved_metadata":
        if not isinstance(loc.get("reported_values"), list) or not loc["reported_values"]:
            raise ValueError("primary_metadata_locator_values_invalid")
        label = loc.get("field_label")
        if field == "author":
            typed = role in {"author", "editor"} and label == role
        elif field == "year":
            typed = role in {"published", "issued", "published-print", "published-online",
                             "copyright_year", "original_edition_year"} and label == role
        else:
            typed = label in {field, role}
        supported = typed and any(_normal_value(field, claim) == _normal_value(field, {"value": item})
                                  for item in loc.get("reported_values", []))
    elif kind == "publisher_url_path":
        allowed = {"/books/mono/": {"book", "monograph", "reference book", "textbook"},
                   "/chapters/edit/": {"chapter", "book chapter", "book part"}}
        prefix = loc.get("prefix")
        supported = (field == "type" and type_label(value) in allowed.get(prefix, set())
                     and urlsplit(entry["source_url"]).path.startswith(prefix))
    elif kind == "html_meta":
        name, expected = str(loc.get("name", "")).casefold(), loc.get("expected")
        if not isinstance(expected, list) or not expected or not all(isinstance(item, str) for item in expected):
            raise ValueError("primary_metadata_locator_values_invalid")
        if field == "author":
            author_tags = {"citation_author", "bepress_citation_author", "author", "dc.creator", "dc.creator.personalname", "dc.contributor.author"}
            editor_tags = {"citation_editor", "dc.contributor.editor"}
            typed_role = name in (author_tags if role == "author" else editor_tags if role == "editor" else set())
            supported = typed_role and _normal_value(field, claim) == _normal_value(field, {"value": expected})
        elif field == "year":
            date_roles = {"citation_online_date": {"published-online"},
                          "citation_publication_date": {"published-print", "published"},
                          "citation_date": {"published"}, "copyright_year": {"copyright_year"}}
            years = [re.match(r"^(\d{4})(?=[-/]|$)", item.strip()) for item in expected]
            supported = role in date_roles.get(name, set()) and all(match and int(match[1]) == int(value) for match in years)
        else:
            tags = {"title": {"citation_title", "dc.title", "bepress_citation_title"},
                    "doi": {"citation_doi", "dc.identifier", "prism.doi"},
                    "edition": {"citation_edition", "edition"},
                    "type": {"citation_type", "dc.type", "prism.aggregationtype"}}
            supported = name in tags.get(field, set()) and any(
                _normal_value(field, claim) == _normal_value(field, {"value": item}) for item in expected)
    elif kind in {"html_text", "pdf_text"}:
        literal = " ".join(str(loc.get("exact_text", "")).split())
        if field == "author":
            byline = re.fullmatch(r"(Authors?|Editors?)\s*:\s*(.+)", literal, re.I)
            supported = (byline is not None and role == ("editor" if byline[1].casefold().startswith("editor") else "author")
                         and normalize(byline[2]) == normalize("; ".join(value)))
            if "separator" in loc:
                separator = loc["separator"]
                supported = (supported and isinstance(separator, str) and separator in {"; ", ", "} and
                             [normalize(name) for name in byline[2].split(separator)] ==
                             [normalize(name) for name in value])
        elif field == "year":
            date_text = None
            if role in {"published-online", "published-print"}:
                marker = "online" if role == "published-online" else "print"
                match = re.search(r"\bPublished[\s-]+" + marker + r"\s*:?\s*(.+)", literal, re.I)
                if match:
                    date_text = match[1]
                elif kind == "html_text":
                    book = re.fullmatch(r"(eBook|Softcover|Hardcover|Paperback)\s+ISBN\s*:\s*.+?\s+Published\s*:\s*(.+)", literal, re.I)
                    if book and role == ("published-online" if book[1].casefold() == "ebook" else "published-print"):
                        date_text = book[2]
                    elif role == "published-print" and re.fullmatch(r"(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{4}", literal, re.I):
                        # A reviewed issue-month label: the year is literal;
                        # the editorial interpretation of the role is retained.
                        date_text = literal
            elif role == "copyright_year" and re.search(r"\bcopyright\b|©", literal, re.I):
                date_text = literal
            elif role == "original_edition_year" and re.fullmatch(r"Reprint of the \d{4} Edition", literal, re.I):
                date_text = literal
            supported = date_text is not None and set(re.findall(r"(?<!\d)\d{4}(?!\d)", date_text)) == {str(value)}
        elif field == "title" and claim.get("main_title") is not None:
            subtitle = re.fullmatch(r"(?:Book\s+)?subtitle\s*:\s*(.+)", literal, re.I)
            supported = (subtitle is not None and normalize(claim["main_title"]) == normalize(entry["title"])
                         and normalize(value) == normalize(claim["main_title"] + ": " + subtitle[1]))
        elif field in {"title", "edition", "type"}:
            label = {"title": r"(?:Book\s+)?title", "edition": r"(?:Book\s+)?edition", "type": r"(?:Publication\s+)?type"}[field]
            if field == "edition" and "edition_label" in loc:
                if loc["edition_label"] != "Edition number":
                    raise ValueError("primary_edition_label_unsupported")
                label = r"Edition\s+number"
                if not re.match(r"^" + label + r"\s*:", literal, re.I):
                    raise ValueError("primary_edition_assertion_not_supported_by_locator")
            text = re.sub(r"^" + label + r"\s*:\s*", "", literal, flags=re.I)
            supported = _normal_value(field, claim) == _normal_value(field, {"value": text})
        elif field == "doi":
            supported = doi(literal) == doi(value)
    if not supported:
        raise ValueError("primary_" + field + "_assertion_not_supported_by_locator")


def verify_review_evidence(entry, root=ROOT, mode="raw_source"):
    """Verify a reviewed metadata extraction, never the truth of its contents.

    The default requires the original bytes. Offline replay is explicit and
    reports that those bytes have not been re-read. An external retrieval
    excerpt is separately labelled and never presented as the publisher HTML.
    """
    if mode not in {"raw_source", "pinned_metadata_extraction"}:
        raise ValueError("unsupported_primary_evidence_mode")
    if isinstance(entry, dict) and entry.get("source_representation") == "raw_pubmed_xml":
        return verify_pubmed_xml(entry, root, mode)
    if not isinstance(entry, dict) or not doi(entry.get("doi")) or not known(entry.get("title")):
        raise ValueError("primary_evidence_identity_missing")
    if not safe_url(entry.get("source_url")) or not entry["source_url"].startswith("https://"):
        raise ValueError("primary_evidence_source_url_invalid")
    if not entry.get("reviewer") or not entry.get("reviewed_at"):
        raise ValueError("primary_evidence_review_missing")
    datetime.fromisoformat(entry["reviewed_at"].replace("Z", "+00:00"))
    if entry.get("extraction_sha256") != digest(reviewed_extraction(entry)):
        raise ValueError("primary_extraction_digest_mismatch")
    claims = entry.get("assertions")
    locators = entry.get("identity_locators")
    if not isinstance(claims, list) or not claims or not isinstance(locators, list) or not locators:
        raise ValueError("primary_evidence_assertions_or_locators_missing")
    if not any(loc.get("identity_field") == "doi" and doi(loc.get("identity_value")) == doi(entry["doi"]) for loc in locators):
        raise ValueError("primary_evidence_doi_locator_missing")
    if not any(loc.get("identity_field") == "title" and normalize(loc.get("identity_value")) == normalize(entry["title"]) for loc in locators):
        raise ValueError("primary_evidence_title_locator_missing")
    for loc in locators:
        literals = (loc.get("expected", []) if loc.get("type") == "html_meta" else
                    loc.get("reported_values", []) if loc.get("type") == "retrieved_metadata" else [loc.get("exact_text")])
        if loc.get("identity_field") == "doi" and not any(doi(value) == doi(entry["doi"]) for value in literals):
            raise ValueError("primary_doi_locator_does_not_bind_identity")
        if loc.get("identity_field") == "title" and not any(normalize(value) == normalize(entry["title"]) for value in literals):
            raise ValueError("primary_title_locator_does_not_bind_identity")
    for claim in claims:
        if claim.get("field") not in FIELDS or not known(claim.get("value")) or not claim.get("qualifier") or not isinstance(claim.get("locator"), dict):
            raise ValueError("primary_evidence_assertion_invalid")
        if claim["field"] == "year" and not re.fullmatch(r"\d{4}", str(claim["value"])):
            raise ValueError("primary_evidence_year_invalid")
        if claim["field"] == "author" and (not isinstance(claim["value"], list) or not all(isinstance(n, str) and known(n) for n in claim["value"])):
            raise ValueError("primary_evidence_contributors_invalid")
        if claim["field"] == "doi" and doi(claim["value"]) != doi(entry["doi"]):
            raise ValueError("primary_evidence_asserted_doi_mismatch")
        if claim["field"] == "type" and type_label(claim["value"]) not in TYPE_LABELS:
            raise ValueError("primary_evidence_type_invalid")
    representation = entry.get("source_representation")
    if representation not in {"raw_html", "raw_pdf", "retrieved_publisher_excerpt"}:
        raise ValueError("primary_evidence_representation_invalid")
    if representation in {"raw_html", "raw_pdf"} and not re.fullmatch(r"[0-9a-f]{64}", str(entry.get("raw_source_sha256"))):
        raise ValueError("primary_evidence_raw_hash_missing")
    if representation == "retrieved_publisher_excerpt" and (entry.get("raw_source_sha256") is not None or not entry.get("retrieval_reference")):
        raise ValueError("retrieval_excerpt_cannot_claim_raw_source_hash")
    all_locators = [*locators, *(claim["locator"] for claim in claims)]
    if representation == "retrieved_publisher_excerpt" and any(loc.get("type") != "retrieved_metadata" for loc in all_locators):
        raise ValueError("retrieval_excerpt_cannot_claim_raw_html_locator")
    if representation == "raw_html" and any(loc.get("type") not in {"html_meta", "html_text", "publisher_url_path"} for loc in all_locators):
        raise ValueError("primary_raw_locator_invalid")
    if representation == "raw_pdf" and any(loc.get("type") != "pdf_text" or type(loc.get("page")) is not int or loc["page"] < 1 or not known(loc.get("exact_text")) for loc in all_locators):
        raise ValueError("primary_pdf_metadata_locator_invalid")
    for claim in claims:
        _assertion_matches_literal(entry, claim)
    if mode == "raw_source":
        if representation not in {"raw_html", "raw_pdf"}:
            raise ValueError("original_publisher_bytes_not_available")
        path = _repo_path(entry.get("raw_source_path"), root)
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry["raw_source_sha256"]:
            raise ValueError("primary_raw_source_digest_mismatch")
        if representation == "raw_pdf":
            if not raw.startswith(b"%PDF-"):
                raise ValueError("primary_pdf_header_invalid")
            try:
                info = subprocess.run(["pdfinfo", str(path)], capture_output=True, check=True, timeout=15).stdout.decode("utf-8")
                count = re.search(r"^Pages:\s+(\d+)", info, re.M)
                if not count or any(loc["page"] > int(count[1]) for loc in all_locators):
                    raise ValueError("primary_pdf_metadata_page_out_of_range")
                texts = {page: " ".join(subprocess.run(["pdftotext", "-f", str(page), "-l", str(page), "-layout", str(path), "-"],
                    capture_output=True, check=True, timeout=15).stdout.decode("utf-8").split()) for page in {loc["page"] for loc in all_locators}}
            except (subprocess.SubprocessError, UnicodeError) as exc:
                raise ValueError("primary_pdf_metadata_extraction_failed") from exc
            if any(" ".join(loc["exact_text"].split()) not in texts[loc["page"]] for loc in all_locators):
                raise ValueError("primary_pdf_metadata_text_locator_mismatch")
            if path.read_bytes() != raw:
                raise ValueError("primary_raw_source_changed_during_extraction")
            return {"raw_source_revalidated": True, "mode": mode, "source_representation": representation,
                "extraction_sha256": entry["extraction_sha256"], "pdf_pages_checked": sorted(texts),
                "scope": "Exact bibliographic metadata text locators only; no scientific passage approval or visual content review"}
        parser = _MetadataHTML()
        parser.feed(raw.decode("utf-8"))
        text = " ".join(" ".join(parser.text).split())
        for loc in [*locators, *(claim["locator"] for claim in claims)]:
            if loc.get("type") == "html_meta":
                actual = parser.meta.get(str(loc.get("name", "")).casefold(), [])
                if actual != loc.get("expected"):
                    raise ValueError("primary_html_meta_locator_mismatch")
            elif loc.get("type") == "html_text":
                excerpt = " ".join(str(loc.get("exact_text", "")).split())
                if not excerpt or excerpt not in text:
                    raise ValueError("primary_html_text_locator_mismatch")
            elif loc.get("type") == "publisher_url_path":
                prefix = loc.get("prefix")
                if not isinstance(prefix, str) or not prefix.startswith("/") or not urlsplit(entry["source_url"]).path.startswith(prefix):
                    raise ValueError("primary_publisher_route_locator_mismatch")
            else:
                raise ValueError("primary_locator_type_not_replayable")
    return {"raw_source_revalidated": mode == "raw_source", "mode": mode,
            "source_representation": representation, "extraction_sha256": entry["extraction_sha256"],
            "scope": "Explicitly reviewed bibliographic metadata only; no page-level scientific claim or author authority certification"}


def _names(people):
    if not isinstance(people, list):
        return []
    # Keep every position. Dropping a malformed contributor would turn an
    # incomplete byline into a seemingly complete, shorter author assertion.
    # The unparsed original objects remain in the `contributors` provenance.
    return [str(p.get("name") or " ".join(str(p.get(k) or "") for k in ("given", "family")).strip())
            if isinstance(p, dict) else "" for p in people]


def _year(value):
    if isinstance(value, dict):
        parts = value.get("date-parts") or []
        return parts[0][0] if parts and isinstance(parts[0], list) and parts[0] else None
    return value


def assertions(row, provider_metadata=None):
    """Retain asserted values and their date/name roles; do not fill unknowns."""
    values = {field: [] for field in FIELDS}

    def add(field, value, qualifier="unspecified", **extra):
        state = "known" if known(value) else "unknown"
        if field == "author" and known(value) and re.search(r"\bet\s+al\b", str(value), re.I):
            state = "partial"
        if field == "author" and known(value) and isinstance(value, list) and any(not known(name) for name in value):
            state = "partial"
            extra["representation"] = "contains_unknown_contributor_slots"
        if field == "author" and re.search(r"(?:BEGIN\s*:\s*vCard|<[^>]*vcard\b)", str(value), re.I):
            # A contact record is not an asserted personal name. Retain the
            # complete payload for a parser/source review instead of comparing
            # its semicolons as if they separated individual contributors.
            state = "partial"
            extra["representation"] = "structured_vcard_not_parsed"
        if field == "year" and known(value) and not re.fullmatch(r"\d{4}", str(value)):
            state = "partial"
        if field == "type" and known(value) and type_label(value) not in TYPE_LABELS:
            state = "partial"  # text/other/unknown provider vocabularies are not contradictions.
        if field == "doi" and known(value) and not doi(value):
            state = "invalid"
        item = {"value": value, "qualifier": qualifier, "state": state, **extra}
        if item not in values[field]:
            values[field].append(item)

    for key in ("doi", "DOI", "requested_doi"):
        if key in row:
            add("doi", row[key], key)
    url = row.get("url") or row.get("URL")
    url_host = urlsplit(safe_url(url)).hostname if safe_url(url) else None
    if isinstance(url, str) and url_host in {"doi.org", "dx.doi.org"}:
        add("doi", url, "resolver_url")
    add("title", row.get("title"), "display_title")
    author = row.get("author")
    contributor_role = "editor" if row.get("contributor_role") == "editor" else "author"
    if isinstance(author, str) and re.search(r"\(\s*eds?\.?\s*\)\s*$", author, re.I):
        # Preserve the display string and its explicit role marker. Do not
        # silently turn an editor into an author or rewrite canonical names.
        contributor_role = "editor_marked_display"
    add("author", [p.strip() for p in author.split(";")] if isinstance(author, str) else author,
        contributor_role)
    add("year", row.get("year"), "display_year")
    # Evidential roles such as historical-secondary are not publication types.
    add("type", row.get("type") or row.get("publication_type"), "publication_type")
    add("edition", row.get("edition") or row.get("edition_number"), "edition")
    msg = provider_metadata or {}
    if msg:
        if msg.get("DOI"):
            add("doi", msg["DOI"], "provider_metadata.DOI")
        titles = msg.get("title") if isinstance(msg.get("title"), list) else []
        title = titles[0] if titles else ""
        subtitle = " ".join(msg.get("subtitle") or []) if isinstance(msg.get("subtitle"), list) else ""
        if title:
            add("title", title, "deposited_main_title")
            if len(titles) > 1:
                for alternative in titles:
                    add("title", alternative, "deposited_title_alternative", declared_title_set=titles)
            if subtitle:
                add("title", title + ": " + subtitle, "deposited_title_with_subtitle", main_title=title)
        if isinstance(msg.get("author"), list):
            add("author", _names(msg["author"]), "author", contributors=msg["author"])
        if isinstance(msg.get("editor"), list):
            add("author", _names(msg["editor"]), "editor", contributors=msg["editor"])
        authorships = msg.get("authorships")
        if isinstance(authorships, list) and authorships and all(isinstance(a, dict) and a.get("raw_author_name") for a in authorships):
            add("author", [a["raw_author_name"] for a in authorships], "author", representation="openalex_raw_author_name")
        for key in ("issued", "published", "published-print", "published-online"):
            if key in msg:
                add("year", _year(msg[key]), key)
        if msg.get("type"):
            add("type", msg["type"], "deposited_type")
        primary_location = msg.get("primary_location") or {}
        if isinstance(primary_location, dict) and primary_location.get("raw_type"):
            add("type", primary_location["raw_type"], "primary_location.raw_type")
        if msg.get("edition-number"):
            add("edition", msg["edition-number"], "deposited_edition")
    return values


def _identity(row, values):
    dois = sorted({doi(item["value"]) for item in values["doi"] if doi(item["value"])})
    if len(dois) == 1:
        return "doi:" + dois[0]
    if len(dois) > 1:
        persistent = row.get("provider_id") or row.get("id")
        return "record-with-conflicting-doi:" + digest({"provider": row.get("provider"), "record_id": persistent,
            "fallback_signature": None if persistent else {k: normalize(row.get(k)) for k in ("title", "author", "year")}})
    signature = {key: normalize(row.get(key)) for key in ("title", "author", "year")}
    # A DOI-less signature is an observation grouping aid, not work identity.
    signature["provider_id"] = row.get("provider_id") or row.get("url") or row.get("id")
    return "doi-less-record:" + digest(signature)


def observation(row, document, pointer, kind, *, provider=None, provider_metadata=None,
                subject=None, provenance=None, candidate_id=None, reference_id=None):
    fields = assertions(row, provider_metadata)
    subject = subject or _identity(row, fields)
    record_sha = digest({"row": row, "provider_metadata": provider_metadata})
    provider = provider or row.get("provider") or kind
    payload = {"subject": subject, "kind": kind, "provider": provider,
               "provider_id": row.get("provider_id"), "fields": fields, "record_sha256": record_sha}
    source_identity = row.get("provider_id") or reference_id or safe_url(row.get("url") or row.get("URL")) or subject
    return {"observation_id": "observation-" + digest(payload), **payload,
            "source_identity": source_identity,
            "source_url": safe_url(row.get("url") or row.get("URL")),
            "candidate_ids": [candidate_id] if candidate_id else [],
            "reference_ids": [reference_id] if reference_id else [],
            "provenance": [{"document": document.label, "document_sha256": document.sha256,
                            "pointer": pointer, **(provenance or {})}]}


def collect_observations(discovery=None, references=None, metadata=(), primary=(), corrections=(),
                         review_evidence=(), root=ROOT, evidence_mode="raw_source"):
    observations, errors, legacy = [], [], {}
    if discovery:
        candidates = discovery.data.get("candidates", [])
        legacy = {"document": discovery.label, "sha256": discovery.sha256,
                  "schema": discovery.data.get("schema"), "candidate_records": len(candidates),
                  "candidate_records_with_original_flags": sum(bool(r.get("identity_conflicts")) for r in candidates),
                  "original_flag_fields": dict(sorted(Counter(flag.get("field") for r in candidates
                      for flag in r.get("identity_conflicts", [])).items())),
                  "provider_error_count": len(discovery.data.get("errors", []))}
        for bucket in ("candidates", "already_indexed_observations"):
            for i, candidate in enumerate(discovery.data.get(bucket, [])):
                variants = candidate.get("metadata_variants") or [candidate]
                context = defaultdict(list)
                for entry in candidate.get("source_observations", []):
                    context[entry.get("metadata_variant")].append(entry)
                for j, variant in enumerate(variants):
                    raw = {k: v for k, v in variant.items() if k != "provider_metadata"}
                    obs = observation(raw, discovery, f"/{bucket}/{i}/metadata_variants/{j}", "discovery_provider",
                        provider_metadata=variant.get("provider_metadata"), candidate_id=candidate.get("id"),
                        provenance={"source_observations": context.get(j, []),
                                    "original_flags": candidate.get("identity_conflicts", [])})
                    observations.append(obs)
    if references:
        for i, row in enumerate(references.data.get("records", [])):
            # Review prose can change independently of the asserted metadata.
            short = {k: v for k, v in row.items() if k not in {"review", "scope"}}
            observations.append(observation(short, references, f"/records/{i}", "canonical_record",
                                            reference_id=row.get("id")))
    for document in metadata:
        snapshots = document.data.get("snapshots", document.data)
        for key, snapshot in snapshots.items():
            if isinstance(snapshot, dict) and snapshot.get("error"):
                errors.append({"document": document.label, "record": str(key), "reason": "provider_error"})
                continue
            if not isinstance(snapshot, dict) or "message" not in snapshot:
                continue
            msg = snapshot["message"]
            if not isinstance(msg, dict) or snapshot.get("message_sha256") != message_digest(msg):
                errors.append({"document": document.label, "record": str(key), "reason": "crossref_message_digest_mismatch"})
                continue
            requested, declared, returned = doi(key), doi(snapshot.get("doi")), doi(msg.get("DOI"))
            identifier_complete = all((requested, declared, returned))
            if not identifier_complete:
                # Unknown identity is not a contrary DOI assertion, but it
                # cannot pass a checked-snapshot integrity gate either.
                errors.append({"document": document.label, "record": str(key),
                               "reason": "crossref_identifier_binding_incomplete"})
            identifier_conflict = requested != returned or declared != requested
            row = {"doi": snapshot.get("doi") or key, "DOI": msg.get("DOI"), "url": msg.get("URL"),
                   "title": (msg.get("title") or [None])[0], "author": "; ".join(_names(msg.get("author") or msg.get("editor") or [])),
                   "type": msg.get("type"), "year": _year(msg.get("issued") or msg.get("published")),
                   "contributor_role": "author" if msg.get("author") else "editor", "provider_id": doi(key)}
            if requested and requested not in {declared, returned}:
                # Preserve the lookup key as a separate assertion when both
                # the wrapper and response silently name a different DOI.
                row["requested_doi"] = key
            observations.append(observation(row, document, "/snapshots/" + str(key), "crossref_snapshot",
                provider="crossref", provider_metadata=msg,
                provenance={"message_sha256": snapshot["message_sha256"],
                            "response_sha256": snapshot.get("response_sha256"),
                            "metadata_source": safe_url(snapshot.get("metadata_source")),
                            "retrieved_at": snapshot.get("retrieved_at"), "message_integrity_checked": True,
                            "identifier_binding_conflict": identifier_conflict,
                            "identifier_binding_complete": bool(identifier_complete)}))
    for document in primary:
        value = document.data
        extraction = {key: value.get(key) for key in ("verified_metadata", "locator", "metadata_excerpts")}
        if value.get("schema") != "keum.bibliography.primary-author-evidence.v1" or digest(extraction) != value.get("extraction_sha256"):
            errors.append({"document": document.label, "reason": "primary_extraction_digest_mismatch"})
            continue
        meta = value["verified_metadata"]
        row = {"doi": meta.get("doi"), "url": value.get("primary_url"), "title": meta.get("title"),
               "author": "; ".join(meta.get("authors") or []), "year": meta.get("year")}
        observations.append(observation(row, document, "/verified_metadata", "primary_metadata_extraction",
            provider="publisher_primary", provenance={"raw_source_sha256": value.get("raw_source_sha256"),
                "extraction_sha256": value["extraction_sha256"], "locator": value.get("locator"),
                "raw_source_revalidated": False, "verification_scope": "pinned metadata extraction only"}))
    for document in corrections:
        value = document.data
        if value.get("schema") != "keum.bibliography.existing-record-correction.v1":
            errors.append({"document": document.label, "reason": "unsupported_correction_schema"})
            continue
        after = value.get("after", {})
        subject = "doi:" + doi(after.get("doi")) if doi(after.get("doi")) else None
        for part in ("before", "after"):
            row = {k: v for k, v in value.get(part, {}).items() if k not in {"review", "scope"}}
            observations.append(observation(row, document, "/" + part, "historical_correction_" + part,
                subject=subject, reference_id=value.get("reference_id"),
                provenance={"identity_assignment": "explicit existing-record correction ledger; not inferred by title"}))
    for document in review_evidence:
        if document.data.get("schema") != EVIDENCE_SCHEMA or not isinstance(document.data.get("records"), list):
            errors.append({"document": document.label, "reason": "unsupported_primary_review_schema"})
            continue
        seen = set()
        for index, entry in enumerate(document.data["records"]):
            try:
                if entry.get("evidence_id") in seen or not entry.get("evidence_id"):
                    raise ValueError("duplicate_or_missing_primary_evidence_id")
                seen.add(entry["evidence_id"])
                validation = verify_review_evidence(entry, root, evidence_mode)
            except (ValueError, OSError, KeyError, TypeError) as exc:
                reason = str(exc) if isinstance(exc, ValueError) and re.fullmatch(r"[a-z_]+", str(exc)) else type(exc).__name__
                errors.append({"document": document.label, "record": entry.get("evidence_id"), "reason": reason})
                continue
            row = {"doi": entry["doi"], "title": entry["title"], "url": entry["source_url"], "provider_id": entry["evidence_id"]}
            obs = observation(row, document, f"/records/{index}", "reviewed_publisher_metadata",
                provider="publisher_primary", provenance={"raw_source_sha256": entry.get("raw_source_sha256"),
                    "extraction_sha256": entry["extraction_sha256"], "reviewer": entry["reviewer"],
                    "reviewed_at": entry["reviewed_at"], **validation})
            for field in {claim["field"] for claim in entry["assertions"]}:
                obs["fields"][field] = [{key: value for key, value in claim.items() if key != "field"} | {"state": "known"}
                                        for claim in entry["assertions"] if claim["field"] == field]
            obs["record_sha256"] = entry["extraction_sha256"]
            obs["observation_id"] = "observation-" + digest({"subject": obs["subject"], "kind": obs["kind"],
                "provider_id": obs["provider_id"], "fields": obs["fields"], "record_sha256": obs["record_sha256"]})
            observations.append(obs)
    # A repeated snapshot does not constitute a second independent observation.
    merged = {}
    for item in observations:
        key = item["observation_id"]
        if key not in merged:
            merged[key] = item
        else:
            for field in ("candidate_ids", "reference_ids", "provenance"):
                merged[key][field] = sorted({digest(x): x for x in merged[key][field] + item[field]}.values(), key=lambda x: digest(x))
    return sorted(merged.values(), key=lambda x: x["observation_id"]), errors, legacy


def _normal_value(field, item):
    value = item["value"]
    if field == "doi":
        return doi(value)
    if field == "author":
        def name(n):
            n = str(n)
            parts = n.split(",")
            if len(parts) == 2 and all(p.strip() for p in parts) and normalize(parts[1]) not in {"jr", "sr", "ii", "iii", "iv"}:
                n = parts[1] + " " + parts[0]
            return normalize(n)
        return [name(n) for n in value] if isinstance(value, list) else [name(value)]
    if field == "type":
        return type_label(value)
    return normalize(value)


def _author_alias(a, b):
    if len(a) != len(b):
        return False
    for left, right in zip(a, b):
        # These are review hints, never identity normalization. In particular,
        # retain both raw spellings and the unresolved possible_variant status.
        left, right = ["".join(c for c in unicodedata.normalize("NFKD", n) if not unicodedata.combining(c)).translate(
            str.maketrans({"ł": "l", "ø": "o", "đ": "d", "ð": "d"})) for n in (left, right)]
        x, y = left.split(), right.split()
        if not x or not y:
            return False
        surnames = [re.sub(r"(?:skii|skiy|sky)$", "ski", n[-1]) for n in (x, y)]
        if surnames[0] != surnames[1] or x[0][0] != y[0][0]:
            return False
        # Initial/full-name spelling may suggest identity, never establish it.
        for xx, yy in zip(x[:-1], y[:-1]):
            if xx != yy and not (xx[0] == yy[0] and (len(xx) == 1 or len(yy) == 1)):
                return False
    return True


def classify(field, values):
    active = [v for v in values if v["state"] == "known"]
    distinct = {digest(v["normalized"]): v["normalized"] for v in active}
    if any(v["state"] == "invalid" for v in values):
        return "invalid_value", "error", "Invalid identifier syntax is distinct from an absent identifier."
    # Roles are part of the assertion even when the displayed names agree.
    # A person can legitimately hold both roles, so this is a review cue and
    # never an automatic claim that either source is wrong.
    if field == "author" and len({v["qualifier"] for v in active}) > 1:
        return "possible_variant", "warning", "Contributor roles differ; authors and editors cannot be silently interchanged, even when the names agree."
    if len(distinct) < 2:
        return None
    normalized_values = list(distinct.values())
    if field == "doi":
        return "conflict", "critical", "Different DOI assertions within one record require explicit identity review; no identifiers are merged."
    if field == "title":
        by_deposit = defaultdict(list)
        for value in active:
            by_deposit[value["observation_id"]].append(value)
        for deposited in by_deposit.values():
            alternatives = {normalize(t) for v in deposited for t in v.get("declared_title_set", [])}
            if alternatives:
                alternatives.update(v["normalized"] for v in deposited if v.get("qualifier") in {
                    "deposited_main_title", "deposited_title_alternative", "deposited_title_with_subtitle"})
                if set(normalized_values) <= alternatives:
                    return "documented_variant", "info", "One deposit explicitly supplies the title alternatives and subtitle form. Their coexistence is retained without choosing or concatenating a canonical title."
        declared_sets = [{normalize(t) for t in v.get("declared_title_set", [])} for v in active if v.get("declared_title_set")]
        if any(set(normalized_values) <= alternatives for alternatives in declared_sets):
            return "documented_variant", "info", "The provider explicitly deposits multiple title alternatives. They are retained separately, not concatenated into a new title."
        declared = {normalize(v.get("main_title")): v["normalized"] for v in active if v.get("main_title")}
        valid = set(declared) | set(declared.values())
        if declared and set(normalized_values) <= valid and len(set(declared)) == 1:
            return "documented_variant", "info", "A deposited main title and explicitly deposited subtitle explain these title forms."
        raw = [str(v["value"]) for v in active]
        mains = {normalize(re.split(r"\s*[:：]\s*", value, maxsplit=1)[0]) for value in raw}
        if len(mains) == 1:
            return "possible_variant", "warning", "A title/subtitle resemblance is only a possible alias without a shared explicit subtitle deposit."
        if any("<" in t for t in raw) and len({t.replace(" ", "") for t in normalized_values}) == 1:
            return "documented_variant", "info", "The raw title forms differ only in markup/text whitespace after character comparison; neither is selected as canonical."
        return "conflict", "error", "The title assertions disagree beyond normalization and documented subtitle forms."
    if field == "author":
        if all(_author_alias(a, b) for a, b in combinations(normalized_values, 2)):
            return "possible_variant", "warning", "Initials, fuller names, diacritics or limited transliteration forms may refer to the same contributors; identity remains unreviewed."
        split_values = [[part for name in names for part in re.split(r"\s+and\s+", name)] for names in normalized_values]
        if split_values != normalized_values and all(_author_alias(a, b) for a, b in combinations(split_values, 2)):
            return "possible_variant", "warning", "An explicit 'and' in a display contributor string may explain the list-length difference. Parsing and contributor identity still require review; raw strings are retained."
        if len({v["observation_id"] for v in active}) == 1 and len({len(v) for v in normalized_values}) == 1:
            return "possible_variant", "warning", "One provider maps display names to different raw contributor strings. This may be formatting, transliteration or an incorrect mapping and requires review."
        return "conflict", "error", "Contributor names, order or number disagree; corporate names are retained as asserted."
    if field == "year":
        by_observation = defaultdict(lambda: defaultdict(set))
        explicit_roles = defaultdict(set)
        for value in active:
            by_observation[value["observation_id"]][value["qualifier"]].add(value["normalized"])
            if value["qualifier"] in {"published-print", "published-online", "copyright_year", "original_edition_year"}:
                explicit_roles[value["qualifier"]].add(value["normalized"])
        if any(len(years) > 1 for years in explicit_roles.values()):
            return "conflict", "error", "Explicit date-role assertions disagree for the same publication role. A print/online pair elsewhere cannot explain contradictory assignments to that role."
        for roles in by_observation.values():
            if roles["published-print"] and roles["published-online"] and set(normalized_values) <= roles["published-print"] | roles["published-online"]:
                return "documented_variant", "info", "Explicit print and online date roles in one deposit explain all observed years; no publication year is selected."
        if all(v.get("edition_context") for v in active) and all(
                set(a["edition_context"]).isdisjoint(b["edition_context"])
                for a, b in combinations(active, 2) if a["normalized"] != b["normalized"]):
            return "possible_variant", "warning", "Different explicit editions may explain the publication years. Edition identity still requires review and records are not merged."
        return "conflict", "error", "Publication years disagree without sufficient explicit print/online date-role evidence."
    if field == "type":
        kinds = set(normalized_values)
        # Format labels and content subtypes are different levels of detail.
        # This establishes vocabulary compatibility, not the truth of a
        # particular subtype, author role, peer-review status or work identity.
        article_general = {"article", "journal article"}
        article_subtypes = {"review", "review article", "book review", "editorial", "erratum", "retraction"}
        specific = kinds - article_general
        if kinds & article_general and len(specific) == 1 and specific <= article_subtypes:
            return "documented_variant", "info", "A general article-format label and one narrower content subtype are compatible. No subtype, author identity, peer-review status or scientific claim is certified by this vocabulary comparison."
        if kinds <= {"book", "edited book"}:
            return "documented_variant", "info", "An edited book is a narrower book format. Contributor roles are audited separately; this type comparison does not certify editorship or merge editions."
        if kinds <= {"article", "journal article"} or kinds <= {"book", "monograph", "textbook", "reference book"} or kinds <= {"chapter", "book chapter", "book part", "reference entry"} or kinds <= {"thesis", "dissertation"}:
            return "documented_variant", "info", "These type labels use different levels of publication-format detail; this does not establish work identity."
        if kinds <= {"article", "journal article", "proceedings article", "review", "review article", "book review"}:
            return "possible_variant", "warning", "A review subtype and a general journal-article label need content/type review; review does not itself mean a book review."
        if kinds <= {"book", "monograph", "edited book", "reference book", "textbook"}:
            return "possible_variant", "warning", "Book subtype or edited-work roles differ and require an edition/contributor review."
        return "conflict", "error", "Publication formats disagree; a review, chapter and whole book are not interchangeable."
    return "possible_variant", "warning", "Explicit edition labels differ. An edition or manifestation review is required; records are not merged."


def _field_values(observations, field):
    values = []
    for obs in observations:
        for item in obs["fields"][field]:
            entry = {**item, "normalized": _normal_value(field, item),
                           "observation_id": obs["observation_id"], "source_kind": obs["kind"],
                           "provider": obs["provider"], "source_url": obs["source_url"],
                           "source_identity": obs["source_identity"],
                           "record_sha256": obs["record_sha256"]}
            if field == "year":
                editions = sorted({normalize(v["value"]) for v in obs["fields"]["edition"] if v["state"] == "known"})
                if editions:
                    entry["edition_context"] = editions
            values.append(entry)
    return sorted(values, key=lambda x: digest(x))


def field_assertions(values):
    """Only this field's source-specific assertions can invalidate its decision.

    Observation IDs, provider-response housekeeping, another field's changes,
    input order, run timestamps and whole-discovery hashes are deliberately not
    part of this digest. Exact reviewed proof files remain separately hash-bound.
    """
    relevant = [value for value in values if value["state"] in {"known", "invalid"}]
    items = [{key: value.get(key) for key in ("source_kind", "provider", "source_identity",
              "normalized", "qualifier", "state")} for value in relevant]
    for item, value in zip(items, relevant):
        if value.get("main_title"):
            item["main_title"] = normalize(value["main_title"])
        if value.get("declared_title_set"):
            item["declared_title_set"] = sorted(normalize(t) for t in value["declared_title_set"])
        if value.get("edition_context"):
            item["edition_context"] = value["edition_context"]
        if value.get("identity_context"):
            item["identity_context"] = value["identity_context"]
    return sorted({digest(item): item for item in items}.values(), key=digest)


def field_evidence_digest(values):
    return digest(field_assertions(values))


def _finding(subject, field, classification, severity, rationale, values):
    return {"conflict_id": "metadata-conflict-" + digest({"subject": subject, "field": field}),
            "subject": subject, "field": field, "classification": classification, "severity": severity,
            "status": "documented_variant" if classification == "documented_variant" else "unresolved",
            "rationale": rationale, "observed_values": values,
            "evidence_sha256": field_evidence_digest(values), "selected_value": None}


def audit_observations(observations):
    groups = defaultdict(list)
    for item in observations:
        groups[item["subject"]].append(item)
    findings, incomplete, duplicate_signatures = [], [], defaultdict(set)
    for subject, rows in sorted(groups.items()):
        for field in FIELDS:
            values = _field_values(rows, field)
            issue = classify(field, values)
            if issue:
                findings.append(_finding(subject, field, *issue, values))
        for obs in rows:
            missing = [field for field in FIELDS if not any(v["state"] == "known" for v in obs["fields"][field])]
            partial = [field for field in FIELDS if any(v["state"] == "partial" for v in obs["fields"][field])]
            if missing or partial:
                incomplete.append({"observation_id": obs["observation_id"], "subject": subject,
                                   "unknown_fields": missing, "partial_fields": partial,
                                   "status": "unknown_or_partial", "severity": "info",
                                   "rationale": "Missing, partial or unclassified values are not contradictory assertions; optional edition fields are included for transparency."})
            if subject.startswith("doi:"):
                titles = [normalize(v["value"]) for v in obs["fields"]["title"] if v["state"] == "known"]
                authors = [tuple(_normal_value("author", v)) for v in obs["fields"]["author"] if v["state"] == "known"]
                for title in titles:
                    for author in authors:
                        duplicate_signatures[(title, author)].add(subject)
    pairs = set()
    for subjects in duplicate_signatures.values():
        pairs.update(combinations(sorted(subjects), 2))
    for left, right in sorted(pairs):
        subject = "distinct-doi-pair:" + digest([left, right])
        values = _field_values(groups[left] + groups[right], "doi")
        pair_observations = {o["observation_id"]: o for o in groups[left] + groups[right]}
        for value in values:
            obs = pair_observations[value["observation_id"]]
            value["identity_context"] = {field: sorted({digest(_normal_value(field, item)): _normal_value(field, item)
                for item in obs["fields"][field] if item["state"] == "known"}.values(), key=digest)
                for field in ("title", "author", "type", "year", "edition")}
        finding = _finding(subject, "doi", "identity_review", "warning",
            "The same title/author signature occurs under different DOI. This is a review cue for editions, chapters, reviews or independent works, never a merge instruction.", values)
        finding["subjects"] = [left, right]
        findings.append(finding)
    return sorted(findings, key=lambda x: x["conflict_id"]), sorted(incomplete, key=lambda x: x["observation_id"])


def _repo_path(value, root):
    if not isinstance(value, str) or not value:
        raise ValueError("Evidence path is missing")
    path = (root / value).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("Evidence path is outside the repository")
    return path


def verify_resolution(decision, finding, root=ROOT, evidence_mode="raw_source"):
    """Recheck exact reviewed evidence; failures reopen rather than hide a finding."""
    reviewed = decision.get("reviewed_field_assertions")
    if reviewed is None:
        if decision.get("evidence_sha256") != finding["evidence_sha256"]:
            raise ValueError("field_observations_changed")
    else:
        if not isinstance(reviewed, list) or digest(reviewed) != decision.get("evidence_sha256"):
            raise ValueError("reviewed_field_assertions_digest_mismatch")
        # A query may return fewer already-reviewed observations on a later run.
        # Absence is not a contrary assertion. New/changed known values reopen
        # the finding; the actual approved proof files remain mandatory below.
        if not {digest(v) for v in field_assertions(finding["observed_values"])} <= {digest(v) for v in reviewed}:
            raise ValueError("field_observations_changed")
    for key in ("reviewer", "reviewed_at", "rationale"):
        if not isinstance(decision.get(key), str) or not decision[key].strip():
            raise ValueError("missing_resolution_provenance")
    datetime.fromisoformat(decision["reviewed_at"].replace("Z", "+00:00"))
    bindings = decision.get("required_bindings")
    if not isinstance(bindings, list) or not bindings:
        raise ValueError("resolution_has_no_hashed_evidence")
    checked = {}
    for binding in bindings:
        path = _repo_path(binding.get("path"), root)
        raw = path.read_bytes()
        if binding.get("decompressed"):
            raw = gzip.decompress(raw)
        expected = binding.get("sha256")
        if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected) or hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError("resolution_evidence_hash_mismatch")
        checked[binding["path"]] = raw
    verification = decision.get("verification", {})
    kind = verification.get("type")
    if kind == "doi_resolver_alias":
        evidence_path = verification.get("evidence")
        initial_path = verification.get("initial_check")
        if evidence_path not in checked or initial_path not in checked:
            raise ValueError("doi_alias_evidence_not_hash_bound")
        evidence = json.loads(checked[evidence_path])
        proof = verify_alias(evidence, root, evidence_mode)
        historical = json.loads(checked[initial_path])
        pinned = verify_alias(evidence, root, "pinned_metadata_extraction")
        if (historical.get("mode") != "raw_source" or historical.get("raw_source_revalidated") is not True):
            raise ValueError("doi_alias_initial_check_must_revalidate_bytes")
        historical.update(mode="pinned_metadata_extraction", raw_source_revalidated=False)
        if historical != pinned:
            raise ValueError("doi_alias_initial_check_mismatch")
        identifiers = {proof["alias_doi"], proof["canonical_doi"]}
        observed = {doi(value["value"]) for value in finding["observed_values"] if value["state"] == "known"}
        if (finding["field"] != "doi" or finding["classification"] != "conflict"
                or not finding["subject"].startswith("record-with-conflicting-doi:")
                or observed != identifiers or decision.get("selected_value") != proof["canonical_doi"]):
            raise ValueError("doi_alias_finding_or_selected_value_mismatch")
        return proof
    if kind == "primary_author_proof":
        if finding["field"] != "author":
            raise ValueError("author_proof_cannot_resolve_other_fields")
        manifest_path = verification.get("manifest")
        if manifest_path not in checked:
            raise ValueError("primary_manifest_not_hash_bound")
        manifest = json.loads(checked[manifest_path])
        snapshot_path = manifest["snapshot"]["path"]
        raw = checked.get(snapshot_path)
        if raw is None:
            raise ValueError("primary_discovery_not_hash_bound")
        candidates, reviews, _ = bound_candidates(raw, manifest, REVIEW_SCHEMA, "reviews")
        review = next(r for r in reviews if r["candidate_id"] == verification.get("candidate_id"))
        if review.get("status") != "approved":
            raise ValueError("primary_review_not_approved")
        metadata_path = manifest["metadata_snapshot"]["path"]
        metadata_raw = checked.get(metadata_path)
        if metadata_raw is None or hashlib.sha256(metadata_raw).hexdigest() != manifest["metadata_snapshot"]["sha256"]:
            raise ValueError("primary_crossref_not_hash_bound")
        snapshots = json.loads(metadata_raw)
        snapshots = snapshots.get("snapshots", snapshots)
        identifier = doi(review["expected_doi"])
        proof_binding = review["primary_author_evidence"]
        proof_raw = checked.get(proof_binding["snapshot_path"])
        if proof_raw is None:
            raise ValueError("primary_extraction_not_hash_bound")
        proof = verify_primary_author(candidates[review["candidate_id"]], review, snapshots[identifier],
            {proof_binding["snapshot_sha256"]: proof_raw}, None, "pinned_metadata_extraction")
        if finding["subject"] != "doi:" + identifier or decision.get("selected_value") != proof["corrected_author"]:
            raise ValueError("resolution_value_disagrees_with_primary_author_proof")
        return {"type": kind, "raw_source_revalidated": False,
                "scope": "Replayed hash-bound, already approved author-only metadata proof", **proof}
    if kind == "existing_record_correction":
        correction_path = verification.get("correction")
        if correction_path not in checked:
            raise ValueError("correction_not_hash_bound")
        correction = json.loads(checked[correction_path])
        after = correction["after"]
        path = after["review"]["metadata_snapshot"]
        raw = checked.get(path)
        if raw is None or hashlib.sha256(raw).hexdigest() != after["review"]["metadata_snapshot_sha256"]:
            raise ValueError("correction_crossref_not_hash_bound")
        snapshots = json.loads(raw)
        snapshots = snapshots.get("snapshots", snapshots)
        identifier = doi(after.get("doi"))
        if correction.get("reference_id") != verification.get("reference_id") or finding["subject"] != "doi:" + str(identifier):
            raise ValueError("correction_identity_mismatch")
        if metadata_check(after, snapshots[identifier])["status"] != "metadata_verified":
            raise ValueError("corrected_metadata_not_verified")
        if decision.get("selected_value") != after.get(finding["field"]):
            raise ValueError("correction_does_not_support_selected_value")
        if correction.get("page_reviews_added") != 0 or correction.get("scientific_claims_approved") != 0:
            raise ValueError("metadata_correction_cannot_promote_claims")
        return {"type": kind, "raw_source_revalidated": False,
                "scope": "Existing-record correction and exact deposited Crossref metadata replayed"}
    if kind == "explicit_editorial_review":
        support = decision.get("supporting_field_assertions", [])
        current = field_assertions(finding["observed_values"])
        support_keys = {digest(v) for v in support}
        if not support or not support_keys <= {digest(v) for v in current}:
            raise ValueError("editorial_review_lacks_observed_support")
        selected = decision.get("selected_value")
        if not any(v["value"] == selected and {digest(x) for x in field_assertions([v])} & support_keys for v in finding["observed_values"]):
            raise ValueError("editorial_value_not_present_in_supporting_observation")
        return {"type": kind, "raw_source_revalidated": False,
                "scope": "Hashes and explicit editorial decision verified; no provider selected automatically"}
    if kind == "publisher_metadata_review":
        evidence_path = verification.get("evidence")
        if evidence_path not in checked:
            raise ValueError("publisher_review_evidence_not_hash_bound")
        evidence = json.loads(checked[evidence_path])
        if evidence.get("schema") != EVIDENCE_SCHEMA:
            raise ValueError("publisher_review_evidence_schema_invalid")
        ids = verification.get("evidence_ids")
        if not isinstance(ids, list) or not ids or len(ids) != len(set(ids)):
            raise ValueError("publisher_review_evidence_ids_invalid")
        records = [entry for entry in evidence.get("records", []) if entry.get("evidence_id") in ids]
        if len(records) != len(ids):
            raise ValueError("publisher_review_evidence_record_missing")
        validations = [verify_review_evidence(entry, root, evidence_mode) for entry in records]
        outcome = verification.get("outcome")
        if outcome == "distinct_editions":
            subjects = {"doi:" + doi(entry["doi"]) for entry in records}
            editions = [{normalize(claim["value"]) for claim in entry["assertions"] if claim["field"] == "edition"} for entry in records]
            if (finding["classification"] != "identity_review" or finding["field"] != "doi"
                    or subjects != set(finding.get("subjects", [])) or len(subjects) != 2 or len(records) != 2
                    or not all(editions) or not editions[0].isdisjoint(editions[1]) or decision.get("selected_value") is not None):
                raise ValueError("publisher_distinct_edition_resolution_invalid")
            return {"type": kind, "outcome": outcome, "raw_source_revalidated": all(v["raw_source_revalidated"] for v in validations),
                    "evidence_ids": ids, "evidence_validation": validations, "merge_permitted": False,
                    "scope": "Two explicitly reviewed publisher editions remain separate DOI records; no work-count inference"}
        if finding["subject"] != "doi:" + doi(records[0]["doi"]) or len({doi(entry["doi"]) for entry in records}) != 1:
            raise ValueError("publisher_review_identity_mismatch")
        field = finding["field"]
        claims = [claim for entry in records for claim in entry["assertions"] if claim["field"] == field]
        if not claims:
            raise ValueError("publisher_review_field_not_supported")
        bound_date_roles = []
        date_bindings = verification.get("bound_crossref_dates", [])
        if not isinstance(date_bindings, list) or not all(isinstance(value, dict) for value in date_bindings):
            raise ValueError("crossref_date_bindings_invalid")
        for date_binding in date_bindings:
            if field != "year" or outcome != "documented_date_roles":
                raise ValueError("crossref_date_binding_cannot_resolve_other_fields")
            path = date_binding.get("path")
            if path not in checked:
                raise ValueError("crossref_date_snapshot_not_hash_bound")
            snapshots = json.loads(checked[path]); snapshots = snapshots.get("snapshots", snapshots)
            identifier = doi(records[0]["doi"])
            snapshot = snapshots.get(identifier, {})
            message = snapshot.get("message", {})
            if (snapshot.get("_error") or snapshot.get("error") or doi(snapshot.get("doi")) != identifier
                    or doi(message.get("DOI")) != identifier or snapshot.get("message_sha256") != message_digest(message)
                    or date_binding.get("message_sha256") != message_digest(message)
                    or snapshot.get("metadata_source") != "https://api.crossref.org/works/" + identifier
                    or not re.fullmatch(r"[0-9a-f]{64}", str(snapshot.get("response_sha256")))):
                raise ValueError("crossref_date_snapshot_identity_or_digest_invalid")
            if not any(normalize(title) == normalize(records[0]["title"]) for title in message.get("title", [])):
                raise ValueError("crossref_date_snapshot_title_mismatch")
            role = date_binding.get("role")
            year = _year(message.get(role))
            if role not in {"published-print", "published-online"} or type(year) is not int or not 1000 <= year <= 9999 or year != date_binding.get("year"):
                raise ValueError("crossref_explicit_date_role_mismatch")
            claims.append({"field": "year", "value": year, "qualifier": role})
            bound_date_roles.append({"path": path, "doi": identifier, "message_sha256": message_digest(message), "role": role, "year": year})
        selected = decision.get("selected_value")
        if outcome == "selected_metadata_value":
            if not any(_normal_value(field, {"value": selected}) == _normal_value(field, claim) for claim in claims):
                raise ValueError("publisher_review_selected_value_not_supported")
        elif outcome == "documented_date_roles":
            if field != "year" or selected is not None or len({claim["qualifier"] for claim in claims}) < 2:
                raise ValueError("publisher_date_role_resolution_invalid")
            supported = {_normal_value(field, claim) for claim in claims}
            current = {v["normalized"] for v in finding["observed_values"] if v["state"] == "known"}
            if not current <= supported:
                raise ValueError("publisher_date_roles_do_not_explain_all_years")
            role_support = defaultdict(set)
            for claim in claims:
                role_support[claim["qualifier"]].add(_normal_value(field, claim))
            explicit = {"published-print", "published-online", "copyright_year", "original_edition_year"}
            if any(v["qualifier"] in explicit and v["normalized"] not in role_support[v["qualifier"]]
                   for v in finding["observed_values"] if v["state"] == "known"):
                raise ValueError("publisher_date_roles_conflict_with_explicit_assertions")
        else:
            raise ValueError("publisher_review_outcome_invalid")
        return {"type": kind, "outcome": outcome, "raw_source_revalidated": all(v["raw_source_revalidated"] for v in validations),
                "evidence_ids": ids, "evidence_validation": validations,
                "bound_crossref_date_roles": bound_date_roles,
                "scope": "Explicit source-specific bibliographic review; publisher excerpts are replayed, no author authority or scientific/page promotion"}
    raise ValueError("unsupported_resolution_verification")


def validated_withdrawals(document):
    """Validate explicit editorial revocations against the original decisions.

    A withdrawal keeps the historical decision and its exact field-evidence
    binding. It is not a fallback for failed verification and cannot resolve a
    finding. Replacing a revoked decision requires an explicit ledger change.
    """
    entries = document.get("withdrawals", [])
    if not isinstance(entries, list):
        raise ValueError("resolution_withdrawals_malformed")
    decisions = document["decisions"]
    by_id = {d.get("conflict_id"): d for d in decisions if isinstance(d, dict)}
    if len(by_id) != len(decisions):
        raise ValueError("duplicate_or_malformed_resolution_decision")
    targets, ids, result = set(), set(), []
    for withdrawal in entries:
        if not isinstance(withdrawal, dict):
            raise ValueError("resolution_withdrawal_malformed")
        for key in ("withdrawal_id", "conflict_id", "resolution_id", "subject", "field",
                    "reviewer", "reviewed_at", "rationale"):
            if not isinstance(withdrawal.get(key), str) or not withdrawal[key].strip():
                raise ValueError("resolution_withdrawal_provenance_missing")
        cid, wid = withdrawal["conflict_id"], withdrawal["withdrawal_id"]
        if cid in targets or wid in ids:
            raise ValueError("duplicate_resolution_withdrawal")
        targets.add(cid); ids.add(wid)
        decision = by_id.get(cid)
        if decision is None:
            raise ValueError("resolution_withdrawal_target_missing")
        if (withdrawal["resolution_id"] != decision.get("resolution_id")
                or withdrawal.get("decision_sha256") != digest(decision)
                or withdrawal.get("field_evidence_sha256") != decision.get("evidence_sha256")):
            raise ValueError("resolution_withdrawal_target_digest_mismatch")
        if (withdrawal["field"] not in FIELDS or cid != "metadata-conflict-" + digest({
                "subject": withdrawal["subject"], "field": withdrawal["field"]})):
            raise ValueError("resolution_withdrawal_field_binding_mismatch")
        datetime.fromisoformat(withdrawal["reviewed_at"].replace("Z", "+00:00"))
        result.append(withdrawal)
    return sorted(result, key=lambda x: x["withdrawal_id"])


def apply_resolutions(findings, document=None, root=ROOT, evidence_mode="raw_source"):
    if document is None:
        return findings, []
    if document.get("schema") != RESOLUTION_SCHEMA or not isinstance(document.get("decisions"), list):
        raise ValueError("Unsupported conflict resolution registry")
    withdrawals = {w["conflict_id"]: w for w in validated_withdrawals(document)}
    by_id = {f["conflict_id"]: f for f in findings}
    seen, audit = set(), []
    for decision in document["decisions"]:
        cid = decision.get("conflict_id")
        if cid in seen:
            raise ValueError("Duplicate conflict resolution")
        seen.add(cid)
        finding = by_id.get(cid)
        if not finding:
            audit.append({"conflict_id": cid, "status": "not_observed_in_this_input",
                          "reason": "No applicable finding; this is not counted as resolved",
                          **({"withdrawal": withdrawals[cid]} if cid in withdrawals else {})})
            continue
        if cid in withdrawals:
            withdrawal = withdrawals[cid]
            if finding["subject"] != withdrawal["subject"] or finding["field"] != withdrawal["field"]:
                raise ValueError("resolution_withdrawal_finding_binding_mismatch")
            finding["status"] = "unresolved"
            finding["selected_value"] = None
            finding["resolution"] = {"resolution_id": decision.get("resolution_id"), "status": "withdrawn",
                                     "rationale": withdrawal["rationale"], "withdrawal": withdrawal}
            audit.append({"conflict_id": cid, "status": "withdrawn", "withdrawal": withdrawal})
            continue
        try:
            validation = verify_resolution(decision, finding, root, evidence_mode)
        except (ValueError, OSError, KeyError, TypeError, StopIteration, json.JSONDecodeError) as exc:
            reason = str(exc) if isinstance(exc, ValueError) and re.fullmatch(r"[a-z_]+", str(exc)) else type(exc).__name__
            finding["status"] = "resolution_stale"
            finding["resolution"] = {"resolution_id": decision.get("resolution_id"), "status": "stale",
                                     "reason": reason, "rationale": decision.get("rationale")}
            audit.append({"conflict_id": cid, "status": "stale", "reason": reason})
        else:
            finding["status"] = "resolved"
            finding["selected_value"] = decision.get("selected_value")
            finding["resolution"] = {"resolution_id": decision.get("resolution_id"), "status": "verified",
                "rationale": decision["rationale"], "reviewer": decision["reviewer"], "reviewed_at": decision["reviewed_at"],
                "validation": validation, "required_bindings": decision["required_bindings"]}
            audit.append({"conflict_id": cid, "status": "resolved"})
    return findings, audit


def build_audit(discovery=None, references=None, metadata=(), primary=(), corrections=(), resolutions=None, root=ROOT,
                review_evidence=(), evidence_mode="raw_source"):
    observations, errors, legacy = collect_observations(discovery, references, metadata, primary, corrections,
        review_evidence, root, evidence_mode)
    findings, incomplete = audit_observations(observations)
    findings, resolution_audit = apply_resolutions(findings, resolutions, root, evidence_mode)
    unresolved = [f for f in findings if f["status"] in {"unresolved", "resolution_stale"}]
    original_flag_review = []
    if discovery:
        candidate_subjects = defaultdict(set)
        for obs in observations:
            for cid in obs["candidate_ids"]:
                candidate_subjects[cid].add(obs["subject"])
        by_subject_field = {(f["subject"], f["field"]): f for f in findings}
        for candidate in discovery.data.get("candidates", []):
            flags = candidate.get("identity_conflicts", [])
            if not flags:
                continue
            relevant = [by_subject_field[(subject, field)] for subject in candidate_subjects[candidate["id"]]
                        for field in {"type" if flag.get("field") == "publication_kind" else flag.get("field") for flag in flags}
                        if (subject, field) in by_subject_field]
            pending = [f for f in relevant if f["status"] in {"unresolved", "resolution_stale"}]
            status = ("unresolved_contradiction" if any(f["classification"] in {"conflict", "invalid_value"} for f in pending)
                      else "variant_review_required" if pending
                      else "explicit_resolution_verified" if relevant and all(f["status"] == "resolved" for f in relevant)
                      else "documented_variants_only" if relevant
                      else "original_flag_not_reproduced_in_current_inputs")
            original_flag_review.append({"candidate_id": candidate["id"], "original_flags": flags,
                "status": status, "finding_ids": sorted(f["conflict_id"] for f in relevant)})
    inputs = [s for s in [discovery, references, *metadata, *primary, *corrections, *review_evidence] if s]
    return {"schema": SCHEMA, "policy": "Assertions are retained. No automatic provider preference, DOI merge, canonical edit, page attribution or scientific-claim approval.",
            "input_manifest": [{"document": s.label, "sha256": s.sha256, "schema": s.data.get("schema")} for s in inputs],
            "references_input": {"sha256": references.sha256, "record_count": len(references.data.get("records", []))} if references else None,
            "discovery_input": legacy,
            "summary": {"observation_records": len(observations), "subjects": len({o["subject"] for o in observations}),
                "findings": len(findings), "classifications": dict(sorted(Counter(f["classification"] for f in findings).items())),
                "statuses": dict(sorted(Counter(f["status"] for f in findings).items())),
                "unresolved_findings": len(unresolved),
                "unresolved_contradictions": sum(f["classification"] in {"conflict", "invalid_value"} for f in unresolved),
                "stale_resolutions": sum(x["status"] == "stale" for x in resolution_audit),
                "withdrawn_resolutions": sum(x["status"] == "withdrawn" for x in resolution_audit),
                "input_errors": len(errors), "observations_with_unknown_or_partial_fields": len(incomplete),
                "unknown_field_observations": dict(sorted(Counter(field for item in incomplete for field in item["unknown_fields"]).items())),
                "partial_field_observations": dict(sorted(Counter(field for item in incomplete for field in item["partial_fields"]).items())),
                "original_flagged_candidate_review": dict(sorted(Counter(r["status"] for r in original_flag_review).items())),
                "independent_work_count": None, "canonical_records_changed": 0, "claims_promoted": 0},
            "observations": observations, "findings": findings, "incomplete_observations": incomplete,
            "reviewed_primary_evidence": {"mode": evidence_mode, "source_files": len(review_evidence),
                "raw_source_revalidated": evidence_mode == "raw_source" and bool(review_evidence)},
            "input_errors": errors, "resolution_audit": resolution_audit,
            "resolution_withdrawals": validated_withdrawals(resolutions) if resolutions else [],
            "original_flagged_candidates": sorted(original_flag_review, key=lambda x: x["candidate_id"])}


def default_sources(root=ROOT):
    return {"metadata": sorted((root / "data").glob("bibliography_metadata_*.json*")),
            "primary": sorted((root / "data").glob("bibliography_primary_author_*.json")),
            "corrections": sorted((root / "data").glob("bibliography_nirenberg_correction_*.json"))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--discovery", type=Path)
    parser.add_argument("--references", type=Path, default=ROOT / "data/references.json")
    parser.add_argument("--metadata", type=Path, action="append")
    parser.add_argument("--primary-evidence", type=Path, action="append")
    parser.add_argument("--correction", type=Path, action="append")
    parser.add_argument("--review-evidence", type=Path, action="append", default=[])
    parser.add_argument("--evidence-mode", choices=("raw_source", "pinned_metadata_extraction"), default="raw_source")
    parser.add_argument("--additional-resolutions", type=Path, action="append", default=[])
    resolutions = parser.add_mutually_exclusive_group()
    resolutions.add_argument("--resolutions", type=Path, default=ROOT / "data/metadata_conflict_resolutions_2026-12-03.json")
    resolutions.add_argument("--no-resolutions", action="store_true", help="Deliberate diagnostic audit without applying editorial decisions")
    parser.add_argument("--output", type=Path, default=ROOT / "build/bibliography/metadata-conflicts.json")
    parser.add_argument("--fail-on-unresolved", action="store_true")
    parser.add_argument("--fail-on-stale-resolutions", action="store_true")
    args = parser.parse_args()
    if not args.no_resolutions and not args.resolutions.is_file():
        parser.error("The required resolution registry is missing; use --no-resolutions only for a deliberate diagnostic audit")
    if args.no_resolutions and args.fail_on_stale_resolutions:
        parser.error("A stale-resolution gate cannot disable the resolution registry")
    if args.no_resolutions and args.additional_resolutions:
        parser.error("Disabled resolutions cannot include additional resolution registries")
    if args.output.resolve().is_relative_to((ROOT / "data").resolve()):
        parser.error("The audit output cannot overwrite canonical data or resolution ledgers")
    defaults = default_sources()
    resolution_source = None if args.no_resolutions else load_source(args.resolutions)
    additional = [load_source(path) for path in args.additional_resolutions]
    registries = ([resolution_source] if resolution_source else []) + additional
    resolution_data = None
    if registries:
        if any(src.data.get("schema") != RESOLUTION_SCHEMA or not isinstance(src.data.get("decisions"), list) for src in registries):
            parser.error("Unsupported additional resolution registry")
        if any(not isinstance(src.data.get("withdrawals", []), list) for src in registries):
            parser.error("Unsupported resolution withdrawal registry")
        resolution_data = {"schema": RESOLUTION_SCHEMA, "decisions": [d for src in registries for d in src.data["decisions"]],
                           "withdrawals": [w for src in registries for w in src.data.get("withdrawals", [])]}
    report = build_audit(load_source(args.discovery) if args.discovery else None, load_source(args.references),
        [load_source(p) for p in (args.metadata if args.metadata is not None else defaults["metadata"])],
        [load_source(p) for p in (args.primary_evidence if args.primary_evidence is not None else defaults["primary"])],
        [load_source(p) for p in (args.correction if args.correction is not None else defaults["corrections"])],
        resolution_data, review_evidence=[load_source(path) for path in args.review_evidence], evidence_mode=args.evidence_mode)
    report["resolution_registry"] = ({"mode": "disabled_explicitly"} if args.no_resolutions else
        {"mode": "checked", "path": resolution_source.label, "sha256": resolution_source.sha256})
    report["additional_resolution_registries"] = [{"path": src.label, "sha256": src.sha256} for src in additional]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "discovery_input": report["discovery_input"], **report["summary"]}, ensure_ascii=False))
    if report["input_errors"] or args.fail_on_unresolved and report["summary"]["unresolved_findings"] or args.fail_on_stale_resolutions and report["summary"]["stale_resolutions"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
