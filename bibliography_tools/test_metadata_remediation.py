"""Negative tests for the metadata replay boundary, not scientific validation."""
import contextlib
import copy
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bibliography_tools import metadata_remediation as mr
from concept_engine.metadata_conflicts import digest


class MetadataRemediationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = mr.ROOT
        cls.directory = cls.root / mr.DIRECTORY
        cls.baseline = mr.read_json(cls.directory.parent / "baseline/metadata-conflicts.json.gz")
        cls.ledger, cls.decisions, cls.supersessions = mr.load_ledger()
        cls.findings = {f["conflict_id"]: f for f in cls.baseline["findings"]}

    def test_baseline_replay_has_no_scientific_or_human_promotion(self):
        after, audit = mr.apply_remediation(self.baseline)
        expected = mr.read_json(self.directory / "after.json.gz")
        self.assertEqual(digest(after), digest(expected))
        self.assertEqual(audit["counts"]["before"], 913)
        self.assertEqual(audit["counts"]["stale"], 0)
        self.assertEqual(audit["counts"]["applied"], len(self.decisions))
        self.assertEqual(digest(after["observations"]), digest(self.baseline["observations"]))
        for key in ("human_reviews_added", "claims_promoted", "canonical_records_changed", "doi_merges"):
            self.assertEqual(audit[key], 0)
        self.assertIsNone(after["summary"]["independent_work_count"])

    def test_new_provider_assertion_reopens_decision(self):
        decision = next(d for d in self.decisions if d["verification"]["type"] == "publisher_deposited_identity_review")
        finding = copy.deepcopy(self.findings[decision["conflict_id"]])
        added = copy.deepcopy(finding["observed_values"][0])
        added["source_identity"] = "https://example.invalid/new-unreviewed-observation"
        finding["observed_values"].append(added)
        with self.assertRaisesRegex(ValueError, "field_observations_changed"):
            mr.verify_identity_resolution(decision, finding)

    def test_equivalent_round_number_encodings_are_not_distinct(self):
        decision = next(d for d in self.decisions if d["verification"].get("outcome") == "distinct_peer_review_rounds")
        finding = self.findings[decision["conflict_id"]]
        pair = {d["doi"]: {"type": "peer-review", "review": {"revision-round": round_value,
                        "running-number": "E1V1", "type": "editor-report"},
                        "relation": {"is-review-of": [{"id-type": "doi", "id": "10.1111/ejn.70369"}]}}
                for d, round_value in zip(decision["verification"]["doi_records"], [1, "01"])}
        with patch.object(mr, "_snapshot_pair", return_value=pair):
            with self.assertRaisesRegex(ValueError, "peer_review_round_relation_invalid"):
                mr.verify_identity_resolution(decision, finding)

    def test_missing_explicit_relation_is_not_replaced_by_title_similarity(self):
        decision = next(d for d in self.decisions if d["verification"].get("outcome") in mr.RELATION_OUTCOMES)
        finding = self.findings[decision["conflict_id"]]
        pair = {d["doi"]: {"title": ["Same title"], "relation": {}} for d in decision["verification"]["doi_records"]}
        with patch.object(mr, "_snapshot_pair", return_value=pair):
            with self.assertRaisesRegex(ValueError, "explicit_doi_relation_missing"):
                mr.verify_identity_resolution(decision, finding)

    def test_container_edition_cannot_be_borrowed_from_unrelated_parent(self):
        decision = copy.deepcopy(next(d for d in self.decisions if d["verification"].get("outcome") == "distinct_container_editions"))
        decision["verification"]["primary_records"][0]["parent_doi"] = "10.1007/unrelated-book"
        with self.assertRaisesRegex(ValueError, "chapter_container_relation_missing"):
            mr.verify_identity_resolution(decision, self.findings[decision["conflict_id"]])

    def test_datacite_relation_requires_exact_deposit_digest(self):
        decision = copy.deepcopy(next(d for d in self.decisions if d["verification"].get("alternate_snapshot")))
        claim = next(x for x in decision["verification"]["doi_records"] if x.get("provider") == "datacite")
        claim["attributes_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "datacite_snapshot_identity_or_digest_invalid"):
            mr.verify_identity_resolution(decision, self.findings[decision["conflict_id"]])

    def test_editorial_note_cannot_be_substituted_or_fabricated(self):
        decision = copy.deepcopy(next(d for d in self.decisions if d["verification"]["type"] == "explicit_editorial_review"))
        finding = self.findings[decision["conflict_id"]]
        other = next(d for d in self.decisions if d["verification"]["type"] == "explicit_editorial_review" and d["conflict_id"] != decision["conflict_id"])
        for invalid in ("nonexistent-note", other["conflict_id"]):
            decision["verification"]["note_conflict_id"] = invalid
            with self.subTest(note=invalid), self.assertRaisesRegex(ValueError, "editorial_note_identity_mismatch"):
                mr.verify_editorial_note(decision, finding)
        decision["verification"]["note_conflict_id"] = decision["conflict_id"]
        decision["selected_value"] = "not-the-reviewed-value"
        with self.assertRaisesRegex(ValueError, "editorial_note_decision_mismatch"):
            mr.verify_editorial_note(decision, finding)

    def test_withdrawal_supersession_is_bound_to_immutable_history(self):
        self.assertEqual(len(self.supersessions), 1)
        row = next(iter(self.supersessions.values()))
        self.assertEqual(digest(row["historical_decision"]), row["old_decision_sha256"])
        self.assertEqual(digest(row["historical_withdrawal"]), row["withdrawal_sha256"])
        changed = copy.deepcopy(self.ledger)
        changed["supersessions"][0]["old_decision_sha256"] = "0" * 64
        with tempfile.TemporaryDirectory(dir=self.root / "build") as temporary:
            path = Path(temporary) / "ledger.json"
            path.write_text(json.dumps(changed))
            with self.assertRaisesRegex(ValueError, "supersession_hash_or_identity_mismatch"):
                mr.load_ledger(self.root, str(path.relative_to(self.root)))

    def test_duplicate_active_decision_is_rejected(self):
        registry = mr.read_json(self.directory / "active-resolutions.json")
        registry["decisions"].append(registry["decisions"][0])
        changed = copy.deepcopy(self.ledger)
        with tempfile.TemporaryDirectory(dir=self.root / "build") as temporary:
            registry_path = Path(temporary) / "active.json"
            registry_path.write_text(json.dumps(registry))
            changed["active_registry"] = {"path": str(registry_path.relative_to(self.root)),
                                          "sha256": mr.hashlib.sha256(registry_path.read_bytes()).hexdigest()}
            ledger_path = Path(temporary) / "ledger.json"
            ledger_path.write_text(json.dumps(changed))
            with self.assertRaisesRegex(ValueError, "duplicate_active_decision"):
                mr.load_ledger(self.root, str(ledger_path.relative_to(self.root)))

    def test_existing_stale_gate_is_preserved(self):
        decision = self.decisions[0]
        finding = copy.deepcopy(self.findings[decision["conflict_id"]])
        finding["status"] = "resolution_stale"
        finding["resolution"] = {"status": "stale", "reason": "existing_stale_probe"}
        report = {**self.baseline, "findings": [finding], "original_flagged_candidates": [],
                  "summary": {**self.baseline["summary"], "stale_resolutions": 1}}
        after, audit = mr.apply_remediation(report)
        self.assertEqual(after["summary"]["stale_resolutions"], 1)
        self.assertEqual(after["findings"][0]["resolution"]["reason"], "existing_stale_probe")
        self.assertIn("existing_stale_preserved", [d["status"] for d in audit["decisions"]])

    def test_cli_rejects_input_output_symlink_and_hardlink_aliases(self):
        with tempfile.TemporaryDirectory(dir=self.root / "build") as temporary:
            path = Path(temporary) / "input.json"
            path.write_text(json.dumps(self.baseline))
            alias = Path(temporary) / "alias.json"
            symlink = Path(temporary) / "symlink.json"
            os.link(path, alias)
            symlink.symlink_to(path)
            original = path.read_bytes()
            for output in (path, alias, symlink):
                with self.subTest(output=output.name), contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as caught:
                        mr.main(["--input", str(path), "--output", str(output)])
                    self.assertEqual(caught.exception.code, 2)
                self.assertEqual(path.read_bytes(), original)

    def test_cli_rejects_same_output_and_report_and_evidence_overwrite(self):
        baseline_path = self.directory.parent / "baseline/metadata-conflicts.json.gz"
        with tempfile.TemporaryDirectory(dir=self.root / "build") as temporary:
            output = Path(temporary) / "output.json"
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
                mr.main(["--input", str(baseline_path), "--output", str(output), "--report", str(output)])
            self.assertEqual(caught.exception.code, 2)
            self.assertFalse(output.exists())
            evidence = self.directory / "publisher-evidence.json"
            original = evidence.read_bytes()
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
                mr.main(["--input", str(baseline_path), "--output", str(evidence)])
            self.assertEqual(caught.exception.code, 2)
            self.assertEqual(evidence.read_bytes(), original)

    def test_cli_invalid_input_exits_two_without_creating_output(self):
        with tempfile.TemporaryDirectory(dir=self.root / "build") as temporary:
            source = Path(temporary) / "broken.json"
            target = Path(temporary) / "output.json"
            source.write_text("{invalid-json")
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
                mr.main(["--input", str(source), "--output", str(target)])
            self.assertEqual(caught.exception.code, 2)
            self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
