"""Reproduce already recorded page/section locators without approving claims.

Source bytes remain in an ignored local cache. Reports contain hashes and match
statuses, not full texts. A text match does not establish a source's correctness,
printed page label, image attribution, whole-work review or scientific support.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unicodedata
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit, urldefrag

if __package__:
    from .page_review import passage_text_matches, validate_reviews
else:
    from page_review import passage_text_matches, validate_reviews

ROOT = Path(__file__).resolve().parents[1]
# The located 600-page Babbitt scan is 41.7 MB. Keep a finite download/cache
# bound while allowing that actual source, rather than silently truncating it.
MAX_SOURCE_BYTES = 64 * 1024 * 1024
POLICY = ("Reproducibility check of previously reviewed short excerpts only. "
          "No review ledger changes, claim approval, source-quality appraisal or full-text publication.")


class SourceCheckError(Exception):
    def __init__(self, code, http_status=None):
        super().__init__(code)
        self.code, self.http_status = code, http_status


def _https(url):
    try:
        parts = urlsplit(url)
    except (TypeError, ValueError):
        raise SourceCheckError("invalid_source_url") from None
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise SourceCheckError("invalid_source_url")
    return url


class _HttpsRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _https(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def cache_path(cache_dir, row):
    extension = {"pdf_page": ".pdf", "html_section": ".html", "jats_table": ".xml"}[row["locator"]["kind"]]
    # A URI fragment is a locator in one representation, not a second file.
    url = urldefrag(row["source_url"])[0]
    return Path(cache_dir) / (hashlib.sha256(url.encode()).hexdigest() + extension)


def _download(url, timeout):
    req = urllib.request.Request(_https(url), headers={
        "User-Agent": "KEUM-Source-Reproducibility/1.0 (github.com/kotenev/keum-3d-vr)",
        "Accept": "application/pdf,text/html;q=0.9,*/*;q=0.1"})
    opener = urllib.request.build_opener(_HttpsRedirects())
    try:
        with opener.open(req, timeout=timeout) as response:
            _https(response.geturl())
            raw = response.read(MAX_SOURCE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise SourceCheckError("source_http_error", exc.code) from None
    except (TimeoutError, subprocess.TimeoutExpired):
        raise SourceCheckError("source_timeout") from None
    except urllib.error.URLError:
        raise SourceCheckError("source_network_error") from None
    if len(raw) > MAX_SOURCE_BYTES:
        raise SourceCheckError("source_exceeds_size_limit")
    if not raw:
        raise SourceCheckError("source_empty")
    return raw


def _source_bytes(row, cache_dir, online, refresh, timeout):
    path = cache_path(cache_dir, row)
    if path.exists() and not refresh:
        if path.stat().st_size > MAX_SOURCE_BYTES:
            raise SourceCheckError("source_exceeds_size_limit")
        return path.read_bytes(), path, "local_cache"
    if not online:
        raise SourceCheckError("offline_cache_missing")
    raw = _download(row["source_url"], timeout)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Never leave a partial cache file after an interrupted request/write.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        handle.write(raw)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return raw, path, "https_download"


def _command(argv, timeout):
    try:
        return subprocess.run(argv, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, encoding="utf-8", errors="replace", timeout=timeout).stdout
    except FileNotFoundError:
        raise SourceCheckError("poppler_tool_unavailable") from None
    except subprocess.TimeoutExpired:
        raise SourceCheckError("pdf_tool_timeout") from None
    except subprocess.CalledProcessError:
        # stderr can include arbitrary source text; report only the error class.
        raise SourceCheckError("invalid_or_unreadable_pdf") from None


def _check_pdf(row, raw, path, timeout):
    if not raw.lstrip().startswith(b"%PDF-"):
        raise SourceCheckError("source_is_not_pdf")
    info = _command(["pdfinfo", str(path)], timeout)
    match = re.search(r"^Pages:\s*(\d+)\s*$", info, re.M)
    if not match:
        raise SourceCheckError("pdf_page_count_unavailable")
    count = int(match.group(1))
    locator = row["locator"]
    if count != locator["pdf_page_count"]:
        raise SourceCheckError("pdf_page_count_mismatch")
    page = locator["pdf_page_index"] + 1
    if not 1 <= page <= count:
        raise SourceCheckError("pdf_page_out_of_range")
    text = _command(["pdftotext", "-f", str(page), "-l", str(page), "-layout", "-enc", "UTF-8", str(path), "-"], timeout)
    if not passage_text_matches(row, text):
        raise SourceCheckError("excerpt_not_found_on_declared_pdf_page")
    return {"status":"matched_page_excerpt", "actual_pdf_page_count":count,
            "pdf_page_index":locator["pdf_page_index"], "excerpt_match":"exact_normalized_text_on_declared_page",
            "printed_page_label_verified":False, "section_locator_verified":False,
            "paragraph_locator_verified":False,
            "limitation":"Printed page labels, section/column position and visual meaning retain their prior editorial provenance; this check does not re-certify them."}


class _HtmlSections(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.events = []
        self.heading_level = None
        self.heading_parts = []
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip_depth += 1
        if self.skip_depth:
            return
        if re.fullmatch(r"h[1-6]", tag):
            self.heading_level, self.heading_parts = int(tag[1]), []

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.skip_depth:
            self.skip_depth -= 1
            return
        if self.skip_depth:
            return
        if re.fullmatch(r"h[1-6]", tag) and self.heading_level is not None:
            self.events.append(("heading", self.heading_level, " ".join(self.heading_parts)))
            self.heading_level, self.heading_parts = None, []

    def handle_data(self, data):
        if self.skip_depth:
            return
        if self.heading_level is not None:
            self.heading_parts.append(data)
        else:
            self.events.append(("text", None, data))


def _heading_key(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(re.findall(r"[^\W_]+", text))


def _check_html(row, raw):
    encoding = "utf-8"
    meta = re.search(br"charset\s*=\s*[\"']?([a-zA-Z0-9_-]+)", raw[:8192])
    if meta:
        encoding = meta.group(1).decode("ascii")
    try:
        html = raw.decode(encoding)
    except (UnicodeError, LookupError):
        raise SourceCheckError("html_decode_error") from None
    parser = _HtmlSections()
    parser.feed(html)
    heading = _heading_key(row["locator"]["section"])
    matches = [i for i,(kind,_,value) in enumerate(parser.events)
               if kind == "heading" and _heading_key(value) == heading]
    if not matches:
        raise SourceCheckError("declared_html_heading_not_found")
    if len(matches) != 1:
        raise SourceCheckError("declared_html_heading_ambiguous")
    start = matches[0]
    level = parser.events[start][1]
    parts = []
    for kind, other_level, value in parser.events[start + 1:]:
        if kind == "heading" and other_level <= level:
            break
        parts.append(value)
    if not passage_text_matches(row, " ".join(parts)):
        raise SourceCheckError("excerpt_not_found_in_declared_html_section")
    return {"status":"matched_section_excerpt", "heading_match":"exact_normalized_heading",
            "excerpt_match":"exact_normalized_text_within_heading_scope",
            "paragraph_locator_verified":False, "page_location_claimed":False,
            "limitation":"HTML heading scope was checked; paragraph_hint and any printed-page location are not machine-certified. Unpinned HTML may change over time."}


def _check_jats(row, raw):
    # ElementTree does not fetch external DTDs. Explicit entity declarations
    # are rejected before parsing, including internal expansion payloads.
    # Require UTF-8/ASCII before inspecting declarations so UTF-16 byte
    # interleaving cannot evade this guard. Real JATS bytes here are UTF-8.
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeError:
        raise SourceCheckError("jats_utf8_required") from None
    encoding = re.search(r"<\?xml\s[^?]*encoding\s*=\s*['\"]([^'\"]+)['\"]", text[:1024], re.I)
    if "\x00" in text or encoding and encoding.group(1).casefold() not in {"utf-8", "utf8", "us-ascii"}:
        raise SourceCheckError("jats_utf8_required")
    if "<!ENTITY" in text.upper():
        raise SourceCheckError("jats_entity_declaration_forbidden")
    try:
        article = ET.fromstring(text)
    except ET.ParseError:
        raise SourceCheckError("invalid_jats_xml") from None
    if article.tag != "article":
        raise SourceCheckError("source_is_not_jats_article")
    identifiers = article.findall("./front/article-meta/article-id[@pub-id-type='doi']")
    if len(identifiers) != 1 or (identifiers[0].text or "").strip().casefold() != row["doi"].casefold():
        raise SourceCheckError("jats_article_doi_mismatch")
    locator = row["locator"]
    tables = [table for table in article.findall(".//table-wrap") if table.get("id") == locator["table_id"]]
    if len(tables) != 1:
        raise SourceCheckError("jats_table_id_missing_or_ambiguous")
    labels = tables[0].findall("./label")
    if len(labels) != 1 or " ".join("".join(labels[0].itertext()).split()) != locator["table_label"]:
        raise SourceCheckError("jats_table_label_mismatch")
    if not passage_text_matches(row, " ".join(tables[0].itertext())):
        raise SourceCheckError("excerpt_not_found_in_declared_jats_table")
    return {"status": "matched_table_excerpt", "article_doi": row["doi"], "table_id": locator["table_id"],
            "table_label": locator["table_label"], "table_identity_verified": True,
            "excerpt_match": "exact_normalized_text_within_declared_table", "page_location_claimed": False,
            "numerical_claim_verified": False,
            "limitation": "Exact article DOI, table ID, label and text anchor only; numerical interpretation, sampling independence and source discrepancies require separate appraisal."}


def check_sources(document, catalog, references, cache_dir, online=False, refresh=False, timeout=30):
    if refresh and not online:
        raise ValueError("Refreshing source cache requires --online")
    if not isinstance(document, dict) or document.get("schema") != "keum.page-attributions.v1":
        raise ValueError("Unknown passage ledger schema")
    if not isinstance(document.get("reviews"), list):
        raise ValueError("Passage ledger reviews must be a list")
    reviews = validate_reviews(document["reviews"], catalog, references)
    results = []
    groups = {}
    for position, row in enumerate(reviews):
        key = (urldefrag(row["source_url"])[0], row["locator"]["kind"])
        groups.setdefault(key, []).append((position, row))
    source_origins = Counter()
    failed_sources = 0
    # Fetch each representation once, including --refresh, and process its
    # passages together. At most one bounded source byte buffer is kept live.
    # Each review retains its own hash/page/section check and result.
    for group in groups.values():
        source_error = None
        try:
            raw, path, origin = _source_bytes(group[0][1], cache_dir, online, refresh, timeout)
            digest = hashlib.sha256(raw).hexdigest()
            source_origins[origin] += 1
        except SourceCheckError as exc:
            source_error = (exc.code, exc.http_status)
        except OSError:
            source_error = ("local_cache_io_error", None)
        if source_error:
            failed_sources += 1
        for position, row in group:
            result = {"review_id":row["id"],"reference_id":row["reference_id"],"concept_id":row["concept_id"],
                  "locator_kind":row["locator"]["kind"],"source_url":row["source_url"],
                  "source_version_pinned":bool(row.get("source_sha256")),
                  "passage_anchor_representation":"exact_token_digest" if "excerpt_digest" in row else "short_excerpt",
                  "scientific_support_established":False,"whole_work_reviewed":False,
                  "ledger_modified":False}
            try:
                if source_error:
                    raise SourceCheckError(*source_error)
                result.update({"observed_sha256":digest,"source_origin":origin,"source_bytes":len(raw)})
                expected = row.get("source_sha256")
                if expected and digest != expected:
                    raise SourceCheckError("source_sha256_mismatch")
                result["digest_match"] = True if expected else None
                kind = row["locator"]["kind"]
                result.update(_check_pdf(row, raw, path, timeout) if kind == "pdf_page" else
                              _check_jats(row, raw) if kind == "jats_table" else _check_html(row, raw))
            except SourceCheckError as exc:
                result.update({"status":"blocked","error":exc.code})
                if exc.http_status:
                    result["http_status"] = exc.http_status
            except OSError:
                result.update({"status":"blocked","error":"local_cache_io_error"})
            results.append((position, result))
    results = [result for _, result in sorted(results, key=lambda item: item[0])]
    counts = dict(sorted(Counter(r["status"] for r in results).items()))
    return {"schema":"keum.page-source-checks.v1","mode":"online" if online else "offline",
            "policy":POLICY,"checked_reviews":len(results),"results":results,"status_counts":counts,
            "unique_source_representations":len(groups),"source_origins":dict(source_origins),
            "failed_source_representations":failed_sources,"max_source_bytes":MAX_SOURCE_BYTES,
            "matched_count":sum(r["status"].startswith("matched_") for r in results),
            "blocked_count":sum(r["status"] == "blocked" for r in results),
            "ledger_modified":False,"scientific_claims_approved":0,"new_passage_reviews":0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reviews",type=Path,default=ROOT/"data/page_attributions.json")
    parser.add_argument("--catalog",type=Path,default=ROOT/"data/catalog.json")
    parser.add_argument("--references",type=Path,default=ROOT/"data/references.json")
    parser.add_argument("--cache",type=Path,default=ROOT/"build/source-cache")
    parser.add_argument("--output",type=Path,default=ROOT/"build/bibliography/page-source-checks.json")
    parser.add_argument("--online",action="store_true",help="GET declared HTTPS sources missing from cache")
    parser.add_argument("--refresh",action="store_true",help="With --online, GET sources even when cached")
    parser.add_argument("--fail-on-error",action="store_true")
    parser.add_argument("--timeout",type=float,default=30)
    args = parser.parse_args()
    protected = {p.resolve() for p in (args.reviews,args.catalog,args.references,ROOT/"data/knowledge_claims.json")}
    if args.output.resolve() in protected or args.output.resolve().is_relative_to((ROOT/"data").resolve()):
        parser.error("Output must not overwrite canonical inputs")
    if args.cache.resolve().is_relative_to((ROOT/"data").resolve()):
        parser.error("Source cache must be outside canonical data")
    if args.refresh and not args.online:
        parser.error("--refresh requires --online")
    if args.timeout <= 0 or args.timeout > 120:
        parser.error("Timeout must be greater than zero and at most 120 seconds")
    def load(path):
        return json.loads(path.read_bytes())
    report = check_sources(load(args.reviews),load(args.catalog),load(args.references),args.cache,
                           args.online,args.refresh,args.timeout)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in report.items() if k != "results"},ensure_ascii=False))
    return 2 if args.fail_on_error and report["blocked_count"] else 0


if __name__ == "__main__":
    sys.exit(main())
