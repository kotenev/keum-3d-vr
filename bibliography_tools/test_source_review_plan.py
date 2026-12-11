import copy
import json
from pathlib import Path
import tempfile
import unittest

from bibliography_tools import source_review_plan as plan


class SourceReviewPlanTests(unittest.TestCase):
    def setUp(self):
        self.catalog = [{"id": 1, "name": "A", "bibliography": {"reference_ids": ["R1", "R2"]}},
                        {"id": 2, "name": "B", "bibliography": {"reference_ids": ["R1"]}}]
        self.refs = {"count": 2, "records": [{"id": rid, "title": "Shared title", "url": "https://example.org/source",
                                             "doi": "10.1234/shared", "verification": "editor-reviewed-metadata"}
                                            for rid in ("R1", "R2")]}
        self.passages = {"schema": "keum.page-attributions.v1", "reviews": []}

    def build(self):
        return plan.build(self.catalog, self.refs, self.passages)

    def test_grouping_reduces_repeat_reading_without_merging_shared_dois(self):
        result = self.build()
        self.assertEqual(result["summary"]["unlocalized_pairs"], 3)
        self.assertEqual(result["summary"]["source_reading_groups"], 2)
        self.assertEqual([r["reference_id"] for r in result["records"]], ["R1", "R2"])
        self.assertEqual([r["pending_pair_count"] for r in result["records"]], [2, 1])
        self.assertEqual(result["summary"]["new_passages_located"], 0)
        self.assertEqual(result["summary"]["human_reviews_created"], 0)

    def test_located_ai_passage_removes_only_its_own_pair(self):
        self.passages["reviews"] = [{
            "id": "PAGE-R-1", "status": "verified", "reference_id": "R1", "concept_id": 1,
            "doi": "10.1234/shared", "edition": "First edition 2020", "excerpt": "a located passage",
            "statement": "A narrow proposition", "reviewer": "Test reviewer", "reviewed_at": "2026-12-03T12:00:00Z",
            "review_method": "ai_assisted_source_review", "relation": "scientific_comparison", "scope_note": "Comparison only",
            "source_identity_note": "Title and DOI matched", "source_url": "https://example.org/article.pdf",
            "source_sha256": "a" * 64, "evidence_scope": "located_passage_only", "scientific_support_for_concept": False,
            "whole_work_reviewed": False, "visual_locator_checked": True,
            "locator": {"kind": "pdf_page", "pdf_page_index": 0, "pdf_page_count": 6,
                        "printed_page": "1", "section": "Introduction"}}]
        result = self.build()
        self.assertEqual(result["summary"]["located_pairs"], 1)
        self.assertEqual(result["summary"]["unlocalized_pairs"], 2)
        first = result["records"][0]
        self.assertEqual(first["existing_passage_ids"], ["PAGE-R-1"])
        self.assertEqual(first["pending_pairs"][0]["concept_id"], 2)
        self.assertEqual(result["summary"]["scientific_claims_approved"], 0)

    def test_duplicate_links_and_unknown_refs_cannot_inflate_workload(self):
        for ids in (["R1", "R1"], ["R9"]):
            with self.subTest(ids=ids):
                self.catalog[0]["bibliography"]["reference_ids"] = ids
                with self.assertRaises(ValueError):
                    self.build()

    def test_tampered_zero_backlog_is_rejected_after_manifest_rehash(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for path, value in zip(plan.INPUTS, (self.catalog, self.refs, self.passages)):
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(plan.encoded(value))
            output = root / "out"
            plan.prepare(output, root)
            self.assertEqual(plan.verify(output, root)["unlocalized_pairs"], 3)
            data = json.loads((output / "plan.json").read_bytes())
            data["summary"]["unlocalized_pairs"] = 0
            data["records"] = []
            raw = plan.encoded(data)
            (output / "plan.json").write_bytes(raw)
            manifest = json.loads((output / "manifest.json").read_bytes())
            manifest["files"]["plan.json"] = {"sha256": plan.sha(raw), "bytes": len(raw)}
            (output / "manifest.json").write_bytes(plan.encoded(manifest))
            with self.assertRaisesRegex(ValueError, "does not reproduce"):
                plan.verify(output, root)


if __name__ == "__main__":
    unittest.main()
