"""Frozen vertical-followup provenance/resume regressions; no physics is solved.

Small synthetic arithmetic fixtures exercise the real artifact validator and
raw-field reintegration. They are never published as atmospheric evidence.
"""
from contextlib import redirect_stdout
from copy import deepcopy
import gzip
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import atmosphere_vertical_followup as followup
from .test_atmosphere_convergence import synthetic_result


class FrozenFollowupTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.history = self.root / "historical"
        self.directory = self.root / "followup"
        self.history.mkdir()
        self.base = synthetic_result(1)
        self.binding = self.base["source_binding"]
        (self.history / "parameters.json").write_bytes(followup.encoded(self.base["parameters"]))
        for name in ("plan.json", "convergence.json", "archive-manifest.json", "archive-parts.json"):
            (self.history / name).write_bytes(followup.encoded({"synthetic_test_input": name}))
        for target, attribute, value in ((followup, "HISTORICAL", self.history),
                                         (followup.coupled, "source_binding", None)):
            context = (patch.object(target, attribute, value) if value is not None
                       else patch.object(target, attribute, return_value=self.binding))
            context.start()
            self.addCleanup(context.stop)
        forbidden = patch.object(followup.coupled, "run_experiment",
                                 side_effect=AssertionError("No atmospheric solver call allowed"))
        self.forbidden_solver = forbidden.start()
        self.addCleanup(forbidden.stop)
        self.plan = followup.prepare(self.directory)

    def result(self, name="legacy_r1"):
        parameters = self.plan["tasks"][name]
        result = synthetic_result(parameters["vertical_refinement"])
        result["parameters"] = deepcopy(parameters)
        result["source_binding"] = deepcopy(self.binding)
        layers = len(result["grid"]["z_edges_m"]) - 1
        result["background"] = {"number_density_m3": [2e25] * layers}
        result["diagnostics"]["elapsed_wall_s"] = 0.01
        return result

    def checkpoint(self, name="legacy_r1", *, result=None, summary=None):
        result = self.result(name) if result is None else result
        raw = followup.encoded(result)
        blob = gzip.compress(raw, mtime=0)
        receipt = {
            "task": name, "status": "completed", "plan_sha256": self.plan["plan_sha256"],
            "source_binding_sha256": self.binding["sha256"],
            "compressed_sha256": followup.sha(blob), "compressed_bytes": len(blob),
            "result_sha256": followup.sha(raw), "result_bytes": len(raw),
            "summary": followup.summarize(result) if summary is None else summary,
            "elapsed_seconds": 0.02,
        }
        result_path = self.directory / "results" / (name + ".json.gz")
        result_path.parent.mkdir(exist_ok=True)
        result_path.write_bytes(blob)
        receipt_path = self.directory / "receipts" / (name + ".json")
        receipt_path.parent.mkdir(exist_ok=True)
        receipt_path.write_bytes(followup.encoded(receipt))
        return result, receipt

    def replace_plan(self, plan, *, rehash=True):
        if rehash:
            plan["plan_sha256"] = followup.canonical({k: v for k, v in plan.items() if k != "plan_sha256"})
        (self.directory / "plan.json").write_bytes(followup.encoded(plan))

    def test_prepare_freezes_eleven_explicit_tasks_and_original_policies(self):
        self.assertEqual(followup.read_plan(self.directory), self.plan)
        self.assertEqual(len(self.plan["tasks"]), 11)
        self.assertEqual(self.plan["tasks"]["legacy_r1"], self.base["parameters"])
        self.assertEqual(self.plan["policy"]["conditional_height_policy"], followup.convergence.POLICY)
        self.assertEqual(self.plan["policy"]["coarse_relative_sensitivity_tolerance"], 0.05)
        for level in (1, 2, 4, 8):
            expected = {**self.base["parameters"], "vertical_refinement": level,
                        "vertical_profile_policy": "conservative"}
            self.assertEqual(self.plan["tasks"][f"conservative_r{level}"], expected)
        for level in (4, 8):
            for dt in (20, 10, 5):
                expected = {**self.plan["tasks"][f"conservative_r{level}"],
                            "chemistry_rtol": 1e-7, "coupling_step_s": dt}
                self.assertEqual(self.plan["tasks"][f"tight_r{level}_dt{dt}"], expected)
        self.forbidden_solver.assert_not_called()

    def test_changed_frozen_plan_is_rejected_before_solver(self):
        plan = deepcopy(self.plan)
        plan["tasks"]["legacy_r1"]["solar_scale"] = 2.0
        self.replace_plan(plan, rehash=False)
        with self.assertRaisesRegex(ValueError, "Plan identity or hash changed"):
            followup.execute_task(str(self.directory), "legacy_r1")
        self.forbidden_solver.assert_not_called()

    def test_rehashed_plan_cannot_silently_change_task_hash_or_height_criteria(self):
        mutations = (
            (lambda p: p["tasks"]["legacy_r1"].update(solar_scale=2.0), "Task parameters changed"),
            (lambda p: p["task_sha256"].pop("tight_r8_dt5"), "task inventory changed"),
            (lambda p: p["policy"]["conditional_height_policy"].update(relative_tolerance=0.1),
             "height-convergence criteria changed"),
        )
        for mutation, message in mutations:
            with self.subTest(message=message):
                plan = deepcopy(self.plan)
                mutation(plan)
                self.replace_plan(plan)
                with self.assertRaisesRegex(ValueError, message):
                    followup.read_plan(self.directory)

    def test_changed_runner_source_binding_is_rejected(self):
        changed = {**self.plan["analysis_sources"], "changed-analysis.py": "b" * 64}
        with patch.object(followup, "analysis_sources", return_value=changed):
            with self.assertRaisesRegex(ValueError, "runner or analysis implementation changed"):
                followup.read_plan(self.directory)

    def test_changed_historical_input_is_rejected(self):
        (self.history / "convergence.json").write_text('{"changed":true}\n')
        with self.assertRaisesRegex(ValueError, "Historical input changed: convergence.json"):
            followup.read_plan(self.directory)

    def test_receipt_identity_provenance_hashes_and_byte_counts_are_required(self):
        _, receipt = self.checkpoint()
        mutations = {"task": "conservative_r1", "status": "running",
                     "plan_sha256": "0" * 64, "source_binding_sha256": "0" * 64,
                     "compressed_sha256": "0" * 64, "result_sha256": "0" * 64,
                     "compressed_bytes": receipt["compressed_bytes"] + 1,
                     "result_bytes": receipt["result_bytes"] + 1}
        for field, value in mutations.items():
            with self.subTest(field=field):
                changed = {**receipt, field: value}
                path = self.directory / "receipts/legacy_r1.json"
                path.write_bytes(followup.encoded(changed))
                with self.assertRaisesRegex(ValueError, "Receipt does not bind complete result bytes"):
                    followup.load_task(self.directory, self.plan, "legacy_r1")

    def test_changed_compressed_bytes_are_rejected_even_when_json_is_identical(self):
        result, _ = self.checkpoint()
        alternate = gzip.compress(followup.encoded(result), compresslevel=1, mtime=1)
        (self.directory / "results/legacy_r1.json.gz").write_bytes(alternate)
        with self.assertRaisesRegex(ValueError, "Receipt does not bind complete result bytes"):
            followup.load_task(self.directory, self.plan, "legacy_r1")

    def test_rehashed_result_with_wrong_parameters_or_source_is_rejected(self):
        for mutation, message in (
            (lambda r: r["parameters"].update(solar_scale=2.0), "parameters"),
            (lambda r: r["source_binding"].update(sha256="0" * 64), "source binding"),
        ):
            with self.subTest(message=message):
                result = self.result()
                mutation(result)
                self.checkpoint(result=result)
                with self.assertRaisesRegex(ValueError, message):
                    followup.load_task(self.directory, self.plan, "legacy_r1")

    def test_wrong_receipt_summary_is_rejected_by_real_field_reintegration(self):
        result = self.result()
        summary = followup.summarize(result)
        summary["metrics"]["O3_column_m2"] *= 2
        self.checkpoint(result=result, summary=summary)
        with self.assertRaisesRegex(ValueError, "independently integrated summary changed"):
            followup.load_task(self.directory, self.plan, "legacy_r1")

    def test_rehashed_fields_with_stale_history_are_rejected(self):
        result = self.result()
        old_summary = followup.summarize(result)
        result["radiation"]["direct_down_flux_W_m2_nm"][0][0] += 0.1
        self.checkpoint(result=result, summary=old_summary)
        with self.assertRaisesRegex(ValueError, "independently integrated physical fields"):
            followup.load_task(self.directory, self.plan, "legacy_r1")

    def test_verify_and_completed_resume_reuse_exact_bytes_without_solver(self):
        for name in self.plan["tasks"]:
            self.checkpoint(name)
        before = {p.relative_to(self.directory): p.read_bytes()
                  for p in self.directory.rglob("*") if p.is_file()}
        stream = io.StringIO()
        with redirect_stdout(stream):
            self.assertEqual(followup.main(["verify", "--directory", str(self.directory)]), 0)
        self.assertEqual(json.loads(stream.getvalue()), {"verified_results": 11, "new_solver_calls": 0})
        resumed = followup.execute_task(str(self.directory), "legacy_r1")
        self.assertEqual(resumed["status"], "verified_existing")
        after = {p.relative_to(self.directory): p.read_bytes()
                 for p in self.directory.rglob("*") if p.is_file()}
        self.assertEqual(before, after)
        self.forbidden_solver.assert_not_called()

    def test_orphan_result_fails_closed_without_solver_or_overwrite(self):
        self.checkpoint()
        (self.directory / "receipts/legacy_r1.json").unlink()
        path = self.directory / "results/legacy_r1.json.gz"
        before = path.read_bytes()
        with self.assertRaises(FileNotFoundError):
            followup.execute_task(str(self.directory), "legacy_r1")
        self.assertEqual(path.read_bytes(), before)
        self.forbidden_solver.assert_not_called()

    def test_current_physics_source_change_is_rejected_before_solver(self):
        with patch.object(followup.coupled, "source_binding", return_value={}):
            with self.assertRaisesRegex(ValueError, "numerical sources differ from frozen plan"):
                followup.execute_task(str(self.directory), "legacy_r1")
        self.forbidden_solver.assert_not_called()

    def test_new_mocked_run_is_saved_and_later_resume_does_not_repeat_it(self):
        with patch.object(followup.coupled, "run_experiment", return_value=self.result()) as solver:
            executed = followup.execute_task(str(self.directory), "legacy_r1")
            solver.assert_called_once_with(self.plan["tasks"]["legacy_r1"])
        self.assertEqual(executed["status"], "completed")
        loaded, _ = followup.load_task(self.directory, self.plan, "legacy_r1")
        self.assertEqual(loaded, self.result())
        self.assertEqual(followup.execute_task(str(self.directory), "legacy_r1")["status"], "verified_existing")
        self.forbidden_solver.assert_not_called()

    def test_source_change_during_mocked_solve_preserves_failure_without_result(self):
        with patch.object(followup.coupled, "source_binding", side_effect=[self.binding, {}]):
            with patch.object(followup.coupled, "run_experiment", return_value=self.result()):
                with self.assertRaisesRegex(ValueError, "Numerical sources changed during calculation"):
                    followup.execute_task(str(self.directory), "legacy_r1")
        self.assertFalse((self.directory / "results/legacy_r1.json.gz").exists())
        self.assertFalse((self.directory / "receipts/legacy_r1.json").exists())
        attempts = list((self.directory / "failed-attempts").glob("legacy_r1-*.json"))
        self.assertEqual(len(attempts), 1)
        self.assertEqual(json.loads(attempts[0].read_text())["plan_sha256"], self.plan["plan_sha256"])
        self.forbidden_solver.assert_not_called()


if __name__ == "__main__":
    unittest.main()
