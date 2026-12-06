import copy
from pathlib import Path
import tempfile
import unittest

from render_bibliography_docs import OUTPUTS, prepare, render, write_or_check


class BibliographyDocumentationTests(unittest.TestCase):
    def inputs(self):
        catalog = [{"id": 1, "name": "A | B <C>", "category": "Example", "bibliography": {
            "reference_ids": ["REF-A", "REF-B"], "primary_source_verified": False,
            "scientific_evidence_for_claim": False}}]
        refs = {"count": 2, "records": [
            {"id": "REF-A", "title": "Work A", "author": "Author", "year": "2000",
             "source_type": "scientific-primary", "verification": "editor-reviewed-metadata", "url": "https://example.org/a"},
            {"id": "REF-B", "title": "Work B", "author": "Author", "year": "2001",
             "source_type": "scientific-primary", "verification": "verified-landing", "url": "https://example.org/b"},
        ]}
        p = {"id": "PAGE-A", "status": "verified", "concept_id": 1, "reference_id": "REF-A",
             "edition": "HTML version", "excerpt": "Brief passage", "statement": "An attributed statement",
             "reviewer": "Test reviewer", "scope_note": "Attribution only", "source_identity_note": "Version inspected",
             "relation": "documents_author_claim", "review_method": "ai_assisted_source_review",
             "evidence_scope": "located_passage_only", "scientific_support_for_concept": False,
             "whole_work_reviewed": False, "reviewed_at": "2026-12-03T00:00:00+00:00",
             "source_url": "https://example.org/a", "locator": {"kind": "html_section", "section": "Scope", "paragraph_hint": "First paragraph"}}
        second = {**copy.deepcopy(p), "id": "PAGE-B", "review_method": "human_source_review"}
        decisions = {"decisions": [{"left": "REF-A", "right": "REF-B", "relation": "same_work",
                                   "reason": "Confirmed same work, distinct publication", "reviewed_at": "2026-12-03",
                                   "evidence_urls": ["https://example.org/provenance"]}]}
        return catalog, refs, {"reviews": [p, second]}, decisions

    def test_metadata_passages_links_and_scientific_flags_remain_separate(self):
        state = prepare(*self.inputs())
        s = state["summary"]
        self.assertEqual(s["metadata_reviewed"], 1)
        self.assertEqual(s["located_passages"], 2)
        self.assertEqual(s["unique_source_locations"], 1)
        self.assertEqual(s["unique_pdf_pages"], 0)
        self.assertEqual(s["unique_html_sections"], 1)
        self.assertEqual(s["links_with_passages"], 1)
        self.assertEqual(s["pending_passage_links"], 1)
        self.assertEqual(s["scientific_claim_flags"], 0)
        self.assertEqual(s["primary_source_flags"], 0)
        self.assertEqual(s["human_reviewed_passages"], 1)
        self.assertEqual(s["ai_assisted_passages"], 1)
        self.assertEqual(s["provisional_works"], 1)
        self.assertEqual(s["provisional_manifestations"], 2)

    def test_generation_is_deterministic_without_mutating_sources(self):
        inputs = self.inputs()
        original = copy.deepcopy(inputs)
        first = render(prepare(*inputs))
        self.assertEqual(first, render(prepare(*inputs)))
        self.assertEqual(inputs, original)
        self.assertEqual(set(first), set(OUTPUTS))

    def test_jats_table_renders_observed_label_and_id_without_pdf_or_html_fields(self):
        inputs = self.inputs()
        row = copy.deepcopy(inputs[2]["reviews"][0])
        row.update(id="JATS-TABLE", doi="10.1234/fixture", source_sha256="a" * 64)
        row["locator"] = {"kind": "jats_table", "section": "Table 1.", "table_id": "T1", "table_label": "Table 1."}
        inputs[2]["reviews"] = [row]
        state = prepare(*inputs)
        self.assertEqual(state["summary"]["unique_jats_tables"], 1)
        rendered = render(state)["bibliography-coverage-audit.md"]
        self.assertIn("JATS: Table 1.; ID T1", rendered)
        self.assertIn("Различные проверенные JATS-таблицы | 1", rendered)

    def test_check_reports_stale_without_writing(self):
        rendered = render(prepare(*self.inputs()))
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "docs"
            self.assertEqual(set(write_or_check(rendered, out, check=True)), set(OUTPUTS))
            self.assertFalse(out.exists())
            write_or_check(rendered, out)
            self.assertEqual(write_or_check(rendered, out, check=True), [])
            path = out / OUTPUTS[0]
            path.write_text("stale", encoding="utf-8")
            self.assertEqual(write_or_check(rendered, out, check=True), [OUTPUTS[0]])
            self.assertEqual(path.read_text(encoding="utf-8"), "stale")

    def test_index_preserves_exact_source_links_and_escapes_cells(self):
        index = render(prepare(*self.inputs()))["references-by-concept.md"]
        self.assertIn("[REF-A], [REF-B]", index)
        self.assertIn("[REF-A]: <https://example.org/a>", index)
        self.assertIn("A &#124; B &lt;C&gt;", index)
        self.assertIn('id="concept-1"', index)

    def test_stale_reference_or_fake_verified_passage_fails_closed(self):
        inputs = self.inputs()
        inputs[0][0]["bibliography"]["reference_ids"].append("MISSING")
        with self.assertRaisesRegex(ValueError, "unknown reference"):
            prepare(*inputs)
        inputs = self.inputs()
        inputs[2]["reviews"][0]["review_method"] = "ocr_match"
        with self.assertRaisesRegex(ValueError, "not a source review"):
            prepare(*inputs)
