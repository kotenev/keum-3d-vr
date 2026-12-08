"""Synthetic recovery boundaries; no campaign solver or live build is touched."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from labs.concave.advanced import study
from labs.concave.advanced.test_artifacts import experiment_fixture
from labs.concave.advanced.validate_coupled import metrics

RECOVERY_PATH = Path(__file__).resolve().parents[1] / "data/atmosphere_limits_2026-12-08/recover_campaign.py"
spec = importlib.util.spec_from_file_location("keum_campaign_recovery_test_target", RECOVERY_PATH)
recovery = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recovery)


def synthetic_campaign(source, *, complete=False, orphan=False):
    source.mkdir(parents=True)
    files = {"synthetic-only.txt": "a" * 64}
    binding = {"sha256": study.canonical_sha256(files), "files_sha256": files}
    results = {"done": experiment_fixture(binding=deepcopy(binding)),
               "pending": experiment_fixture("overcast", binding=deepcopy(binding))}
    tasks = {}
    for name, result in results.items():
        params = result["parameters"]
        tasks[name] = {"id": name, "kind": "experiment", "parameters": params,
                       "parameters_sha256": study.canonical_sha256({"kind": "experiment", "parameters": params})}
    plan = {"schema": recovery.runner().SCHEMA, "source_binding": binding,
            "runner_sha256": recovery.digest(recovery.RUNNER_PATH), "tasks": tasks,
            "aliases": {"gallery:clear": "done", "gallery:overcast": "pending"},
            "scope": "Synthetic recovery fixture, no atmospheric calculation"}
    plan["plan_sha256"] = study.canonical_sha256(plan)
    study._write_new(source / "plan.json", plan)
    for name, result in results.items():
        if name == "done" or complete or orphan:
            result_path = source / "results" / (name + ".json")
            study._write_new(result_path, result)
            if name == "done" or complete:
                study._write_new(source / "records" / (name + ".json"), {
                    "task": name, "status": "completed", "attempt": 1, "wall_seconds": .01,
                    "result_path": "results/" + name + ".json", "result_sha256": recovery.digest(result_path),
                    "bytes": result_path.stat().st_size, "source_binding_sha256": binding["sha256"],
                    "metrics": metrics(result), "scope": "Synthetic completion metadata"})
    (source / "progress").mkdir()
    (source / "progress/done-attempt-001.jsonl").write_bytes(b'{"status":"completed"}\n')
    (source / "progress/pending-attempt-001.jsonl").write_bytes(b'{"status":"started"}\n{"partial":')
    (source / "studies/clear").mkdir(parents=True)
    (source / "studies/clear/plan.json").write_bytes(b'{"partial_assembly_fixture":true}\n')
    return binding


class CampaignRecoveryTests(unittest.TestCase):
    def test_interrupted_attempt_numbering_and_partial_assembly_bytes_are_preserved(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, output = root / "build/source", root / "build/recovered"
            binding = synthetic_campaign(source)
            before = recovery.inventory(source)
            with patch.object(recovery, "ROOT", root), patch.object(recovery.runner(), "source_binding", return_value=binding):
                _, manifest = recovery.prepare(source, output, source_inactive=True)
            self.assertEqual(recovery.inventory(source), before)
            self.assertEqual(recovery.inventory(output / "recovery/original"), before)
            self.assertFalse((output / "studies").exists())
            self.assertEqual((output / "plan.json").read_bytes(), (source / "plan.json").read_bytes())
            self.assertEqual((output / "records/done.json").read_bytes(), (source / "records/done.json").read_bytes())
            self.assertEqual((output / "progress/pending-attempt-001.jsonl").read_bytes(),
                             (source / "progress/pending-attempt-001.jsonl").read_bytes())
            reserved = json.loads((output / "attempt-001.json").read_bytes())
            self.assertEqual(reserved["schema"], recovery.MISSING_ATTEMPT_SCHEMA)
            self.assertIsNone(reserved["failures"])
            self.assertIsNone(reserved["finished_at_utc"])
            self.assertFalse(reserved["solver_failure_claimed"])
            self.assertEqual(len(list(output.glob("attempt-*.json"))) + 1, 2)
            self.assertEqual(manifest["next_runner_attempt"], 2)
            self.assertEqual(manifest["pending_tasks"], ["pending"])
            self.assertFalse(manifest["solver_executed"])

    def test_source_mutation_during_snapshot_is_detected_before_success_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, output = root / "build/source", root / "build/recovered"
            binding = synthetic_campaign(source)
            original_copy = recovery.copy_new
            altered = False
            def concurrent_writer(src, dst, expected):
                nonlocal altered
                original_copy(src, dst, expected)
                if not altered:
                    altered = True
                    (source / "concurrent-writer-fixture.txt").write_text("A simulated external writer changed this source.")
            with patch.object(recovery, "ROOT", root), patch.object(recovery.runner(), "source_binding", return_value=binding):
                with patch.object(recovery, "copy_new", side_effect=concurrent_writer), self.assertRaisesRegex(ValueError, "Source changed during snapshot"):
                    recovery.prepare(source, output, source_inactive=True)
            self.assertFalse((output / "recovery/manifest.json").exists())
            self.assertTrue((source / "records/done.json").exists())

    def test_orphan_result_and_missing_inactive_declaration_are_rejected_without_writes(self):
        for orphan, inactive, message in ((True, True, "Unindexed result"), (False, False, "Stop the source process first")):
            with self.subTest(orphan=orphan), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                source, output = root / "build/source", root / "build/recovered"
                binding = synthetic_campaign(source, orphan=orphan)
                before = recovery.inventory(source)
                with patch.object(recovery, "ROOT", root), patch.object(recovery.runner(), "source_binding", return_value=binding):
                    with self.assertRaisesRegex(ValueError, message):
                        recovery.prepare(source, output, source_inactive=inactive)
                self.assertFalse(output.exists())
                self.assertEqual(recovery.inventory(source), before)

    def test_assembly_guard_prevents_new_solves_and_retains_original_partial_output(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, output = root / "build/source", root / "build/reassembled"
            binding = synthetic_campaign(source, complete=True)
            before = recovery.inventory(source)
            original_worker = study._execute_variant
            def accidental_solve(*args):
                study._execute_variant({})
            with patch.object(recovery, "ROOT", root), patch.object(recovery.runner(), "source_binding", return_value=binding):
                with patch.object(recovery.runner(), "assemble", side_effect=accidental_solve):
                    with self.assertRaisesRegex(RuntimeError, "Numerical execution is prohibited"):
                        recovery.assemble(source, output, source_inactive=True)
            self.assertIs(study._execute_variant, original_worker)
            self.assertEqual(recovery.inventory(source), before)
            self.assertEqual(recovery.inventory(output / "recovery/original"), before)
            failure = json.loads((output / "recovery/postprocessing-failure.json").read_bytes())
            self.assertEqual(failure["status"], "postprocessing_failed")
            self.assertFalse(failure["original_bytes_modified"])
            self.assertFalse((output / "recovery/postprocessing.json").exists())


if __name__ == "__main__":
    unittest.main()
