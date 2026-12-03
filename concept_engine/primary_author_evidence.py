"""Narrow source-backed author corrections without altering Crossref messages.

New approvals require the actual source bytes. Historical decision replay is an
explicit separate mode using pinned metadata-only extractions, and reports that
it did not read or revalidate the publisher source again. Corporate authors are
never filtered globally; an exception is tied to one exact reviewed source.
"""
from __future__ import annotations

from datetime import datetime
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess
import tempfile

if __package__:
    from .bibliography_dedup import isbn13
    from .review_identity import candidate_doi, normalize, normalize_doi, require_https
else:
    from bibliography_dedup import isbn13
    from review_identity import candidate_doi, normalize, normalize_doi, require_https

SCHEMA = "keum.bibliography.primary-author-evidence.v1"
MODES = {"raw_source", "pinned_metadata_extraction"}


def canonical_digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":")).encode()).hexdigest()


def _hash(value, label):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("Invalid primary evidence " + label)
    return value


class _MetadataParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags = {}

    def handle_starttag(self, tag, attrs):
        if tag.lower() != "meta":
            return
        attrs = dict(attrs)
        name, value = attrs.get("name"), attrs.get("content")
        if isinstance(name, str) and isinstance(value, str):
            self.tags.setdefault(name.lower(), []).append(value)


def _compare_fields(found, expected):
    if normalize_doi(found.get("doi")) != normalize_doi(expected.get("doi")):
        raise ValueError("Primary source DOI mismatch")
    if normalize(found.get("title")) != normalize(expected.get("title")):
        raise ValueError("Primary source title mismatch")
    if str(found.get("year")) != str(expected.get("year")):
        raise ValueError("Primary source year mismatch")
    if [normalize(a) for a in found.get("authors", [])] != [normalize(a) for a in expected.get("authors", [])]:
        raise ValueError("Primary source author mismatch")


def _extract_html(document, source_bytes=None):
    locator = document["locator"]
    expected_names = {"title_name": "bepress_citation_title", "doi_name": "bepress_citation_doi",
                      "year_name": "bepress_citation_date", "author_name": "author",
                      "bibliographic_author_name": "bepress_citation_author",
                      "affiliation_name": "bepress_citation_author_institution"}
    if any(locator.get(k) != v for k, v in expected_names.items()):
        raise ValueError("Unsupported primary author metadata selectors")
    tags = locator.get("tags")
    if not isinstance(tags, list) or not tags:
        raise ValueError("Primary HTML metadata locators are required")
    if document.get("metadata_excerpts") != [tag.get("literal") for tag in tags]:
        raise ValueError("Primary HTML metadata excerpts disagree with locators")
    fragment_parser = _MetadataParser()
    for tag in tags:
        fragment = _MetadataParser()
        fragment.feed(tag["literal"])
        if fragment.tags != {tag["name"]: [tag["content"]]}:
            raise ValueError("Primary HTML metadata fragment disagrees with structured fields")
        if type(tag.get("line")) is not int or tag["line"] < 1:
            raise ValueError("Invalid primary HTML source line")
        fragment_parser.feed(tag["literal"])
    parser = fragment_parser
    if source_bytes is not None:
        text = source_bytes.decode(locator.get("encoding", "utf-8"))
        lines = text.splitlines()
        for tag in tags:
            if tag["line"] > len(lines) or lines[tag["line"] - 1].strip() != tag["literal"].strip():
                raise ValueError("Primary HTML locator does not match actual source bytes")
        parser = _MetadataParser()
        parser.feed(text)
    values = parser.tags
    for name in ("bepress_citation_title", "bepress_citation_doi", "bepress_citation_date"):
        if len(values.get(name, [])) != 1:
            raise ValueError("Primary HTML identity field is missing or ambiguous")
    authors = values.get("author", [])
    bibliographic = values.get("bepress_citation_author", [])
    # This explicit source format separates the author tags and institution tags.
    # An organization in an actual author tag is preserved, never discarded.
    converted = [" ".join(reversed(value.split(", ", 1))) if ", " in value else value for value in bibliographic]
    if not authors or [normalize(a) for a in converted] != [normalize(a) for a in authors]:
        raise ValueError("Primary HTML author fields disagree")
    if not values.get("bepress_citation_author_institution"):
        raise ValueError("The reviewed separate affiliation metadata is missing")
    return {"doi": values["bepress_citation_doi"][0], "title": values["bepress_citation_title"][0],
            "authors": authors, "year": values["bepress_citation_date"][0]}


def _extract_pdf(document, source_bytes=None):
    locator = document["locator"]
    if locator.get("pdf_page") != 1 or locator.get("visual_reviewed") is not True:
        raise ValueError("Primary PDF correction requires a reviewed first-page locator")
    fragments = locator.get("fragments", [])
    if document.get("metadata_excerpts") != [fragment.get("text") for fragment in fragments]:
        raise ValueError("Primary PDF metadata excerpts disagree with locators")
    by_field = {}
    for fragment in fragments:
        field = fragment.get("field")
        if field in by_field or field not in {"author", "author_affiliation", "title", "year", "doi"}:
            raise ValueError("Duplicate or unsupported primary PDF metadata field")
        start, end = fragment.get("line_start"), fragment.get("line_end")
        if type(start) is not int or type(end) is not int or not 1 <= start <= end:
            raise ValueError("Invalid primary PDF line locator")
        by_field[field] = fragment["text"]
    if set(by_field) != {"author", "author_affiliation", "title", "year", "doi"}:
        raise ValueError("Missing primary PDF metadata field")
    _hash(document.get("source_text_sha256"), "first-page extraction digest")
    if source_bytes is not None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source.pdf"
            path.write_bytes(source_bytes)
            result = subprocess.run(["pdftotext", "-f", "1", "-l", "1", "-layout", str(path), "-"],
                                    check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        if hashlib.sha256(result.stdout).hexdigest() != document["source_text_sha256"]:
            raise ValueError("Primary PDF first-page extraction digest mismatch")
        lines = result.stdout.decode("utf-8").splitlines()
        for fragment in fragments:
            actual = "\n".join(lines[fragment["line_start"] - 1:fragment["line_end"]])
            if actual != fragment["text"]:
                raise ValueError("Primary PDF locator does not match actual source bytes")
    dois = re.findall(r"10\.\d{4,9}/[^\s]+", by_field["doi"], flags=re.I)
    years = set(re.findall(r"\b(?:19|20)\d{2}\b", by_field["year"]))
    if len(dois) != 1 or len(years) != 1:
        raise ValueError("Primary PDF DOI/year are missing or ambiguous")
    return {"doi": dois[0], "title": by_field["title"], "authors": [by_field["author"]], "year": next(iter(years))}


def verify_primary_author(original, review, snapshot, evidence_bytes, source_bytes, mode):
    if mode not in MODES:
        raise ValueError("Unknown primary evidence mode")
    binding = review.get("primary_author_evidence")
    if not isinstance(binding, dict):
        raise ValueError("Explicit primary author correction binding required")
    evidence_hash = _hash(binding.get("snapshot_sha256"), "snapshot hash")
    raw_evidence = (evidence_bytes or {}).get(evidence_hash)
    if not isinstance(raw_evidence, bytes) or hashlib.sha256(raw_evidence).hexdigest() != evidence_hash:
        raise ValueError("Pinned primary metadata extraction is missing or changed")
    document = json.loads(raw_evidence)
    if document.get("schema") != SCHEMA or document.get("candidate_id") != review.get("candidate_id"):
        raise ValueError("Primary evidence schema or candidate identity mismatch")
    require_https(document.get("primary_url"))
    if binding.get("primary_url") != document["primary_url"] or binding.get("raw_source_sha256") != document.get("raw_source_sha256"):
        raise ValueError("Primary source URL or raw-source hash binding mismatch")
    raw_hash = _hash(document.get("raw_source_sha256"), "raw-source hash")
    if not isinstance(document.get("original_crossref_authors"), list) or not document["original_crossref_authors"] or \
            document["original_crossref_authors"] != snapshot.get("message", {}).get("author") or \
            binding.get("original_crossref_authors") != document["original_crossref_authors"]:
        raise ValueError("Original Crossref author array changed")
    if document.get("original_crossref_message_sha256") != snapshot.get("message_sha256") or \
            document.get("original_crossref_metadata_source") != snapshot.get("metadata_source"):
        raise ValueError("Primary author exception refers to another Crossref snapshot")
    if not document.get("reviewer") or not document.get("review_scope") or not binding.get("reason"):
        raise ValueError("Primary author correction lacks explicit review provenance")
    stamp = datetime.fromisoformat(document.get("retrieved_at", "").replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Primary source retrieval time requires a timezone")
    extraction = {key: document.get(key) for key in ("verified_metadata", "locator", "metadata_excerpts")}
    if canonical_digest(extraction) != document.get("extraction_sha256") or \
            binding.get("extraction_sha256") != document["extraction_sha256"]:
        raise ValueError("Primary metadata extraction hash mismatch")
    metadata = document.get("verified_metadata", {})
    if candidate_doi(original) != normalize_doi(metadata.get("doi")) or normalize(original.get("title")) != normalize(metadata.get("title")) or str(original.get("year")) != str(metadata.get("year")):
        raise ValueError("Primary source DOI/title/year disagrees with original candidate")
    authors = metadata.get("authors")
    if not isinstance(authors, list) or not authors or any(not isinstance(a, str) or not normalize(a) for a in authors):
        raise ValueError("Explicit primary author list required")
    corrected_author = "; ".join(authors)
    if binding.get("corrected_author") != corrected_author or document.get("corrected_author") != corrected_author:
        raise ValueError("Primary author correction disagrees with verified author list")
    if review.get("concept_ids") != document.get("concept_ids"):
        raise ValueError("Primary source review does not approve these thematic links")
    if document.get("full_text_reviewed") is not False or document.get("scientific_evidence_for_claim") is not False:
        raise ValueError("Author metadata exception cannot promote source text or scientific claims")
    raw_source = None
    if mode == "raw_source":
        raw_source = (source_bytes or {}).get(raw_hash)
        if not isinstance(raw_source, bytes) or hashlib.sha256(raw_source).hexdigest() != raw_hash or len(raw_source) != document.get("raw_source_bytes"):
            raise ValueError("Initial primary author review requires actual matching raw source bytes; replay must be explicitly selected")
    elif source_bytes:
        raise ValueError("Pinned extraction replay must not imply raw source revalidation")
    locator_type = document.get("locator", {}).get("type")
    if locator_type == "html_meta" and document.get("content_type", "").startswith("text/html"):
        found = _extract_html(document, raw_source)
    elif locator_type == "pdf_first_page" and document.get("content_type") == "application/pdf":
        found = _extract_pdf(document, raw_source)
    else:
        raise ValueError("Unsupported primary evidence content/locator type")
    _compare_fields(found, metadata)
    return {"candidate_id": review["candidate_id"], "mode": mode, "raw_source_revalidated": mode == "raw_source",
            "evidence_snapshot_sha256": evidence_hash, "raw_source_sha256": raw_hash,
            "extraction_sha256": document["extraction_sha256"], "corrected_author": corrected_author}


def validate_author_only_result(original, row, review, snapshot, proof):
    """The primary-author exception cannot authorize unrelated metadata edits.

    The ordinary importer accepts explicit publisher-backed rich corrections.
    This narrower path resolves only the author array, so all other supplied
    fields must still agree with the unchanged Crossref or primary binding.
    """
    if candidate_doi(row) != candidate_doi(original) or normalize(row.get("title")) != normalize(original.get("title")) or str(row.get("year")) != str(original.get("year")):
        raise ValueError("Primary author-only correction cannot change DOI/title/year")
    if normalize(row.get("author")) != normalize(proof["corrected_author"]):
        raise ValueError("Reviewed author disagrees with bound primary author evidence")
    message = snapshot["message"]
    expected = {"publisher": message.get("publisher"), "pages": message.get("page"),
                "volume": message.get("volume"), "issue": message.get("issue"),
                "article_number": message.get("article-number"), "publication_type": message.get("type"),
                "container_title": "; ".join(message.get("container-title") or [])}
    for field, value in expected.items():
        if field in row and (value is None or row[field] != value):
            raise ValueError("Primary author-only metadata disagrees with unchanged Crossref: " + field)
    allowed_urls = {original.get("url"), message.get("URL"), review["primary_author_evidence"]["primary_url"],
                    "https://doi.org/" + candidate_doi(original)}
    if row.get("url") not in allowed_urls:
        raise ValueError("Primary author-only URL lacks bound source provenance")
    if row.get("contributor_role", "author") != "author" or "editor" in row:
        raise ValueError("Primary author-only evidence cannot reclassify authors as editors")
    source_isbns = {isbn13(value) for value in (message.get("ISBN") or [])}
    for field in ("isbn", "isbns", "container_isbn"):
        if field not in row:
            continue
        values = [row[field]] if field == "isbn" else row[field]
        if not source_isbns or any(isbn13(value) not in source_isbns for value in values):
            raise ValueError("Primary author-only ISBN lacks bound Crossref provenance")
        if (field == "container_isbn") != (message.get("type") == "book-chapter"):
            raise ValueError("Primary author-only ISBN has the wrong publication role")
