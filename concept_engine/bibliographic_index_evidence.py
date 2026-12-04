"""Validate one preserved NLM PubMed XML record as bibliographic-index evidence.

Only fixed, semantically typed nodes are supported. This does not read the
publication, verify a publisher page, or resolve the identity of a person.
"""
from __future__ import annotations

from datetime import date, datetime
import hashlib
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit
import xml.etree.ElementTree as ET

if __package__:
    from .primary_author_evidence import canonical_digest
    from .review_identity import normalize, normalize_doi
else:
    from primary_author_evidence import canonical_digest
    from review_identity import normalize, normalize_doi


EXTRACTION_FIELDS = ("evidence_id", "doi", "title", "source_url", "source_representation",
                     "raw_source_sha256", "identity_locators", "assertions",
                     "source_authority", "pubmed_id", "pubmed_model")


def reviewed_index_extraction(entry):
    return {key: entry.get(key) for key in EXTRACTION_FIELDS}


def _require(condition, reason):
    if not condition:
        raise ValueError("pubmed_xml_" + reason)


def _one(parent, path):
    nodes = parent.findall(path)
    _require(len(nodes) == 1, "missing_or_ambiguous_typed_node")
    return nodes[0]


def _text(node):
    return " ".join("".join(node.itertext()).split())


def _extract(raw, entry):
    _require(len(raw) < 8 * 1024 * 1024, "record_too_large")
    # NLM's preserved endpoint response is UTF-8. Reject alternate encodings
    # before byte-level declaration checks; UTF-16 must not hide an entity
    # declaration behind interleaved NUL bytes.
    _require(b"\x00" not in raw, "utf8_required")
    try:
        raw.decode("utf-8-sig")
    except UnicodeError as exc:
        raise ValueError("pubmed_xml_utf8_required") from exc
    declared_encoding = re.search(br"<\?xml\b[^?]*\bencoding\s*=\s*['\"]([^'\"]+)['\"]", raw, re.I)
    _require(declared_encoding is None or declared_encoding[1].lower() in {b"utf-8", b"utf8"}, "utf8_required")
    # ElementTree does not retrieve the external DTD. Accept only the normal
    # NLM declaration, never an internal subset or an entity declaration.
    _require(not re.search(br"<!ENTITY\b", raw, re.I), "entity_declaration_prohibited")
    declarations = re.findall(br"<!DOCTYPE\b[^>]*>", raw, re.I)
    _require(raw.upper().count(b"<!DOCTYPE") == len(declarations) <= 1,
             "doctype_invalid")
    if declarations:
        _require(re.fullmatch(
            br'<!DOCTYPE\s+PubmedArticleSet\s+PUBLIC\s+"-//NLM//DTD PubMedArticle,[^"\[\]<>]+//EN"\s+'
            br'"https://dtd\.nlm\.nih\.gov/ncbi/pubmed/out/pubmed_\d{6}\.dtd"\s*>',
            declarations[0]) is not None, "doctype_invalid")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError("pubmed_xml_parse_failed") from exc
    _require(root.tag == "PubmedArticleSet" and len(root) == 1 and
             root[0].tag == "PubmedArticle" and len(root.findall(".//PubmedArticle")) == 1,
             "exactly_one_article_required")
    citation = _one(root[0], "MedlineCitation")
    pmid = _text(_one(citation, "PMID"))
    article = _one(citation, "Article")
    _require(pmid == entry["pubmed_id"], "pmid_mismatch")
    _require(article.get("PubModel") == entry["pubmed_model"], "publication_model_mismatch")
    doi_node = _one(root[0], "PubmedData/ArticleIdList/ArticleId[@IdType='doi']")
    identifier = _text(doi_node)
    _require(normalize_doi(identifier) == normalize_doi(entry["doi"]), "doi_mismatch")
    for locator in article.findall("ELocationID[@EIdType='doi']"):
        _require(locator.get("ValidYN", "Y") == "Y" and
                 normalize_doi(_text(locator)) == normalize_doi(identifier), "conflicting_doi_nodes")
    title = _text(_one(article, "ArticleTitle"))
    _require(normalize(title) == normalize(entry["title"]), "title_mismatch")
    values = {"pmid": [pmid], "doi": [identifier], "title": [title]}
    byline = _one(article, "AuthorList")
    _require(byline.get("CompleteYN") == "Y" and len(byline) > 0 and
             all(person.tag == "Author" and person.get("ValidYN", "Y") == "Y" for person in byline),
             "complete_ordered_author_list_required")
    names = []
    for person in byline:
        _require(not person.findall("CollectiveName"), "unsupported_collective_byline")
        family = _text(_one(person, "LastName"))
        given_nodes = person.findall("ForeName") or person.findall("Initials")
        _require(len(given_nodes) == 1 and _text(given_nodes[0]) and family,
                 "complete_literal_person_name_required")
        names.append(_text(given_nodes[0]) + " " + family)
    _require(len(set(normalize(name) for name in names)) == len(names), "duplicate_author_name")
    values["authors"] = names
    selectors = {claim["locator"]["selector"] for claim in entry["assertions"]}
    if "print_year" in selectors:
        _require(article.get("PubModel") in {"Print", "Print-Electronic"},
                 "publication_model_does_not_identify_print")
        year = _text(_one(article, "Journal/JournalIssue/PubDate/Year"))
        _require(re.fullmatch(r"\d{4}", year) is not None, "print_year_invalid")
        values["print_year"] = [year]
    if "online_year" in selectors:
        online = _one(article, "ArticleDate[@DateType='Electronic']")
        year, month, day = [_text(_one(online, part)) for part in ("Year", "Month", "Day")]
        try:
            date(int(year), int(month), int(day))
        except (ValueError, TypeError) as exc:
            raise ValueError("pubmed_xml_electronic_date_invalid") from exc
        values["online_year"] = [year]
    return values


def verify_pubmed_xml(entry, root, mode="raw_source"):
    """Verify fixed locators, and in default mode their actual bound XML bytes."""
    _require(mode in {"raw_source", "pinned_metadata_extraction"}, "unsupported_mode")
    _require(entry.get("source_representation") == "raw_pubmed_xml" and
             entry.get("source_authority") == "bibliographic_index", "index_authority_required")
    pmid = entry.get("pubmed_id")
    _require(isinstance(pmid, str) and re.fullmatch(r"[1-9]\d*", pmid), "pmid_invalid")
    _require(entry.get("pubmed_model") in {"Print", "Print-Electronic", "Electronic", "Electronic-Print", "Electronic-eCollection"},
             "publication_model_invalid")
    parsed = urlsplit(entry.get("source_url", ""))
    _require(parsed.scheme == "https" and parsed.hostname == "eutils.ncbi.nlm.nih.gov" and
             parsed.netloc == "eutils.ncbi.nlm.nih.gov" and
             parsed.path == "/entrez/eutils/efetch.fcgi" and not parsed.fragment and
             parse_qs(parsed.query, keep_blank_values=True) == {"db": ["pubmed"], "id": [pmid], "rettype": ["xml"]},
             "official_single_pmid_url_required")
    _require(normalize_doi(entry.get("doi")) and normalize(entry.get("title")), "identity_missing")
    _require(isinstance(entry.get("reviewer"), str) and entry["reviewer"].strip(), "reviewer_missing")
    stamp = datetime.fromisoformat(entry.get("reviewed_at", "").replace("Z", "+00:00"))
    _require(stamp.tzinfo is not None, "review_timestamp_requires_timezone")
    _require(entry.get("extraction_sha256") == canonical_digest(reviewed_index_extraction(entry)),
             "extraction_digest_mismatch")
    raw_hash = entry.get("raw_source_sha256")
    _require(isinstance(raw_hash, str) and re.fullmatch(r"[0-9a-f]{64}", raw_hash), "raw_hash_required")
    locators = entry.get("identity_locators")
    _require(isinstance(locators, list) and len(locators) == 3 and
             {loc.get("selector") for loc in locators if isinstance(loc, dict)} == {"pmid", "doi", "title"},
             "typed_identity_locators_required")
    for loc in locators:
        selector = loc["selector"]
        _require(set(loc) == {"type", "selector", "identity_field", "identity_value", "expected"} and
                 loc["type"] == "pubmed_xml" and loc["identity_field"] == selector and
                 isinstance(loc["expected"], list) and len(loc["expected"]) == 1 and
                 isinstance(loc["expected"][0], str), "identity_locator_invalid")
        expected = entry["pubmed_id"] if selector == "pmid" else entry[selector]
        normal = normalize_doi if selector == "doi" else normalize if selector == "title" else str
        _require(normal(loc["identity_value"]) == normal(expected) and
                 normal(loc["expected"][0]) == normal(expected), "identity_locator_does_not_bind_record")
    claims = entry.get("assertions")
    _require(isinstance(claims, list) and claims, "typed_assertions_required")
    seen = set()
    for claim in claims:
        _require(isinstance(claim, dict) and set(claim) == {"field", "value", "qualifier", "locator"} and
                 isinstance(claim["locator"], dict), "assertion_invalid")
        loc = claim["locator"]
        _require(set(loc) == {"type", "selector", "expected"} and loc["type"] == "pubmed_xml" and
                 loc["selector"] not in seen, "typed_selector_invalid_or_duplicate")
        selector = loc["selector"]
        seen.add(selector)
        if selector == "authors":
            names = claim["value"]
            _require(claim["field"] == "author" and claim["qualifier"] == "author" and
                     isinstance(names, list) and names and all(isinstance(n, str) and normalize(n) for n in names) and
                     len(set(normalize(n) for n in names)) == len(names) and loc["expected"] == names,
                     "literal_author_assertion_required")
        else:
            role = {"print_year": "published-print", "online_year": "published-online"}.get(selector)
            _require(role is not None and claim["field"] == "year" and claim["qualifier"] == role and
                     isinstance(claim["value"], str) and re.fullmatch(r"\d{4}", claim["value"]) and
                     loc["expected"] == [claim["value"]], "typed_publication_year_required")
            if selector == "print_year":
                _require(entry["pubmed_model"] in {"Print", "Print-Electronic"},
                         "publication_model_does_not_identify_print")
    if mode == "raw_source":
        value = entry.get("raw_source_path")
        _require(isinstance(value, str) and value, "raw_source_path_required")
        path = (Path(root) / value).resolve()
        _require(not Path(value).is_absolute() and path.is_relative_to(Path(root).resolve()),
                 "raw_source_path_outside_root")
        raw = path.read_bytes()
        _require(hashlib.sha256(raw).hexdigest() == raw_hash, "raw_source_digest_mismatch")
        values = _extract(raw, entry)
        for loc in [*locators, *(claim["locator"] for claim in claims)]:
            _require(values[loc["selector"]] == loc["expected"], "actual_typed_node_mismatch")
    return {"mode": mode, "raw_source_revalidated": mode == "raw_source",
            "publisher_source_revalidated": False, "source_authority": "bibliographic_index",
            "source_representation": "raw_pubmed_xml", "pubmed_id": pmid,
            "extraction_sha256": entry["extraction_sha256"],
            "scope": "NLM indexed bibliographic fields only; no publisher/full-text access, person identity, or scientific passage approval"}
