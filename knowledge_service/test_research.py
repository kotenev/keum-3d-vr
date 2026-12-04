import json
from pathlib import Path
import tempfile
import unittest

from concept_engine.research_registry import build_registry
from knowledge_service.research import research_index


class ResearchIndexTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "data").mkdir()
        (self.root / "data/catalog.json").write_text(json.dumps([{"id": 570}, {"id": 577}]))
        self.evidence = {
            "schema": "keum.research.index-fixture.v1",
            "readings": [{"id": "READ-1", "source_url": "https://example.org/primary",
                          "locator": "Definition 1", "read_scope": "A test fixture definition",
                          "content_read": True, "whole_work_read": False, "reading_extent": "section"}],
            "hypotheses": [{"id": "MATH-1", "kind": "mathematical_theorem",
                            "status": "proved_under_assumptions", "statement": "Test declaration",
                            "assumptions": ["Specified mathematical domain"],
                            "proof_steps": ["Declared reasoning for a synthetic schema fixture"],
                            "limitations": ["No scientific evidence is claimed"],
                            "concept_ids": [570], "source_reading_ids": ["READ-1"]}],
        }
        self.rebind()

    def rebind(self):
        (self.root / "data/evidence.json").write_text(json.dumps(self.evidence))
        manifest = build_registry(["data/evidence.json"], repository_root=self.root)
        (self.root / "data/index.json").write_text(json.dumps(manifest))

    def query(self, **kw):
        return research_index(repository_root=self.root, index_path="data/index.json", **kw)

    def test_returned_proof_keeps_assumptions_sources_and_limits(self):
        report = self.query(statement_id="MATH-1")
        statement = report["statements"][0]
        self.assertEqual(statement["assumptions"], self.evidence["hypotheses"][0]["assumptions"])
        self.assertEqual(statement["source_readings"][0]["locator"], "Definition 1")
        self.assertFalse(statement["source_readings"][0]["whole_work_read"])
        self.assertFalse(report["semantic_proof_verified"])
        self.assertFalse(report["empirical_confirmation_inferred"])
        self.assertEqual(report["canonical_promotions"], 0)

    def test_filters_return_only_explicit_links_without_semantic_expansion(self):
        self.assertEqual(self.query(concept_id=570)["statement_count"], 1)
        self.assertEqual(self.query(concept_id=577)["statement_count"], 0)
        self.assertEqual(self.query(kind="empirical_hypothesis")["statement_count"], 0)
        with self.assertRaises(KeyError):
            self.query(concept_id=999)
        with self.assertRaises(KeyError):
            self.query(statement_id="invented")
        with self.assertRaises(ValueError):
            self.query(concept_id=True)

    def test_changed_evidence_is_not_served_as_validated(self):
        path = self.root / "data/evidence.json"
        path.write_bytes(path.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            self.query()

    def test_rebound_false_empirical_approval_is_rejected(self):
        self.evidence["hypotheses"][0]["kind"] = "empirical_hypothesis"
        self.rebind()
        with self.assertRaisesRegex(ValueError, "cannot be marked proved"):
            self.query()

    def test_actual_registry_contains_full_proofs_and_no_empirical_confirmation(self):
        report = research_index(statement_id="MATH-FIB-BINET")
        self.assertEqual(report["statement_count"], 1)
        self.assertTrue(report["statements"][0]["proof_steps"])
        self.assertFalse(report["audit"]["semantic_proof_verified"])


if __name__ == "__main__":
    unittest.main()
