"""Regress the real scheduled-run drift and reject unreviewed replacements."""
import copy
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from concept_engine.metadata_conflicts import (
    ROOT, apply_resolutions, field_evidence_digest,
)
from validation.replay_metadata_drift import MANIFEST, replay, verified_inputs


class MetadataDriftReviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.summary, cls.before, cls.after = replay()
        cls.manifest = json.loads((ROOT / MANIFEST).read_text())
        cls.active = json.loads((ROOT / cls.manifest["active_registry"]).read_text())
        # Isolate this decision for mutation tests. The complete replay above
        # separately validates the unrelated withdrawal against its base ledger.
        cls.byline_ledger = {"schema": cls.active["schema"], "decisions": cls.active["decisions"]}
        cls.cid = cls.manifest["target"]["conflict_id"]
        cls.finding = next(row for row in cls.after["findings"] if row["conflict_id"] == cls.cid)

    def test_exact_failed_snapshot_is_preserved_and_only_new_review_resolves_it(self):
        self.assertEqual(self.summary["status"], "passed")
        self.assertEqual(self.summary["source_run"]["conclusion"], "failure")
        before = next(row for row in self.before["findings"] if row["conflict_id"] == self.cid)
        self.assertEqual(before["status"], "resolution_stale")
        self.assertEqual(before["resolution"]["reason"], "field_observations_changed")
        self.assertEqual(self.finding["status"], "resolved")
        self.assertEqual(self.finding["selected_value"][3], "Nick Arce")
        self.assertEqual(self.summary["after"]["metadata_gate"]["problems"], [])
        self.assertEqual(self.after["summary"]["stale_resolutions"], 0)
        self.assertEqual(self.after["summary"]["canonical_records_changed"], 0)
        self.assertEqual(self.after["summary"]["claims_promoted"], 0)
        self.assertFalse(self.summary["new_online_provider_run"])
        self.assertFalse(self.summary["independent_human_validation"])
        self.assertFalse(self.finding["resolution"]["validation"]["raw_source_revalidated"])
        self.assertEqual(self.active["decisions"][0]["reviewer_kind"], "ai")

    def test_further_name_order_source_or_contributor_drift_reopens_the_review(self):
        for change in ("name", "order", "new_contributor", "source"):
            with self.subTest(change=change):
                finding = copy.deepcopy(self.finding)
                observed = next(row for row in finding["observed_values"]
                                if row["provider"] == "openalex" and
                                "nicholas n arce" in row["normalized"])
                if change == "name":
                    observed["value"][3] = "Unreviewed Author"
                    observed["normalized"][3] = "unreviewed author"
                elif change == "order":
                    observed["value"] = list(reversed(observed["value"]))
                    observed["normalized"] = list(reversed(observed["normalized"]))
                elif change == "new_contributor":
                    observed["value"].append("Additional Person")
                    observed["normalized"].append("additional person")
                else:
                    observed["source_identity"] = "https://openalex.org/UNREVIEWED"
                finding["evidence_sha256"] = field_evidence_digest(finding["observed_values"])
                rows, _ = apply_resolutions([finding], self.byline_ledger,
                                             evidence_mode="pinned_metadata_extraction")
                self.assertEqual(rows[0]["status"], "resolution_stale")
                self.assertEqual(rows[0]["resolution"]["reason"], "field_observations_changed")

    def test_new_review_cannot_select_an_unpublished_profile_name(self):
        ledger = copy.deepcopy(self.byline_ledger)
        ledger["decisions"][0]["selected_value"][3] = "Nicholas N. Arce"
        rows, _ = apply_resolutions([copy.deepcopy(self.finding)], ledger,
                                     evidence_mode="pinned_metadata_extraction")
        self.assertEqual(rows[0]["status"], "resolution_stale")
        self.assertEqual(rows[0]["resolution"]["reason"], "publisher_review_selected_value_not_supported")

    def test_changed_review_evidence_or_predecessor_cannot_pass_hash_checks(self):
        for binding in self.active["decisions"][0]["required_bindings"]:
            with self.subTest(path=binding["path"]), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                for item in self.active["decisions"][0]["required_bindings"]:
                    path = root / item["path"]
                    path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(ROOT / item["path"], path)
                with (root / binding["path"]).open("ab") as target:
                    target.write(b"\nchanged after review\n")
                rows, _ = apply_resolutions([copy.deepcopy(self.finding)], self.byline_ledger,
                                             root, "pinned_metadata_extraction")
                self.assertEqual(rows[0]["status"], "resolution_stale")
                self.assertEqual(rows[0]["resolution"]["reason"], "resolution_evidence_hash_mismatch")

    def test_retrieved_excerpt_is_never_claimed_as_raw_publisher_validation(self):
        rows, _ = apply_resolutions([copy.deepcopy(self.finding)], self.byline_ledger,
                                     evidence_mode="raw_source")
        self.assertEqual(rows[0]["status"], "resolution_stale")
        self.assertEqual(rows[0]["resolution"]["reason"], "original_publisher_bytes_not_available")

    def test_archived_failure_cannot_be_replaced_before_replay(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / MANIFEST).parent.mkdir(parents=True)
            shutil.copyfile(ROOT / MANIFEST, root / MANIFEST)
            path = root / self.manifest["artifact"]["path"]
            path.write_bytes(b"not the original failed-run artifact")
            with self.assertRaisesRegex(ValueError, "Original failed-run artifact changed"):
                verified_inputs(root)


if __name__ == "__main__":
    unittest.main()
