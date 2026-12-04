import json
from pathlib import Path
import tempfile
import unittest
from page_review import audit, passage_text_matches, make_excerpt_digest, queue, validate_review, validate_reviews, write_generated

ROOT = Path(__file__).resolve().parents[1]


def example():
    return {
        "id": "PAGE-R-1", "status": "verified", "reference_id": "R", "concept_id": 1,
        "edition": "First edition 2020", "excerpt": "a located passage", "statement": "A narrow proposition",
        "reviewer": "Test reviewer", "reviewed_at": "2026-12-03T12:00:00Z",
        "review_method": "ai_assisted_source_review", "relation": "scientific_comparison",
        "scope_note": "Comparison only", "source_identity_note": "Title and DOI matched",
        "source_url": "https://example.org/article.pdf", "source_sha256": "a" * 64,
        "evidence_scope": "located_passage_only", "scientific_support_for_concept": False,
        "whole_work_reviewed": False, "visual_locator_checked": True,
        "locator": {"kind": "pdf_page", "pdf_page_index": 0, "pdf_page_count": 6,
                    "printed_page": "1301", "section": "Introduction"}}


CATALOG = [{"id": 1, "name": "A", "bibliography": {"reference_ids": ["R"]}},
           {"id": 2, "name": "B", "bibliography": {"reference_ids": ["R"]}}]
REFS = [{"id": "R", "title": "Reference", "url": "https://example.org", "verification": "editor-reviewed-metadata"}]


class PageReviewTests(unittest.TestCase):
    def test_metadata_alone_never_clears_tasks(self):
        rows = queue(CATALOG, REFS)
        self.assertTrue(all(x["status"] == "pending_full_text_review" for x in rows))
        self.assertEqual(audit(CATALOG, REFS, [example()])["links_with_passages"], 1)
        self.assertEqual(audit(CATALOG, REFS, [example()])["pending_links"], 1)
        self.assertEqual(audit(CATALOG, REFS, [example()])["scientific_claims_approved_by_this_audit"], 0)

    def test_multiple_attributions_do_not_inflate_pages_read(self):
        first = example()
        second = dict(first, id="PAGE-R-2", concept_id=2,
                      source_url="https://mirror.example.org/the-same-bytes.pdf")
        report = audit(CATALOG, REFS, [first, second])
        self.assertEqual(report["located_passages"], 2)
        self.assertEqual(report["links_with_passages"], 2)
        self.assertEqual(report["unique_source_locations"], 1)
        self.assertEqual(report["unique_pdf_pages"], 1)
        self.assertEqual(report["references_with_passages"], 1)

    def test_malformed_pdf_locator_rejected(self):
        for field, value in [("pdf_page_index", -1), ("pdf_page_index", True), ("pdf_page_index", 6),
                             ("pdf_page_count", 0), ("printed_page", None), ("section", "")]:
            with self.subTest(field=field, value=value):
                row = example(); row["locator"][field] = value
                with self.assertRaises(ValueError): validate_review(row)
        row = example(); row.pop("locator"); row["page"] = "somewhere"
        with self.assertRaises(ValueError): validate_review(row)

    def test_html_has_section_not_invented_page(self):
        row = example(); row["locator"] = {"kind": "html_section", "section": "Definition", "paragraph_hint": "First paragraph"}
        self.assertTrue(validate_review(row))
        row["locator"]["printed_page"] = "1"
        with self.assertRaises(ValueError): validate_review(row)

    def test_ocr_and_automatic_scientific_promotion_rejected(self):
        for field, value in [("review_method", "ocr"), ("source_sha256", "not-a-hash"),
                             ("visual_locator_checked", False), ("scientific_support_for_concept", True),
                             ("whole_work_reviewed", True), ("reviewed_at", "2026-12-03"),
                             ("source_url", "https://user:password@example.org"), ("excerpt", []),
                             ("evidence_scope", "whole_theory")]:
            with self.subTest(field=field):
                row = example(); row[field] = value
                with self.assertRaises(ValueError): validate_review(row)

    def test_unknown_reference_and_unlinked_pair(self):
        row = example(); row["reference_id"] = "missing"
        with self.assertRaises(ValueError): validate_review(row, CATALOG, REFS)
        row = example(); row["concept_id"] = 999
        with self.assertRaises(ValueError): validate_review(row, CATALOG, REFS)
        refs = [dict(REFS[0], doi="10.1234/registered")]
        row = example(); row["doi"] = "10.1234/other"
        with self.assertRaises(ValueError): validate_review(row, CATALOG, refs)

    def test_duplicate_ids_rejected_not_silently_overwritten(self):
        with self.assertRaises(ValueError): validate_reviews([example(), example()])

    def test_exact_quote_check_is_not_approval(self):
        row = example(); row["status"] = "pending_full_text_review"
        row["excerpt"] = "the pattern"
        self.assertTrue(passage_text_matches(row, "text: the pat-\ntern appeared"))
        self.assertFalse(passage_text_matches(row, "a different proposition"))
        self.assertEqual(row["status"], "pending_full_text_review")

    def test_committed_sources_pass_registry_validation(self):
        catalog = json.loads((ROOT / "data/catalog.json").read_text())
        refs = json.loads((ROOT / "data/references.json").read_text())
        rows = json.loads((ROOT / "data/page_attributions.json").read_text())["reviews"]
        report = audit(catalog, refs, rows)
        self.assertGreaterEqual(report["located_passages"], 4)
        self.assertGreaterEqual(report["locator_types"].get("html_section", 0), 2)
        self.assertGreaterEqual(report["locator_types"].get("pdf_page", 0), 2)

    def test_digest_anchor_checks_exact_words_without_republishing_excerpt(self):
        row = example()
        row.pop("excerpt")
        row["excerpt_digest"] = make_excerpt_digest("a located pattern")
        self.assertTrue(validate_review(row,CATALOG,REFS))
        self.assertTrue(passage_text_matches(row,"Prefix a located pat-\ntern suffix"))
        self.assertFalse(passage_text_matches(row,"a similar pattern"))
        self.assertFalse(passage_text_matches(row,"a located patterning"))
        self.assertNotIn("a located pattern",json.dumps(row))
        self.assertEqual(row["scientific_support_for_concept"],False)

    def test_digest_anchor_is_not_an_alternative_to_source_provenance(self):
        row = example(); row.pop("excerpt")
        row["excerpt_digest"] = make_excerpt_digest("a located passage")
        for field in ["source_sha256","edition","statement"]:
            invalid = dict(row); invalid.pop(field)
            with self.subTest(field=field),self.assertRaises(ValueError):
                validate_review(invalid)

    def test_invalid_or_ambiguous_digest_anchors_are_rejected(self):
        base = example(); base.pop("excerpt")
        good = make_excerpt_digest("a located passage")
        for change in [{"word_count":True},{"word_count":0},{"word_count":41},{"method":"fuzzy"},{"sha256":"bad"},{"extra":1}]:
            row = {**base,"excerpt_digest":{**good,**change}}
            with self.subTest(change=change),self.assertRaises(ValueError): validate_review(row)
        with self.assertRaises(ValueError): validate_review({**example(),"excerpt_digest":good})
        with self.assertRaises(ValueError): make_excerpt_digest("")

    def test_idempotent_regeneration_and_explicit_refresh(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "queue.json"
            rows = queue(CATALOG, REFS)
            write_generated([(output, rows)])
            original = output.stat().st_mtime_ns
            write_generated([(output, rows)])
            self.assertEqual(output.stat().st_mtime_ns, original)
            updated = queue(CATALOG, REFS, [example()])
            with self.assertRaises(ValueError): write_generated([(output, updated)])
            self.assertEqual(json.loads(output.read_text()), rows)
            write_generated([(output, updated)], refresh=True)
            self.assertEqual(json.loads(output.read_text()), updated)

    def test_refresh_protects_inputs_editorial_fields_and_output_aliases(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); ledger = root / "reviews.json"
            ledger.write_text('{"reviews": []}')
            with self.assertRaises(ValueError): write_generated([(ledger, [])], [ledger], refresh=True)
            output = root / "queue.json"; rows = queue(CATALOG, REFS)
            write_generated([(output, rows)])
            editorial = json.loads(output.read_text()); editorial[0]["reviewer_note"] = "Keep this"
            output.write_text(json.dumps(editorial))
            with self.assertRaises(ValueError): write_generated([(output, rows)], refresh=True)
            self.assertIn("reviewer_note", json.loads(output.read_text())[0])
            with self.assertRaises(ValueError): write_generated([(output, rows), (root / "." / "queue.json", rows)])


if __name__ == "__main__":
    unittest.main()
