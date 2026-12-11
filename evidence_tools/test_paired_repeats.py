"""Adversarial checks for archived attempt identity and exact replay accounting."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from evidence_tools import paired_repeats as m


class ArtifactBindingTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "artifact.zip"
        with zipfile.ZipFile(self.path, "w") as archive:
            archive.writestr("report.json", '{"value": 1}\n')
        self.run = {"id": m.RUN, "head_sha": m.HARNESS}
        self.jobs = [{"name": "Complete paired block 1", "started_at": "2026-12-08T11:00:00Z",
                      "completed_at": "2026-12-08T12:00:00Z"}]
        self.metadata = {"id": m.ARTIFACTS[1], "workflow_run": self.run.copy(),
                         "created_at": "2026-12-08T11:30:00Z"}
        self.bind()
        fixture_digest = patch.dict(m.ARTIFACT_SHA256,
                                    {m.ARTIFACTS[1]: hashlib.sha256(self.path.read_bytes()).hexdigest()})
        fixture_digest.start()
        self.addCleanup(fixture_digest.stop)

    def bind(self):
        raw = self.path.read_bytes()
        self.metadata.update(size_in_bytes=len(raw), digest="sha256:" + hashlib.sha256(raw).hexdigest())

    def test_exact_bytes_and_job_interval_are_accepted(self):
        self.assertEqual(m.verify_artifact(self.path, self.metadata, self.run, self.jobs),
                         {"report.json": b'{"value": 1}\n'})

    def test_modified_bytes_rejected_before_zip_read(self):
        self.path.write_bytes(self.path.read_bytes() + b"tampering")
        with self.assertRaisesRegex(ValueError, "Artifact bytes"):
            m.verify_artifact(self.path, self.metadata, self.run, self.jobs)

    def test_different_run_or_head_rejected(self):
        for field, value in (("id", m.RUN + 1), ("head_sha", "0" * 40)):
            metadata = copy.deepcopy(self.metadata)
            metadata["workflow_run"][field] = value
            with self.assertRaisesRegex(ValueError, "immutable source"):
                m.verify_artifact(self.path, metadata, self.run, self.jobs)

    def test_artifact_from_later_job_attempt_rejected(self):
        self.metadata["created_at"] = "2026-12-09T11:30:00Z"
        with self.assertRaisesRegex(ValueError, "outside"):
            m.verify_artifact(self.path, self.metadata, self.run, self.jobs)

    def test_artifact_in_another_blocks_interval_is_rejected(self):
        self.metadata["created_at"] = "2026-12-08T12:30:00Z"
        self.jobs.append({"name": "Complete paired block 2", "started_at": "2026-12-08T11:00:00Z",
                          "completed_at": "2026-12-08T13:00:00Z"})
        with self.assertRaisesRegex(ValueError, "corresponding observed job"):
            m.verify_artifact(self.path, self.metadata, self.run, self.jobs)

    def test_joint_zip_and_metadata_rebinding_is_rejected(self):
        with zipfile.ZipFile(self.path, "w") as archive:
            archive.writestr("report.json", '{"value": 100}')
        self.bind()
        with self.assertRaisesRegex(ValueError, "rebound"):
            m.verify_artifact(self.path, self.metadata, self.run, self.jobs)

    def test_traversal_is_rejected_even_with_matching_digest(self):
        with zipfile.ZipFile(self.path, "w") as archive:
            archive.writestr("../escape.json", "{}")
        self.bind()
        with patch.dict(m.ARTIFACT_SHA256, {m.ARTIFACTS[1]: hashlib.sha256(self.path.read_bytes()).hexdigest()}):
            with self.assertRaisesRegex(ValueError, "Unsafe"):
                m.verify_artifact(self.path, self.metadata, self.run, self.jobs)


class ReplayedAttemptTests(unittest.TestCase):
    def setUp(self):
        self.audit = {"attempts": []}
        self.replays = {arm: {"reports": []} for arm in m.SOURCES}
        for arm in m.SOURCES:
            for block in range(1, 7):
                for suite in m.BENCHMARKS:
                    run_id = f"r{block}-{suite}-{arm}"
                    original = {"run_id": run_id, "suite": suite, "arm": arm, "case_count": 2,
                                "raw_exact": 1, "raw_completed": 2, "pipeline_exact": 2, "gates_passed": True}
                    replay = {"run_id": run_id, "suite": suite, "arm": arm, "case_count": 2,
                              "raw_exact_count": 1, "raw_completed_count": 2, "pipeline_exact_count": 2,
                              "gates_passed": True, "pipeline_residuals": []}
                    self.audit["attempts"].append(original)
                    self.replays[arm]["reports"].append(replay)

    def test_complete_replay_does_not_create_new_inference_or_human_validation(self):
        result = m.verify_replay_counts(self.audit, self.replays)
        self.assertEqual(result["validated_reports"], 60)
        self.assertFalse(result["new_model_inference"])
        self.assertFalse(result["independent_human_validation"])
        self.assertFalse(result["original_same_host_experiment_fulfilled"])

    def test_omitted_or_repeated_attempt_rejected(self):
        for duplicate in (False, True):
            replays = copy.deepcopy(self.replays)
            rows = replays["candidate"]["reports"]
            rows.pop()
            if duplicate:
                rows.append(copy.deepcopy(rows[0]))
            with self.assertRaisesRegex(ValueError, "omitted or duplicated"):
                m.verify_replay_counts(self.audit, replays)

    def test_wrong_arm_is_not_a_paired_comparison(self):
        self.replays["candidate"]["reports"][0]["arm"] = "baseline"
        with self.assertRaisesRegex(ValueError, "identity"):
            m.verify_replay_counts(self.audit, self.replays)

    def test_raw_and_pipeline_changes_are_both_rejected(self):
        for field in ("raw_exact_count", "pipeline_exact_count", "raw_completed_count"):
            replays = copy.deepcopy(self.replays)
            replays["candidate"]["reports"][0][field] += 1
            with self.assertRaisesRegex(ValueError, "differs from preregistered audit"):
                m.verify_replay_counts(self.audit, replays)

    def test_quality_failure_cannot_be_promoted_to_success(self):
        self.audit["attempts"][0]["gates_passed"] = False
        with self.assertRaisesRegex(ValueError, "gates_passed"):
            m.verify_replay_counts(self.audit, self.replays)


class RetainedEvidenceTests(unittest.TestCase):
    def test_all_seven_original_archives_and_actual_job_intervals(self):
        members, result = m.verify_inputs()
        self.assertEqual(set(members), set(range(7)))
        self.assertEqual(len(result["jobs"]), 7)
        self.assertTrue(result["original_zip_bytes_verified"])


if __name__ == "__main__":
    unittest.main()
