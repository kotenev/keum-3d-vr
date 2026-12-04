import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from concept_engine.research_registry import build_registry, validate_registry


class ResearchRegistryTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        (self.root / "data").mkdir()
        self.write("data/catalog.json", [{"id": 570}, {"id": 576}])
        self.evidence = {
            "schema": "keum.research.fixture-evidence.v1",
            "readings": [{"id": "READ-1", "source_url": "https://example.org/primary",
                "locator": "Section 2, definition 1", "read_scope": "Selected definition only",
                "content_read": True, "whole_work_read": False, "reading_extent": "section"}],
            "hypotheses": [{"id": "MATH-1", "kind": "mathematical_theorem", "status": "proved_under_assumptions",
                "statement": "A unit-test mathematical declaration", "assumptions": ["Specified mathematical domain"],
                "proof_steps": ["A declared derivation; the validator must not certify its mathematical truth"],
                "limitations": ["Synthetic test of structural validation only"],
                "concept_ids": [570], "source_reading_ids": ["READ-1"]}],
            "computational_verification": {"report": {"all_finite_checks_pass": True,
                "finite_checks_are_universal_proof": False}},
            "canonical_mutations": {"catalog": False, "normalized_claims": False},
        }
        self.write("data/evidence.json", self.evidence)
        self.index = build_registry(["data/evidence.json"], repository_root=self.root)

    def write(self, name, value):
        (self.root / name).write_text(json.dumps(value) + "\n")

    def rebind(self):
        self.write("data/evidence.json", self.evidence)
        self.index = build_registry(["data/evidence.json"], repository_root=self.root)

    def check(self):
        return validate_registry(self.index, repository_root=self.root)

    def empirical(self):
        hypothesis = self.evidence["hypotheses"][0]
        hypothesis.update(kind="empirical_hypothesis", status="proposed_not_tested", proof_steps=[],
            predictions=["An effect above a prespecified threshold"], falsifiers=["A complete cohort below the threshold"],
            protocol={"design": "Prospective fixed cohort with independent observations"},
            observed_results={"status": "not_run", "n_observed_plants": 0})
        return hypothesis

    def test_valid_bound_structure_never_reports_semantic_proof(self):
        before = copy.deepcopy(self.index)
        report = self.check()
        self.assertEqual(self.index, before)
        self.assertEqual((report["readings"], report["hypotheses"]), (1, 1))
        self.assertTrue(report["structural_validation_only"])
        self.assertFalse(report["semantic_proof_verified"])
        self.assertFalse(report["source_content_revalidated"])
        self.assertEqual(report["canonical_promotions"], 0)
        self.assertEqual(report["empirical_hypotheses_proven"], 0)

    def test_exact_byte_changes_fail_even_if_json_semantics_are_identical(self):
        path = self.root / "data/evidence.json"
        path.write_bytes(path.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "exact-byte SHA-256 mismatch"):
            self.check()
        self.rebind()
        self.write("data/catalog.json", [{"id": 570}, {"id": 576}, {"id": 999}])
        with self.assertRaisesRegex(ValueError, "Catalog exact-byte SHA-256 mismatch"):
            self.check()

    def test_rebound_input_still_rejects_missing_locator_or_scope(self):
        for key in ("locator", "read_scope", "source_url"):
            original = self.evidence["readings"][0].pop(key)
            self.rebind()
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.check()
            self.evidence["readings"][0][key] = original

    def test_unknown_and_blocked_readings_cannot_support_a_hypothesis(self):
        self.evidence["hypotheses"][0]["source_reading_ids"] = ["READ-MISSING"]
        self.rebind()
        with self.assertRaisesRegex(ValueError, "unknown or blocked reading"):
            self.check()
        self.evidence["blocked_readings"] = [{"id": "READ-MISSING", "source_url": "https://example.org/blocked",
            "locator": "Requested section, unavailable", "content_read": False, "whole_work_read": False}]
        self.rebind()
        with self.assertRaisesRegex(ValueError, "unknown or blocked reading"):
            self.check()

    def test_duplicate_ids_across_files_and_duplicate_file_paths_fail(self):
        self.write("data/second.json", self.evidence)
        self.index = build_registry(["data/evidence.json", "data/second.json"], repository_root=self.root)
        with self.assertRaisesRegex(ValueError, "Duplicate research ID"):
            self.check()
        self.index = build_registry(["data/evidence.json", "data/evidence.json"], repository_root=self.root)
        with self.assertRaisesRegex(ValueError, "Duplicate evidence file"):
            self.check()

    def test_concept_references_are_validated_without_forcing_a_link(self):
        for ids in ([999], [True], [570, 570]):
            self.evidence["hypotheses"][0]["concept_ids"] = ids
            self.rebind()
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                self.check()
        self.evidence["hypotheses"][0]["concept_ids"] = []
        self.rebind()
        self.assertEqual(self.check()["hypotheses"], 1)

    def test_empirical_proposal_cannot_be_labelled_proved(self):
        hypothesis = self.empirical()
        self.rebind()
        self.assertEqual(self.check()["empirical_proposals_not_run"], 1)
        for status in ("proved", "proved_under_assumptions", "empirical_proven", "supported_in_scope"):
            hypothesis["status"] = status
            self.rebind()
            with self.subTest(status=status), self.assertRaisesRegex(ValueError, "empirical proposals cannot be marked proved"):
                self.check()

    def test_empirical_protocol_requires_predictions_falsifiers_and_not_run(self):
        hypothesis = self.empirical()
        for key in ("predictions", "falsifiers", "protocol", "observed_results"):
            original = hypothesis.pop(key)
            self.rebind()
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.check()
            hypothesis[key] = original
        for change in ({"status": "completed"}, {"value": 0.9}, {"data": [1, 2]}, {"n_observed_plants": 12}):
            original = copy.deepcopy(hypothesis["observed_results"])
            hypothesis["observed_results"].update(change)
            self.rebind()
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.check()
            hypothesis["observed_results"] = original

    def test_theorems_and_counterexamples_need_assumptions_and_proof_steps(self):
        hypothesis = self.evidence["hypotheses"][0]
        for kind in ("mathematical_theorem", "mathematical_counterexample"):
            hypothesis["kind"] = kind
            for key in ("assumptions", "limitations", "proof_steps"):
                original = hypothesis.pop(key)
                self.rebind()
                with self.subTest(kind=kind, key=key), self.assertRaises(ValueError):
                    self.check()
                hypothesis[key] = original

    def test_finite_checks_cannot_masquerade_as_universal_proof(self):
        report = self.evidence["computational_verification"]["report"]
        report["finite_checks_are_universal_proof"] = True
        self.rebind()
        with self.assertRaisesRegex(ValueError, "universal-proof"):
            self.check()
        report["finite_checks_are_universal_proof"] = False
        report["status"] = "proved_under_assumptions"
        self.rebind()
        with self.assertRaisesRegex(ValueError, "finite checks cannot"):
            self.check()

    def test_partial_reading_cannot_be_promoted_to_a_whole_work(self):
        reading = self.evidence["readings"][0]
        reading["whole_work_read"] = True
        self.rebind()
        with self.assertRaisesRegex(ValueError, "partial or unspecified scope"):
            self.check()
        reading.pop("reading_extent")
        self.rebind()
        with self.assertRaisesRegex(ValueError, "partial or unspecified scope"):
            self.check()
        reading.update(reading_extent="full_work", read_scope="All pages of the identified article", publication_type="journal-article")
        self.rebind()
        self.assertEqual(self.check()["whole_works_reported_read"], 1)
        self.assertEqual(self.check()["full_articles_reported_read"], 1)
        reading["whole_work_read"] = False
        self.rebind()
        with self.assertRaisesRegex(ValueError, "declares full_work"):
            self.check()

    def test_full_supplement_does_not_inflate_full_article_count(self):
        reading = self.evidence["readings"][0]
        reading.update(whole_work_read=True, reading_extent="full_work",
                       publication_type="supplementary-material",
                       read_scope="All pages of the separately identified supplement PDF")
        self.rebind()
        report = self.check()
        self.assertEqual(report["full_readings"], 1)
        self.assertEqual(report["full_articles_reported_read"], 0)
        self.assertEqual(report["full_supplementary_documents_reported_read"], 1)

    def test_nested_canonical_and_scientific_promotions_are_rejected(self):
        for key, value in (("scientific_verified", True), ("primary_verified", "false"),
                           ("scientific_evidence_for_claim", 1), ("primary_source_verified", True)):
            self.evidence["extra"] = {"nested": [{key: value}]}
            self.rebind()
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "cannot promote"):
                self.check()
        self.evidence.pop("extra")
        self.evidence["canonical_mutations"]["catalog"] = True
        self.rebind()
        with self.assertRaisesRegex(ValueError, "only false flags"):
            self.check()

    def test_self_contained_proof_requires_explicit_source_basis(self):
        hypothesis = self.evidence["hypotheses"][0]
        hypothesis["source_reading_ids"] = []
        self.rebind()
        with self.assertRaisesRegex(ValueError, "explicit self-contained"):
            self.check()
        hypothesis.update(source_basis="self_contained_derivation", source_note="No external publication is claimed as proof")
        self.rebind()
        self.assertEqual(self.check()["hypotheses"], 1)

    def test_artifacts_are_pinned_in_addition_to_evidence_json(self):
        source = self.root / "data/table.json"
        source.write_bytes(b'{"values":[1,2]}\n')
        self.evidence["artifacts"] = {"data/table.json": {"sha256": hashlib.sha256(source.read_bytes()).hexdigest()}}
        self.rebind()
        self.assertEqual(self.check()["artifacts_checked"], 1)
        source.write_bytes(b'{"values":[1,3]}\n')
        with self.assertRaisesRegex(ValueError, "Evidence artifact exact-byte"):
            self.check()

    def test_duplicate_json_keys_and_path_traversal_fail_closed(self):
        path = self.root / "data/evidence.json"
        raw = path.read_bytes().strip()[:-1] + b',"readings":[]}\n'
        path.write_bytes(raw)
        self.index = build_registry(["data/evidence.json"], repository_root=self.root)
        with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
            self.check()
        self.index["evidence_files"][0]["path"] = "data/../../outside.json"
        with self.assertRaisesRegex(ValueError, "without traversal"):
            self.check()

    def test_circular_declared_proof_dependencies_fail(self):
        first = self.evidence["hypotheses"][0]
        second = copy.deepcopy(first)
        second.update(id="MATH-2", depends_on=["MATH-1"])
        first["depends_on"] = ["MATH-2"]
        self.evidence["hypotheses"].append(second)
        self.rebind()
        with self.assertRaisesRegex(ValueError, "Circular declared proof"):
            self.check()

    def test_nonfinite_json_constants_and_overflowed_exponents_fail(self):
        original = (self.root / "data/evidence.json").read_bytes().strip()[:-1]
        for token in (b"NaN", b"Infinity", b"1e309", b"-1e309"):
            (self.root / "data/evidence.json").write_bytes(original + b',"threshold":' + token + b'}\n')
            self.index = build_registry(["data/evidence.json"], repository_root=self.root)
            with self.subTest(token=token), self.assertRaisesRegex(ValueError, "nonfinite JSON"):
                self.check()


if __name__ == "__main__":
    unittest.main()
