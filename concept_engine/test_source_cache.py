"""Integrity, provenance and adapter tests; all source contents are fixtures."""
import copy
import hashlib
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

from concept_engine.metadata_conflicts import digest, reviewed_extraction
from concept_engine.source_cache import (ROOT, SourceCache, SourceCacheError, _canonical,
                                         _download, _sha, _url)
from concept_engine.test_check_page_sources import minimal_pdf


RIGHTS = {"access_basis": "public_publisher", "redistribution": "not_granted_by_cache",
          "note": "Synthetic test fixture; no real source text."}
STAMP = "2026-12-04T10:00:00+00:00"


class CacheTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.cache = SourceCache(self.root / "cache", owner="fixture-operator")
        self.url = "https://example.org/source"
        self.raw = b"<html><h2>Section</h2><p>An exact test passage</p></html>"

    def tearDown(self):
        self.temporary.cleanup()

    def put(self, raw=None, url=None, media="text/html", **options):
        path = self.root / "supplied-source"
        path.write_bytes(self.raw if raw is None else raw)
        return self.cache.import_file(path, source_url=url or self.url, retrieved_at=STAMP,
                                      content_type=media, source_authority=options.pop("source_authority", "publisher"),
                                      rights=options.pop("rights", RIGHTS), **options)

    def manifest(self):
        return json.loads(self.cache.manifest_path.read_bytes())

    def test_import_records_provenance_and_revalidates_without_network(self):
        entry = self.put()
        with patch("concept_engine.source_cache._download", side_effect=AssertionError("offline network")):
            raw, path, checked = self.cache.verified_bytes(source_url=self.url, sha256=_sha(self.raw))
        self.assertEqual(raw, self.raw)
        self.assertEqual(path.relative_to(self.cache.root).as_posix(), "objects/" + _sha(raw) + ".html")
        self.assertEqual(checked["retrieved_at"], STAMP)
        self.assertEqual(checked["rights"], RIGHTS)
        self.assertEqual(checked["private_ownership"], {"owner": "fixture-operator", "scope": "local_private",
                                                     "raw_redistribution": False})
        self.assertFalse(entry["content_approved"])
        self.assertEqual(self.manifest()["attempts"][-1]["status"], "stored")
        self.assertNotIn("An exact test passage", json.dumps(self.manifest()))

    def test_hash_and_size_tampering_fail_on_every_read(self):
        entry = self.put()
        path = self.cache.root / entry["relative_path"]
        path.write_bytes(self.raw.replace(b"exact", b"wrong"))
        with self.assertRaisesRegex(SourceCacheError, "cached_source_sha256_mismatch"):
            self.cache.verified_bytes(sha256=entry["sha256"])
        path.write_bytes(self.raw + b"extra")
        with self.assertRaisesRegex(SourceCacheError, "cached_source_size_mismatch"):
            self.cache.verified_bytes(sha256=entry["sha256"])

    def test_url_binding_and_ambiguous_versions_require_explicit_selection(self):
        first = self.put()
        with self.assertRaisesRegex(SourceCacheError, "offline_cache_missing"):
            self.cache.verified_bytes(source_url="https://other.example/source", sha256=first["sha256"])
        second = self.put(self.raw.replace(b"exact", b"other"))
        with self.assertRaisesRegex(SourceCacheError, "cache_source_version_ambiguous"):
            self.cache.verified_bytes(source_url=self.url)
        self.assertEqual(self.cache.verified_bytes(source_url=self.url + "#section", sha256=first["sha256"])[0], self.raw)
        self.assertNotEqual(first["sha256"], second["sha256"])

    def test_identical_bytes_share_object_but_keep_distinct_source_observations(self):
        first, second = self.put(), self.put(url="https://example.org/another")
        self.assertEqual(first["relative_path"], second["relative_path"])
        self.assertEqual(len(list((self.cache.root / "objects").iterdir())), 1)
        self.assertEqual(len(self.manifest()["entries"]), 2)

    def test_symlink_and_manifest_path_escape_are_rejected(self):
        entry = self.put()
        path = self.cache.root / entry["relative_path"]
        path.unlink()
        path.symlink_to(self.root / "supplied-source")
        with self.assertRaisesRegex(SourceCacheError, "cache_path_outside_root|cache_symlink_not_allowed"):
            self.cache.verified_bytes(sha256=entry["sha256"])
        path.unlink()
        document = self.manifest()
        original = document["entries"].pop(entry["entry_key"])
        original["relative_path"] = "../supplied-source"
        document["entries"][_sha(_canonical(original))] = original
        self.cache.manifest_path.write_text(json.dumps(document))
        with self.assertRaisesRegex(SourceCacheError, "cache_path_does_not_match_hash"):
            self.cache.verified_bytes(sha256=entry["sha256"])

    def test_cache_cannot_adopt_nonempty_directory_or_write_into_canonical_tree(self):
        supplied = self.root / "unowned"
        supplied.mkdir()
        (supplied / "existing.txt").write_text("leave this file alone")
        with self.assertRaisesRegex(SourceCacheError, "unowned_nonempty_cache_directory"):
            SourceCache(supplied)
        self.assertEqual((supplied / "existing.txt").read_text(), "leave this file alone")
        with self.assertRaisesRegex(SourceCacheError, "cache_root_must_be_outside_git_or_ignored"):
            SourceCache(ROOT / "data/do-not-create-private-source-cache")
        self.assertFalse((ROOT / "data/do-not-create-private-source-cache").exists())

    def test_rights_and_owner_are_required_and_not_content_approval(self):
        with self.assertRaisesRegex(SourceCacheError, "rights_provenance_required"):
            self.put(rights={"access_basis": "public_publisher"})
        self.assertFalse(self.manifest()["entries"])
        with self.assertRaisesRegex(SourceCacheError, "cache_manifest_identity_mismatch"):
            SourceCache(self.cache.root, owner="different-operator")
        with self.assertRaisesRegex(SourceCacheError, "source_sha256_mismatch"):
            self.put(expected_sha256="0" * 64)
        self.assertFalse(self.manifest()["entries"])

    def test_http_fetch_requires_explicit_opt_in_and_logs_sanitized_failure(self):
        options = dict(content_type="text/html", source_authority="publisher", rights=RIGHTS)
        with patch("concept_engine.source_cache._download") as download:
            with self.assertRaisesRegex(SourceCacheError, "explicit_online_opt_in_required"):
                self.cache.fetch(self.url, **options)
            download.assert_not_called()
        with patch("concept_engine.source_cache._download", side_effect=SourceCacheError("source_http_error", 403)):
            with self.assertRaises(SourceCacheError):
                self.cache.fetch(self.url, online=True, **options)
        attempt = self.manifest()["attempts"][-1]
        self.assertEqual((attempt["status"], attempt["http_status"], attempt["error"]),
                         ("blocked", 403, "source_http_error"))
        self.assertFalse(self.manifest()["entries"])

    def test_fetch_records_actual_mime_redirect_and_rejects_mismatched_format(self):
        result = (self.raw, "https://example.org/final", "text/html", 200,
                  [{"from_url": self.url, "status": 302, "to_url": "https://example.org/final"}])
        with patch("concept_engine.source_cache._download", return_value=result):
            entry = self.cache.fetch(self.url, online=True, content_type="text/html",
                                     source_authority="publisher", rights=RIGHTS)
            with self.assertRaisesRegex(SourceCacheError, "source_content_type_mismatch"):
                self.cache.fetch(self.url, online=True, content_type="application/pdf",
                                 source_authority="publisher", rights=RIGHTS)
        self.assertEqual(entry["resolved_url"], "https://example.org/final")
        self.assertEqual(self.manifest()["attempts"][0]["redirects"][0]["status"], 302)
        self.assertFalse(entry["content_approved"])

    def test_public_url_and_request_bounds(self):
        for value in ("http://example.org/a", "https://name:secret@example.org/a", "file:///tmp/a",
                      "https://127.0.0.1/a", "https://localhost/a", "https://example.org/a?api_key=secret"):
            with self.subTest(value=value), self.assertRaises(SourceCacheError):
                _url(value)
        for timeout in (0, -1, 61, True):
            with self.subTest(timeout=timeout), self.assertRaisesRegex(SourceCacheError, "invalid_timeout"):
                self.cache.fetch(self.url, online=True, content_type="text/html", source_authority="publisher",
                                 rights=RIGHTS, timeout=timeout)
        small = SourceCache(self.root / "small-cache", max_bytes=8)
        (self.root / "source-large").write_bytes(self.raw)
        with self.assertRaisesRegex(SourceCacheError, "source_exceeds_size_limit"):
            small.import_file(self.root / "source-large", source_url=self.url, retrieved_at=STAMP,
                              content_type="text/html", source_authority="publisher", rights=RIGHTS)

    def test_download_bounds_both_declared_and_streamed_size(self):
        class Response(io.BytesIO):
            status = 200
            def __init__(self, data, length=None):
                super().__init__(data)
                self.headers = {"Content-Type": "text/html"}
                if length is not None:
                    self.headers["Content-Length"] = str(length)
            def geturl(self):
                return "https://example.org/final"
        for length in (999, None):
            with self.subTest(length=length), patch("urllib.request.OpenerDirector.open", return_value=Response(b"x" * 9, length)):
                with self.assertRaisesRegex(SourceCacheError, "source_exceeds_size_limit"):
                    _download(self.url, 1, 8)
        error = urllib.error.HTTPError(self.url, 403, "PRIVATE BODY MUST NOT LEAK", {}, None)
        with patch("urllib.request.OpenerDirector.open", side_effect=error):
            with self.assertRaises(SourceCacheError) as context:
                _download(self.url, 1, 8)
        self.assertEqual(str(context.exception), "source_http_error")
        self.assertEqual(context.exception.http_status, 403)

    def page_fixture(self, raw=None, kind="html_section", sha=True):
        raw = self.raw if raw is None else raw
        refs = {"records": [{"id": "R", "title": "Fixture"}]}
        catalog = [{"id": 1, "bibliography": {"reference_ids": ["R"]}}]
        row = {"id": "PAGE-1", "reference_id": "R", "concept_id": 1, "status": "verified",
               "review_method": "ai_assisted_source_review", "reviewer": "Fixture reviewer", "reviewed_at": STAMP,
               "edition": "Fixture", "statement": "Located fixture text", "scope_note": "Synthetic scoped example",
               "source_identity_note": "Fixture only", "relation": "historical_context",
               "evidence_scope": "located_passage_only", "scientific_support_for_concept": False,
               "whole_work_reviewed": False, "source_url": self.url, "excerpt": "An exact test passage",
               "visual_locator_checked": True,
               "locator": {"kind": kind, "section": "Section", "paragraph_hint": "Only paragraph"}}
        if sha:
            row["source_sha256"] = _sha(raw)
        if kind == "pdf_page":
            row["locator"].update(pdf_page_index=1, pdf_page_count=2, printed_page="2")
        return {"schema": "keum.page-attributions.v1", "reviews": [row]}, catalog, refs

    def test_html_adapter_checks_scope_offline_and_never_approves(self):
        self.put()
        ledger, catalog, refs = self.page_fixture()
        original = copy.deepcopy(ledger)
        with patch("concept_engine.source_cache._download", side_effect=AssertionError("offline")), \
             patch("concept_engine.check_page_sources._download", side_effect=AssertionError("offline")):
            report = self.cache.check_pages(ledger, catalog, refs)
        self.assertEqual(report["matched_count"], 1)
        self.assertFalse(report["ledger_modified"])
        self.assertEqual(report["scientific_claims_approved"], 0)
        self.assertEqual(ledger, original)
        ledger["reviews"][0]["locator"]["section"] = "Absent section"
        self.assertEqual(self.cache.check_pages(ledger, catalog, refs)["blocked_count"], 1)

    def test_jats_adapter_selects_xml_and_checks_exact_article_and_table(self):
        raw = b'<article><front><article-meta><article-id pub-id-type="doi">10.1234/fixture</article-id></article-meta></front><body><table-wrap id="T1"><label>Table 1.</label><caption><p>An exact test passage</p></caption></table-wrap></body></article>'
        self.put(raw, media="application/xml")
        ledger, catalog, refs = self.page_fixture(raw)
        row = ledger["reviews"][0]
        row["doi"] = "10.1234/fixture"
        row["locator"] = {"kind": "jats_table", "section": "Table 1.", "table_id": "T1", "table_label": "Table 1."}
        report = self.cache.check_pages(ledger, catalog, refs)
        self.assertEqual(report["matched_count"], 1)
        self.assertEqual(report["results"][0]["status"], "matched_table_excerpt")
        self.assertFalse(report["results"][0]["numerical_claim_verified"])
        self.assertFalse(report["results"][0]["page_location_claimed"])

    def test_adapter_rechecks_distinct_pinned_versions_of_same_url(self):
        old = self.put()
        new_raw = self.raw.replace(b"exact", b"other")
        self.put(new_raw)
        ledger, catalog, refs = self.page_fixture()
        second = copy.deepcopy(ledger["reviews"][0])
        second.update(id="PAGE-2", source_sha256=_sha(new_raw), excerpt="An other test passage")
        ledger["reviews"].append(second)
        report = self.cache.check_pages(ledger, catalog, refs)
        self.assertEqual(report["matched_count"], 2)
        self.assertEqual(report["unique_source_representations"], 2)
        self.assertEqual(report["results"][0]["observed_sha256"], old["sha256"])
        ledger["reviews"][0].pop("source_sha256")
        report = self.cache.check_pages(ledger, catalog, refs)
        self.assertEqual(report["results"][0]["error"], "cache_source_version_ambiguous")

    @unittest.skipUnless(shutil.which("pdftotext") and shutil.which("pdfinfo"), "Poppler required")
    def test_pdf_adapter_uses_existing_real_page_checker(self):
        raw = minimal_pdf(["Unrelated page", "An exact test passage"])
        self.put(raw, media="application/pdf")
        ledger, catalog, refs = self.page_fixture(raw, kind="pdf_page")
        report = self.cache.check_pages(ledger, catalog, refs)
        self.assertEqual(report["matched_count"], 1)
        self.assertFalse(report["results"][0]["printed_page_label_verified"])
        ledger["reviews"][0]["locator"]["pdf_page_index"] = 0
        self.assertEqual(self.cache.check_pages(ledger, catalog, refs)["results"][0]["error"],
                         "excerpt_not_found_on_declared_pdf_page")

    def metadata_fixture(self):
        raw = (b'<html><meta name="citation_title" content="Cache fixture">'
               b'<meta name="citation_doi" content="10.5555/cache">'
               b'<meta name="citation_author" content="A. Example"></html>')
        entry = {"evidence_id": "CACHE-FIXTURE", "doi": "10.5555/cache", "title": "Cache fixture",
                 "source_url": self.url, "source_representation": "raw_html", "source_authority": "publisher",
                 "raw_source_path": "old-operational-path.html", "raw_source_sha256": _sha(raw),
                 "reviewer": "Fixture reviewer", "reviewed_at": STAMP,
                 "identity_locators": [{"type": "html_meta", "name": "citation_doi", "expected": ["10.5555/cache"],
                                         "identity_field": "doi", "identity_value": "10.5555/cache"},
                                        {"type": "html_meta", "name": "citation_title", "expected": ["Cache fixture"],
                                         "identity_field": "title", "identity_value": "Cache fixture"}],
                 "assertions": [{"field": "author", "qualifier": "author", "value": ["A. Example"],
                                 "locator": {"type": "html_meta", "name": "citation_author", "expected": ["A. Example"]}}]}
        entry["extraction_sha256"] = digest(reviewed_extraction(entry))
        return raw, entry

    def test_html_metadata_adapter_preserves_evidence_and_existing_verifier(self):
        raw, entry = self.metadata_fixture()
        self.put(raw)
        original = copy.deepcopy(entry)
        report = self.cache.check_metadata(entry)
        self.assertTrue(report["verification"]["raw_source_revalidated"])
        self.assertFalse(report["content_approved"])
        self.assertEqual(entry, original)
        self.assertEqual(self.cache.metadata_source_bytes([entry]), {_sha(raw): raw})
        entry["source_authority"] = "bibliographic_index"
        with self.assertRaisesRegex(SourceCacheError, "source_authority_binding_mismatch"):
            self.cache.check_metadata(entry)

    def test_nlm_xml_adapter_preserves_index_authority_and_date_roles(self):
        raw = (b'<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>12345</PMID>'
               b'<Article PubModel="Print-Electronic"><Journal><JournalIssue><PubDate><Year>2019</Year>'
               b'</PubDate></JournalIssue></Journal><ArticleTitle>Cache fixture.</ArticleTitle>'
               b'<ELocationID EIdType="doi">10.5555/cache</ELocationID><AuthorList CompleteYN="Y">'
               b'<Author ValidYN="Y"><LastName>Example</LastName><ForeName>Alpha</ForeName></Author></AuthorList>'
               b'<ArticleDate DateType="Electronic"><Year>2018</Year><Month>11</Month><Day>27</Day></ArticleDate></Article>'
               b'</MedlineCitation><PubmedData><ArticleIdList><ArticleId IdType="doi">10.5555/cache</ArticleId>'
               b'</ArticleIdList></PubmedData></PubmedArticle></PubmedArticleSet>')
        url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=pubmed&id=12345&rettype=xml"
        self.put(raw, url, "application/xml", source_authority="bibliographic_index",
                 rights={**RIGHTS, "access_basis": "public_bibliographic_index"})
        identity = lambda selector, value: {"type": "pubmed_xml", "selector": selector,
                                            "identity_field": selector, "identity_value": value, "expected": [value]}
        claim = lambda field, role, selector, value: {"field": field, "qualifier": role, "value": value,
                    "locator": {"type": "pubmed_xml", "selector": selector,
                                "expected": value if isinstance(value, list) else [value]}}
        entry = {"evidence_id": "CACHE-NLM-FIXTURE", "doi": "10.5555/cache", "title": "Cache fixture",
                 "source_url": url, "source_representation": "raw_pubmed_xml", "source_authority": "bibliographic_index",
                 "pubmed_id": "12345", "pubmed_model": "Print-Electronic", "raw_source_path": "old.xml",
                 "raw_source_sha256": _sha(raw), "reviewer": "Fixture reviewer", "reviewed_at": STAMP,
                 "identity_locators": [identity("pmid", "12345"), identity("doi", "10.5555/cache"), identity("title", "Cache fixture.")],
                 "assertions": [claim("author", "author", "authors", ["Alpha Example"]),
                                claim("year", "published-print", "print_year", "2019"),
                                claim("year", "published-online", "online_year", "2018")]}
        entry["extraction_sha256"] = digest(reviewed_extraction(entry))
        report = self.cache.check_metadata(entry)
        self.assertTrue(report["verification"]["raw_source_revalidated"])
        self.assertFalse(report["verification"]["publisher_source_revalidated"])
        self.assertEqual(report["cache_source_authority"], "bibliographic_index")
        self.assertFalse(report["content_approved"])


if __name__ == "__main__":
    unittest.main()
