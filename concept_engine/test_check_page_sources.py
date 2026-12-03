import copy
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from concept_engine.check_page_sources import (SourceCheckError, _download, _https,
                                             cache_path, check_sources)


def minimal_pdf(pages):
    """Real PDF fixture with two independently locatable text streams."""
    font_id = 3 + 2 * len(pages)
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               ("<< /Type /Pages /Count %d /Kids [%s] >>" %
                (len(pages), " ".join("%d 0 R" % (3+2*i) for i in range(len(pages))))).encode()]
    for i, text in enumerate(pages):
        objects.append(("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                        "/Resources << /Font << /F1 %d 0 R >> >> /Contents %d 0 R >>" %
                        (font_id,4+2*i)).encode())
        escaped = text.replace("\\","\\\\").replace("(","\\(").replace(")","\\)")
        content = ("BT /F1 12 Tf 72 720 Td ("+escaped+") Tj ET").encode()
        objects.append(("<< /Length %d >>\nstream\n" % len(content)).encode()+content+b"\nendstream")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    data = b"%PDF-1.4\n"
    offsets = [0]
    for i, body in enumerate(objects,1):
        offsets.append(len(data))
        data += str(i).encode()+b" 0 obj\n"+body+b"\nendobj\n"
    xref = len(data)
    data += ("xref\n0 %d\n0000000000 65535 f \n" % (len(objects)+1)).encode()
    data += b"".join(("%010d 00000 n \n" % offset).encode() for offset in offsets[1:])
    data += ("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" %
             (len(objects)+1,xref)).encode()
    return data


class SourceReproductionTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.cache = Path(self.directory.name)
        self.refs = {"records":[{"id":"R","title":"Study","author":"An Author","url":"https://example.org/study"}]}
        self.catalog = [{"id":1,"bibliography":{"reference_ids":["R"],"scientific_evidence_for_claim":False}}]
        self.raw = minimal_pdf(["Unrelated first page", "A short exact located passage"])
        self.row = {"id":"PAGE-1","status":"verified","reference_id":"R","concept_id":1,
                    "edition":"Test edition","excerpt":"A short exact located passage", "statement":"Scoped statement",
                    "reviewer":"Test source review","reviewed_at":"2026-12-03T00:00:00+00:00",
                    "scope_note":"Only this passage","source_identity_note":"Test source identity",
                    "relation":"historical_context","review_method":"ai_assisted_source_review",
                    "evidence_scope":"located_passage_only","scientific_support_for_concept":False,
                    "whole_work_reviewed":False,"visual_locator_checked":True,
                    "source_url":"https://example.org/source.pdf","source_sha256":hashlib.sha256(self.raw).hexdigest(),
                    "locator":{"kind":"pdf_page","pdf_page_index":1,"pdf_page_count":2,
                               "printed_page":"2","section":"Test section"}}

    def tearDown(self):
        self.directory.cleanup()

    def check(self, row=None, raw=None, **options):
        row = row or self.row
        if raw is not None:
            cache_path(self.cache,row).write_bytes(raw)
        ledger = {"schema":"keum.page-attributions.v1","reviews":[row]}
        return check_sources(ledger,self.catalog,self.refs,self.cache,**options)

    @unittest.skipUnless(shutil.which("pdftotext") and shutil.which("pdfinfo"),"Poppler required")
    def test_exact_pdf_page_matches_without_promoting_evidence(self):
        original = copy.deepcopy((self.row,self.refs,self.catalog))
        report = self.check(raw=self.raw)
        self.assertEqual(report["matched_count"],1)
        item = report["results"][0]
        self.assertEqual(item["status"],"matched_page_excerpt")
        self.assertEqual(item["actual_pdf_page_count"],2)
        self.assertTrue(item["digest_match"])
        self.assertFalse(item["printed_page_label_verified"])
        self.assertFalse(item["scientific_support_established"])
        self.assertFalse(report["ledger_modified"])
        self.assertEqual(report["scientific_claims_approved"],0)
        self.assertEqual((self.row,self.refs,self.catalog),original)
        self.assertNotIn("A short exact located passage",json.dumps(report))

    def test_tampered_pdf_hash_fails_before_text_extraction(self):
        with patch("concept_engine.check_page_sources._command",side_effect=AssertionError("Must not execute PDF tools")):
            report = self.check(raw=self.raw+b"tampered")
        self.assertEqual(report["results"][0]["error"],"source_sha256_mismatch")
        self.assertEqual(report["blocked_count"],1)

    @unittest.skipUnless(shutil.which("pdftotext") and shutil.which("pdfinfo"),"Poppler required")
    def test_quote_on_another_pdf_page_is_not_a_match(self):
        row=copy.deepcopy(self.row)
        row["locator"]["pdf_page_index"]=0
        report=self.check(row,raw=self.raw)
        self.assertEqual(report["results"][0]["error"],"excerpt_not_found_on_declared_pdf_page")

    @unittest.skipUnless(shutil.which("pdftotext") and shutil.which("pdfinfo"),"Poppler required")
    def test_changed_pdf_page_count_is_not_ignored(self):
        row=copy.deepcopy(self.row)
        row["locator"]["pdf_page_count"]=3
        report=self.check(row,raw=self.raw)
        self.assertEqual(report["results"][0]["error"],"pdf_page_count_mismatch")

    def test_offline_missing_cache_never_attempts_network(self):
        with patch("concept_engine.check_page_sources._download",side_effect=AssertionError("Offline network access")):
            report=self.check()
        self.assertEqual(report["results"][0]["error"],"offline_cache_missing")

    def html_row(self):
        row=copy.deepcopy(self.row)
        row.pop("source_sha256")
        row["source_url"]="https://example.org/page#section"
        row["locator"]={"kind":"html_section","section":"What is the evidence?","paragraph_hint":"First paragraph"}
        return row

    def test_html_heading_scope_matches_with_explicit_paragraph_limit(self):
        row=self.html_row()
        raw=b"<html><h2>What is the evidence?</h2><p>A short exact located passage</p><h2>Next section</h2></html>"
        report=self.check(row,raw)
        item=report["results"][0]
        self.assertEqual(item["status"],"matched_section_excerpt")
        self.assertFalse(item["paragraph_locator_verified"])
        self.assertFalse(item["page_location_claimed"])
        self.assertFalse(item["source_version_pinned"])
        self.assertIsNone(item["digest_match"])
        self.assertNotIn("pdf_page_index",item)

    def test_html_excerpt_in_another_section_does_not_match(self):
        row=self.html_row()
        raw=b"<h2>What is the evidence?</h2><p>Other text</p><h2>Next section</h2><p>A short exact located passage</p>"
        report=self.check(row,raw)
        self.assertEqual(report["results"][0]["error"],"excerpt_not_found_in_declared_html_section")

    def test_duplicate_html_heading_is_ambiguous(self):
        row=self.html_row()
        raw=b"<h2>What is the evidence?</h2><p>A short exact located passage</p><h2>What is the evidence?</h2>"
        report=self.check(row,raw)
        self.assertEqual(report["results"][0]["error"],"declared_html_heading_ambiguous")

    def test_declared_heading_cannot_be_substituted_by_whole_page_match(self):
        row=self.html_row()
        report=self.check(row,b"<h1>Another heading</h1><p>A short exact located passage</p>")
        self.assertEqual(report["results"][0]["error"],"declared_html_heading_not_found")

    def test_structural_unknown_reference_or_claim_promotion_is_rejected(self):
        for update in ({"reference_id":"UNKNOWN"},{"scientific_support_for_concept":True},
                       {"whole_work_reviewed":True}):
            with self.subTest(update=update),self.assertRaises(ValueError):
                self.check({**self.row,**update},raw=self.raw)

    def test_http_errors_are_sanitized_and_keep_status(self):
        with patch("concept_engine.check_page_sources._download",side_effect=SourceCheckError("source_http_error",403)):
            report=self.check(online=True)
        self.assertEqual(report["results"][0]["error"],"source_http_error")
        self.assertEqual(report["results"][0]["http_status"],403)
        self.assertEqual(report["matched_count"],0)

    def test_insecure_or_credential_urls_are_rejected(self):
        for url in ("http://example.org/source","https://user:secret@example.org/source","file:///etc/passwd"):
            with self.subTest(url=url),self.assertRaises(SourceCheckError):
                _https(url)

    @unittest.skipUnless(shutil.which("pdftotext") and shutil.which("pdfinfo"),"Poppler required")
    def test_refresh_fetches_shared_pdf_once_but_checks_each_locator_and_hash(self):
        first = copy.deepcopy(self.row)
        second = copy.deepcopy(self.row)
        second.update(id="PAGE-2", source_sha256="0" * 64)
        third = copy.deepcopy(self.row)
        third.update(id="PAGE-3", excerpt="Unrelated first page")
        third["locator"]["pdf_page_index"] = 0
        ledger = {"schema":"keum.page-attributions.v1", "reviews":[first, second, third]}
        with patch("concept_engine.check_page_sources._download", return_value=self.raw) as download:
            report = check_sources(ledger,self.catalog,self.refs,self.cache,online=True,refresh=True)
        self.assertEqual(download.call_count,1)
        self.assertEqual(report["unique_source_representations"],1)
        self.assertEqual(report["source_origins"],{"https_download":1})
        self.assertEqual([x["review_id"] for x in report["results"]],["PAGE-1","PAGE-2","PAGE-3"])
        self.assertEqual(report["matched_count"],2)
        self.assertEqual(report["results"][1]["error"],"source_sha256_mismatch")

    def test_html_fragments_share_bytes_but_have_independent_section_checks(self):
        first = self.html_row()
        second = copy.deepcopy(first)
        second.update(id="SECTION-2", source_url="https://example.org/page#different")
        second["locator"]["section"] = "Other section"
        raw = b"<h2>What is the evidence?</h2><p>A short exact located passage</p><h2>Other section</h2><p>Unrelated</p>"
        ledger = {"schema":"keum.page-attributions.v1", "reviews":[first,second]}
        with patch("concept_engine.check_page_sources._download",return_value=raw) as download:
            report = check_sources(ledger,self.catalog,self.refs,self.cache,online=True,refresh=True)
        self.assertEqual(download.call_count,1)
        self.assertEqual(cache_path(self.cache,first),cache_path(self.cache,second))
        self.assertEqual(report["matched_count"],1)
        self.assertEqual(report["results"][1]["error"],"excerpt_not_found_in_declared_html_section")

    def test_one_failed_representation_marks_all_its_passages_without_retries(self):
        second = {**self.row,"id":"PAGE-2"}
        ledger = {"schema":"keum.page-attributions.v1","reviews":[self.row,second]}
        with patch("concept_engine.check_page_sources._download",side_effect=SourceCheckError("source_http_error",403)) as download:
            report = check_sources(ledger,self.catalog,self.refs,self.cache,online=True,refresh=True)
        self.assertEqual(download.call_count,1)
        self.assertEqual(report["blocked_count"],2)
        self.assertEqual(report["failed_source_representations"],1)
        self.assertTrue(all(x["http_status"]==403 for x in report["results"]))

    def test_size_bound_remains_enforced_for_cached_sources(self):
        with patch("concept_engine.check_page_sources.MAX_SOURCE_BYTES",len(self.raw)-1):
            report = self.check(raw=self.raw)
        self.assertEqual(report["results"][0]["error"],"source_exceeds_size_limit")

    def test_url_queries_are_distinct_representations_and_input_order_is_retained(self):
        first = self.html_row()
        second = {**first,"id":"SECTION-2","source_url":"https://example.org/page?version=2"}
        third = {**first,"id":"SECTION-3"}
        raw = b"<h2>What is the evidence?</h2><p>A short exact located passage</p>"
        ledger = {"schema":"keum.page-attributions.v1","reviews":[first,second,third]}
        with patch("concept_engine.check_page_sources._download",return_value=raw) as download:
            report = check_sources(ledger,self.catalog,self.refs,self.cache,online=True,refresh=True)
        self.assertEqual(download.call_count,2)
        self.assertEqual(report["unique_source_representations"],2)
        self.assertEqual([x["review_id"] for x in report["results"]],["PAGE-1","SECTION-2","SECTION-3"])
        self.assertEqual(report["matched_count"],3)


if __name__ == "__main__":
    unittest.main()
