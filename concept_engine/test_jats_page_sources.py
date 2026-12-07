import copy
import hashlib
from pathlib import Path
import tempfile
import unittest

from concept_engine.check_page_sources import cache_path, check_sources
from concept_engine.page_review import location_counts, make_excerpt_digest, validate_review


class JatsSourceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.cache = Path(temporary.name)
        self.raw = b'''<?xml version="1.0"?><article><front><article-meta>
        <article-id pub-id-type="doi">10.1234/test</article-id></article-meta></front><body>
        <table-wrap id="T1"><label>Table 1.</label><caption><p>Exact table one anchor.</p></caption>
        <table><tbody><tr><td>12</td></tr></tbody></table></table-wrap>
        <table-wrap id="T2"><label>Table 2.</label><caption><p>Other table only.</p></caption></table-wrap>
        </body></article>'''
        self.row = {"id": "TEST-JATS", "concept_id": 1, "reference_id": "REF", "doi": "10.1234/test",
            "status": "verified", "relation": "scientific_comparison", "edition": "Synthetic XML fixture",
            "source_url": "https://publisher.example/article.xml", "source_sha256": hashlib.sha256(self.raw).hexdigest(),
            "locator": {"kind": "jats_table", "section": "Table 1.", "table_id": "T1", "table_label": "Table 1."},
            "statement": "Synthetic test statement", "excerpt_digest": make_excerpt_digest("Exact table one anchor."),
            "reviewer": "Synthetic fixture", "reviewed_at": "2026-12-06T12:00:00Z",
            "review_method": "ai_assisted_source_review", "evidence_scope": "located_passage_only",
            "whole_work_reviewed": False, "scientific_support_for_concept": False,
            "scope_note": "Synthetic test, no scientific appraisal.", "source_identity_note": "Synthetic fixture only."}
        self.catalog = [{"id": 1, "name": "Test", "bibliography": {"reference_ids": ["REF"]}}]
        self.refs = {"records": [{"id": "REF", "doi": "10.1234/test"}]}

    def check(self):
        self.row["source_sha256"] = hashlib.sha256(self.raw).hexdigest()
        cache_path(self.cache, self.row).write_bytes(self.raw)
        return check_sources({"schema": "keum.page-attributions.v1", "reviews": [self.row]}, self.catalog, self.refs, self.cache)

    def test_exact_table_is_located_without_certifying_numbers_or_pages(self):
        report = self.check()
        self.assertEqual(report["matched_count"], 1)
        result = report["results"][0]
        self.assertEqual(result["status"], "matched_table_excerpt")
        self.assertFalse(result["numerical_claim_verified"])
        self.assertFalse(result["page_location_claimed"])
        self.assertEqual(cache_path(self.cache, self.row).suffix, ".xml")
        self.assertEqual(location_counts([self.row])["unique_jats_tables"], 1)

    def test_other_table_text_cannot_satisfy_declared_locator(self):
        self.row["excerpt_digest"] = make_excerpt_digest("Other table only.")
        self.assertEqual(self.check()["results"][0]["error"], "excerpt_not_found_in_declared_jats_table")

    def test_wrong_article_doi_is_blocked_even_if_table_matches(self):
        self.raw = self.raw.replace(b"10.1234/test", b"10.1234/other")
        self.assertEqual(self.check()["results"][0]["error"], "jats_article_doi_mismatch")

    def test_duplicate_table_id_and_wrong_label_are_blocked(self):
        raw = self.raw
        self.raw = raw.replace(b'id="T2"', b'id="T1"')
        self.assertEqual(self.check()["results"][0]["error"], "jats_table_id_missing_or_ambiguous")
        self.raw = raw.replace(b"<label>Table 1.</label>", b"<label>Table X.</label>")
        self.assertEqual(self.check()["results"][0]["error"], "jats_table_label_mismatch")

    def test_entities_are_rejected_without_fetching_external_content(self):
        self.raw = self.raw.replace(b"<article>", b'<!DOCTYPE article [<!ENTITY x SYSTEM "file:///etc/passwd">]><article>')
        self.assertEqual(self.check()["results"][0]["error"], "jats_entity_declaration_forbidden")

    def test_utf16_cannot_bypass_entity_guard(self):
        self.raw = self.raw.decode().replace('<article>', '<!DOCTYPE article [<!ENTITY x "expanded">]><article>').encode("utf-16")
        self.assertEqual(self.check()["results"][0]["error"], "jats_utf8_required")

    def test_non_utf8_declaration_is_rejected_before_parser(self):
        self.raw = self.raw.replace(b'<?xml version="1.0"?>', b'<?xml version="1.0" encoding="iso-8859-1"?>')
        self.assertEqual(self.check()["results"][0]["error"], "jats_utf8_required")

    def test_pdf_labels_are_forbidden_and_hash_and_doi_are_required(self):
        for change in (lambda r: r["locator"].update(printed_page="1"),
                       lambda r: r.pop("source_sha256"), lambda r: r.pop("doi")):
            row = copy.deepcopy(self.row)
            change(row)
            with self.assertRaises(ValueError):
                validate_review(row)


if __name__ == "__main__":
    unittest.main()
