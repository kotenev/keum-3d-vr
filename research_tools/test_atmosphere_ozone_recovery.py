"""Failure, identity and atomic-publication guards for ozone recovery."""
import copy
import gzip
import hashlib
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from research_tools import atmosphere_ozone_recovery as recovery


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.name = "r16_height"
        self.plan = {"plan_sha256": "fixed-plan", "tasks": {self.name: {"parameters": {"refinement": 16}}},
                     "physical_sources": {"chemistry.py": "core"},
                     "sources_sha256": {"research_tools/atmosphere_grouped_radiation.py": "grouped",
                                        "research_tools/atmosphere_batched_radiation.py": "batched"},
                     "thread_environment": {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"}}
        self.result = {"parameters": {"refinement": 16}, "source_binding": {"chemistry.py": "core"},
                       "diagnostics": {"source_unchanged_during_run": True},
                       "execution_backend": {"source_sha256": "grouped", "batched_kernel_sha256": "batched"},
                       "test_field": [0., 1., 2.]}
        def solve(parameters, *, progress):
            progress({"fraction": 0.5})
            return copy.deepcopy(self.result)
        self.backend = SimpleNamespace(run_experiment=Mock(side_effect=solve))
        self.fake_campaign = SimpleNamespace(read_plan=Mock(return_value=self.plan), backend=self.backend,
                                             load=Mock(side_effect=self.load))
        self.addCleanup(patch.stopall)
        patch.object(recovery, "campaign", self.fake_campaign).start()
        patch.dict(os.environ, self.plan["thread_environment"]).start()

    def load(self, directory, name):
        receipt = json.loads((directory / "receipts" / (name + ".json")).read_bytes())
        packed = (directory / receipt["result_path"]).read_bytes()
        raw = gzip.decompress(packed)
        if hashlib.sha256(packed).hexdigest() != receipt["compressed_sha256"] or \
                hashlib.sha256(raw).hexdigest() != receipt["result_sha256"]:
            raise ValueError("corrupt saved evidence")
        return json.loads(raw)

    def test_streamed_json_matches_standard_encoder_and_checksums(self):
        data = {"z": "Озон", "a": list(range(10000))}
        path = self.directory / "stream.json.gz"
        with patch.object(recovery, "ENCODING_BUFFER_CHARS", 1024):
            receipt = recovery.stream_result(path, data)
        raw = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        self.assertEqual(gzip.decompress(path.read_bytes()), raw)
        self.assertEqual(receipt["result_sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(receipt["compressed_sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual(receipt["uncompressed_bytes"], len(raw))

    def test_old_progress_preserved_and_success_is_readable(self):
        old = self.directory / "progress" / (self.name + ".jsonl")
        old.parent.mkdir()
        old.write_bytes(b"historic partial execution\n")
        receipt = recovery.execute(self.directory, self.name)
        self.assertEqual(receipt["status"], "completed")
        self.assertEqual(self.load(self.directory, self.name), self.result)
        self.assertEqual(old.read_bytes(), b"historic partial execution\n")
        attempt = self.directory / receipt["recovery_attempt"]
        self.assertEqual(json.loads((attempt / "outcome.json").read_bytes())["status"], "completed")
        self.assertTrue((attempt / "runner.py").is_file())
        self.assertFalse((self.directory / "recovery-locks" / (self.name + ".lock")).exists())

    def test_completed_receipt_is_verified_without_new_solver_call(self):
        recovery.execute(self.directory, self.name)
        result = recovery.execute(self.directory, self.name)
        self.assertEqual(result["status"], "verified-existing")
        self.assertEqual(self.backend.run_experiment.call_count, 1)
        payload = self.directory / "results" / (self.name + ".json.gz")
        payload.write_bytes(b"corrupt")
        with self.assertRaises((ValueError, gzip.BadGzipFile)):
            recovery.execute(self.directory, self.name)
        self.assertEqual(self.backend.run_experiment.call_count, 1)

    def test_failed_attempt_is_retained_and_retry_has_separate_log(self):
        self.backend.run_experiment.side_effect = RuntimeError("synthetic interrupted solve")
        with self.assertRaisesRegex(RuntimeError, "synthetic interrupted"):
            recovery.execute(self.directory, self.name)
        self.assertFalse((self.directory / "receipts" / (self.name + ".json")).exists())
        first = next((self.directory / "attempts" / self.name).iterdir())
        saved = (first / "outcome.json").read_bytes()
        self.assertEqual(json.loads(saved)["status"], "failed")
        self.backend.run_experiment.side_effect = None
        self.backend.run_experiment.return_value = copy.deepcopy(self.result)
        recovery.execute(self.directory, self.name)
        self.assertEqual((first / "outcome.json").read_bytes(), saved)
        self.assertEqual(len(list((self.directory / "attempts" / self.name).iterdir())), 2)

    def test_exclusive_lock_refuses_second_writer(self):
        lock = self.directory / "recovery-locks" / (self.name + ".lock")
        lock.parent.mkdir()
        lock.write_bytes(b"other writer")
        with self.assertRaisesRegex(RuntimeError, "unresolved interrupted lock"):
            recovery.execute(self.directory, self.name)
        self.assertEqual(lock.read_bytes(), b"other writer")
        self.backend.run_experiment.assert_not_called()

    def test_unreceipted_payload_is_never_overwritten(self):
        target = self.directory / "results" / (self.name + ".json.gz")
        target.parent.mkdir()
        target.write_bytes(b"unreceipted historical bytes")
        with self.assertRaisesRegex(ValueError, "Unreceipted final payload"):
            recovery.execute(self.directory, self.name)
        self.assertEqual(target.read_bytes(), b"unreceipted historical bytes")
        self.backend.run_experiment.assert_not_called()

    def test_backend_identity_mismatch_cannot_publish(self):
        self.result["execution_backend"]["batched_kernel_sha256"] = "wrong"
        with self.assertRaisesRegex(ValueError, "Executed backend differs"):
            recovery.execute(self.directory, self.name)
        self.assertFalse((self.directory / "receipts" / (self.name + ".json")).exists())

    def test_thread_environment_and_unknown_tasks_rejected(self):
        with patch.dict(os.environ, {"OMP_NUM_THREADS": "2"}):
            with self.assertRaisesRegex(ValueError, "Thread environment"):
                recovery.execute(self.directory, self.name)
        with self.assertRaisesRegex(ValueError, "Unknown or unsafe"):
            recovery.execute(self.directory, "../escape")
        self.backend.run_experiment.assert_not_called()

    def test_independent_archive_audit_detects_changed_payload(self):
        from research_tools import independent_ozone_recovery_audit as audit
        self.plan["tasks"][self.name]["role"] = "height"
        for relative in self.plan["sources_sha256"]:
            path = self.directory / "executed-sources" / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"synthetic frozen source\n")
            self.plan["sources_sha256"][relative] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.result["execution_backend"]["source_sha256"] = self.plan["sources_sha256"]["research_tools/atmosphere_grouped_radiation.py"]
        self.result["execution_backend"]["batched_kernel_sha256"] = self.plan["sources_sha256"]["research_tools/atmosphere_batched_radiation.py"]
        encoded = json.dumps({k: v for k, v in self.plan.items() if k != "plan_sha256"},
                             sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                             allow_nan=False).encode()
        self.plan["plan_sha256"] = hashlib.sha256(encoded).hexdigest()
        (self.directory / "plan.json").write_text(json.dumps(self.plan))
        recovery.execute(self.directory, self.name)
        report = audit.audit(self.directory)
        self.assertTrue(report["all_required_recovery_tasks_verified"])
        self.assertEqual(report["completed_recovery_tasks"], [self.name])
        self.assertEqual(report["solver_calls"], 0)
        payload = self.directory / "results" / (self.name + ".json.gz")
        payload.write_bytes(payload.read_bytes() + b"tampering")
        with self.assertRaisesRegex(ValueError, "gzip payload changed"):
            audit.audit(self.directory)


if __name__ == "__main__":
    unittest.main()
