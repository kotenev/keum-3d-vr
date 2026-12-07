"""Integrity regression tests for historical CI artifacts and their scope."""
import copy
import io
import json
from pathlib import Path
import shutil
import stat
import tempfile
import unittest
import warnings
import zipfile

from validation.ci_evidence import (DEFAULT_PACKAGE, archive_members,
                                    audit_model_report, read, sha, verify)


class EvidenceSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.package = Path(self.temporary.name) / "snapshot"
        shutil.copytree(DEFAULT_PACKAGE, self.package)

    def refresh_manifest_file_hash(self, relative):
        path = self.package / "manifest.json"
        value = read(path)
        value["files_sha256"][relative] = sha((self.package / relative).read_bytes())
        path.write_text(json.dumps(value), encoding="utf-8")

    def test_complete_historical_evidence_and_denominators(self):
        result = verify(self.package)
        self.assertEqual(result["status"], "retained_evidence_verified")
        self.assertFalse(result["new_model_inference"])
        self.assertFalse(result["new_browser_execution"])
        self.assertFalse(result["sources"]["offline-webxr"]["complete_archive_reverified"])
        challenge = result["results"]["integration"]["exposed_challenge"]
        self.assertEqual((challenge["raw_exact_count"], challenge["raw_completed_count"],
                          challenge["pipeline_exact_count"], challenge["case_count"]), (33, 35, 35, 36))
        self.assertEqual(challenge["model_not_called_count"], 1)

    def test_modified_summary_count_is_recomputed(self):
        path = self.package / "manifest.json"
        value = read(path)
        value["observed_results"]["exposed_rag"]["raw_exact_count"] = 60
        path.write_text(json.dumps(value), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Manifest results differ"):
            verify(self.package)

    def test_corrupted_original_zip_rejected_after_local_hash_rewrite(self):
        relative = "exposed-rag/artifact.zip"
        path = self.package / relative
        data = bytearray(path.read_bytes())
        data[len(data) // 2] ^= 1
        path.write_bytes(data)
        self.refresh_manifest_file_hash(relative)
        with self.assertRaisesRegex(ValueError, "Original GitHub ZIP bytes changed"):
            verify(self.package)

    def test_rewritten_extracted_report_cannot_replace_archived_member(self):
        relative = "integration/acceptance.json"
        path = self.package / relative
        value = read(path)
        value["independent_holdout"] = True
        path.write_text(json.dumps(value), encoding="utf-8")
        self.refresh_manifest_file_hash(relative)
        with self.assertRaisesRegex(ValueError, "Retained report differs"):
            verify(self.package)

    def test_partial_archive_inventory_cannot_be_resealed_to_fake_hardware(self):
        relative = "offline-webxr/atlas-diagnostics.json"
        path = self.package / relative
        value = read(path)
        value["hardware_identity_attested"] = True
        path.write_text(json.dumps(value), encoding="utf-8")
        self.refresh_manifest_file_hash(relative)
        inventory_path = self.package / "offline-webxr/artifact-inventory.json"
        inventory = read(inventory_path)
        member = inventory["members"]["webxr-smoke/atlas-diagnostics.json"]
        member.update(sha256=sha(path.read_bytes()), size_bytes=path.stat().st_size)
        inventory_path.write_text(json.dumps(inventory), encoding="utf-8")
        self.refresh_manifest_file_hash("offline-webxr/artifact-inventory.json")
        with self.assertRaisesRegex(ValueError, "Original downloaded offline member inventory changed"):
            verify(self.package)

    def test_missing_source_record_fails(self):
        (self.package / "lean/github-run.json").unlink()
        with self.assertRaisesRegex(ValueError, "Missing or unexpected snapshot file"):
            verify(self.package)


class RecordedResponseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with zipfile.ZipFile(DEFAULT_PACKAGE / "exposed-rag/artifact.zip") as archive:
            cls.report = json.loads(archive.read("build/rag-regression/inference/live.json"))
            cls.gold = json.loads(archive.read("data/isolated_rag_2026-12-04/benchmark.json"))

    def test_raw_selection_cannot_be_replaced_by_pipeline_score(self):
        value = copy.deepcopy(self.report)
        value["cases"][0]["selector_response"]["response"] = '{"concept_ids": []}'
        with self.assertRaisesRegex(ValueError, "Raw response differs"):
            audit_model_report(value, self.gold)

    def test_changed_gold_is_rejected(self):
        value = copy.deepcopy(self.gold)
        value["cases"][0]["relevant_ids"] = []
        with self.assertRaisesRegex(ValueError, "Historical query or gold changed"):
            audit_model_report(self.report, value)

    def test_successful_gate_cannot_disagree_with_metrics(self):
        value = copy.deepcopy(self.report)
        value["configured_gates"]["min_exact_match"] = 1.0
        with self.assertRaisesRegex(ValueError, "Historical successful gates disagree"):
            audit_model_report(value, self.gold)

    def test_zip_path_traversal_symlink_and_duplicate_rejected(self):
        for kind in ("traversal", "absolute", "symlink", "duplicate"):
            with self.subTest(kind=kind):
                blob = io.BytesIO()
                with warnings.catch_warnings(), zipfile.ZipFile(blob, "w") as archive:
                    warnings.simplefilter("ignore", UserWarning)
                    name = "../escape" if kind == "traversal" else "/escape" if kind == "absolute" else "entry"
                    info = zipfile.ZipInfo(name)
                    if kind == "symlink":
                        info.create_system = 3
                        info.external_attr = (stat.S_IFLNK | 0o777) << 16
                    archive.writestr(info, "payload")
                    if kind == "duplicate":
                        archive.writestr(name, "other")
                blob.seek(0)
                with zipfile.ZipFile(blob) as archive, self.assertRaises(ValueError):
                    archive_members(archive)


if __name__ == "__main__":
    unittest.main()
