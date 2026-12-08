"""Guard study provenance, resumption and declared sensitivity decisions.

Recorded numerical data exercise the evidence boundary. Mocked worker calls in
these tests are orchestration fixtures and are not new scientific calculations.
The published studies execute the unmodified coupled solver separately.
"""
from copy import deepcopy
from concurrent.futures import Future
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import study
from .settings import Experiment


class StudyContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        gallery = json.loads((study.ROOT / "demos/atmosphere-gallery.json").read_text())
        cls.fixture = gallery["results"]["clear"]
        cls.binding = cls.fixture["source_binding"]

    def plan(self):
        with patch.object(study, "source_binding", return_value=self.binding):
            return study.make_plan(self.fixture, variants={"baseline": {},
                "time_step_half": {"coupling_step_s": self.fixture["parameters"]["coupling_step_s"] / 2}})

    def worker(self, parameters):
        value = deepcopy(self.fixture)
        value["parameters"] = Experiment.from_dict(parameters).to_dict()
        return value, 0.01

    def test_selected_experiment_parameters_and_original_hash_are_retained(self):
        plan = self.plan()
        self.assertEqual(plan["parameters"], self.fixture["parameters"])
        self.assertEqual(plan["origin"]["input_content_sha256"], study.canonical_sha256(self.fixture))
        self.assertEqual(plan["origin"]["input_source_binding"], self.binding)
        self.assertFalse(plan["observational_validation"])
        self.assertFalse(plan["asymptotic_convergence_established"])

    def test_physical_changes_mixed_axes_and_duplicates_are_rejected(self):
        candidates = [
            {"baseline": {}, "solar": {"solar_scale": 0.9}},
            {"baseline": {}, "mixed": {"coupling_step_s": 10, "n_streams": 8}},
            {"baseline": {}, "same": {}},
            {"baseline": {}, "a": {"coupling_step_s": 10}, "b": {"coupling_step_s": 10}},
            {"baseline": {}, "coarser": {"coupling_step_s": 600}},
        ]
        for variants in candidates:
            with self.subTest(variants=variants), self.assertRaises(ValueError):
                study.make_plan(self.fixture, variants=variants)

    def test_reserved_names_are_rejected_before_any_file_is_written(self):
        for name in ("plan", "report"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "reserved"):
                study.make_plan(self.fixture, variants={"baseline": {}, name: {"coupling_step_s": 10}})

    def test_nominal_time_refinement_must_change_an_actual_phase_grid(self):
        parameters = {**self.fixture["parameters"], "duration_s": 10, "coupling_step_s": 60,
                      "preillumination_s": 0}
        with self.assertRaisesRegex(ValueError, "actual integration grid"):
            study.make_plan(parameters, variants={"baseline": {}, "half": {"coupling_step_s": 30}})
        parameters["preillumination_s"] = 60
        study.make_plan(parameters, variants={"baseline": {}, "half": {"coupling_step_s": 30}})

    def test_changed_threshold_requires_new_plan_and_cannot_resume_existing_evidence(self):
        plan = self.plan()
        with tempfile.TemporaryDirectory() as temporary, patch.object(study, "source_binding", return_value=self.binding):
            output = Path(temporary) / "run"
            with patch.object(study, "_execute_variant", side_effect=self.worker):
                study.run_study(plan, output)
            changed = deepcopy(plan)
            changed["thresholds"]["red_6300_R"]["relative"] = 1.0
            with self.assertRaisesRegex(ValueError, "announced content hash"):
                study.run_study(changed, output, resume=True)
            changed["plan_sha256"] = study.canonical_sha256({k: v for k, v in changed.items() if k != "plan_sha256"})
            with self.assertRaisesRegex(ValueError, "different study plan"):
                study.run_study(changed, output, resume=True)

    def test_exact_resume_verifies_checkpoints_without_recalculating(self):
        plan = self.plan()
        with tempfile.TemporaryDirectory() as temporary, patch.object(study, "source_binding", return_value=self.binding):
            output = Path(temporary) / "run"
            with patch.object(study, "_execute_variant", side_effect=self.worker) as worker:
                first = study.run_study(plan, output)
                self.assertEqual(worker.call_count, 2)
            with patch.object(study, "_execute_variant", side_effect=AssertionError("Unexpected recomputation")):
                self.assertEqual(study.run_study(plan, output, resume=True), first)

    def test_tampered_result_and_self_consistent_metadata_cannot_bypass_result_validation(self):
        plan = self.plan()
        with tempfile.TemporaryDirectory() as temporary, patch.object(study, "source_binding", return_value=self.binding):
            output = Path(temporary) / "run"
            with patch.object(study, "_execute_variant", side_effect=self.worker):
                study.run_study(plan, output)
            path = output / "baseline.json"
            value = study._read(path)
            value["result"]["parameters"]["case"] = "night"
            value["result_sha256"] = study.canonical_sha256(value["result"])
            path.write_text(json.dumps(value))
            with self.assertRaises(ValueError):
                study.run_study(plan, output, resume=True)

    def test_resume_rejects_modified_summary_metrics(self):
        plan = self.plan()
        with tempfile.TemporaryDirectory() as temporary, patch.object(study, "source_binding", return_value=self.binding):
            output = Path(temporary) / "run"
            with patch.object(study, "_execute_variant", side_effect=self.worker):
                study.run_study(plan, output)
            path = output / "time_step_half.json"
            value = study._read(path)
            value["metrics"]["red_6300_R"] += 1
            path.write_text(json.dumps(value))
            with self.assertRaisesRegex(ValueError, "altered"):
                study.run_study(plan, output, resume=True)

    def test_changed_checkout_is_rejected_before_any_worker_call(self):
        plan = self.plan()
        changed = deepcopy(self.binding)
        changed["sha256"] = "0" * 64
        with tempfile.TemporaryDirectory() as temporary, patch.object(study, "source_binding", return_value=changed):
            with patch.object(study, "_execute_variant") as worker, self.assertRaisesRegex(ValueError, "Sources differ"):
                study.run_study(plan, Path(temporary) / "run")
            worker.assert_not_called()

    def test_completed_resume_rechecks_sources_after_checkpoints_are_read(self):
        plan = self.plan()
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "run"
            with patch.object(study, "source_binding", return_value=self.binding), patch.object(study, "_execute_variant", side_effect=self.worker):
                study.run_study(plan, output)
            changed = deepcopy(self.binding)
            changed["sha256"] = "0" * 64
            with patch.object(study, "source_binding", side_effect=[self.binding, changed]), self.assertRaisesRegex(ValueError, "completed-study verification"):
                study.run_study(plan, output, resume=True)

    def test_parallel_failure_retains_other_successes_and_resume_computes_only_missing(self):
        with patch.object(study, "source_binding", return_value=self.binding):
            plan = study.make_plan(self.fixture, variants={"baseline": {},
                "half": {"coupling_step_s": 10}, "quarter": {"coupling_step_s": 5}})
        parent = self
        class ExecutorFixture:
            def __init__(self, **kwargs):
                pass
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def submit(self, function, parameters):
                future = Future()
                if parameters["coupling_step_s"] == 10:
                    future.set_exception(ArithmeticError("controlled worker failure"))
                else:
                    future.set_result(parent.worker(parameters))
                return future
        with tempfile.TemporaryDirectory() as temporary, patch.object(study, "source_binding", return_value=self.binding):
            output = Path(temporary) / "run"
            with patch.object(study, "ProcessPoolExecutor", ExecutorFixture), self.assertRaisesRegex(RuntimeError, "checkpoints and diagnostics"):
                study.run_study(plan, output, workers=2)
            self.assertTrue((output / "baseline.json").exists())
            self.assertTrue((output / "quarter.json").exists())
            self.assertTrue((output / "attempt-001-failures.json").exists())
            self.assertFalse((output / "report.json").exists())
            with patch.object(study, "_execute_variant", side_effect=self.worker) as worker:
                report = study.run_study(plan, output, resume=True)
                self.assertEqual(worker.call_count, 1)
            self.assertEqual(len(report["execution_failure_history_sha256"]), 1)

    def test_change_during_calculation_preserves_plan_but_does_not_publish_success(self):
        plan = self.plan()
        def altered_worker(parameters):
            result, elapsed = self.worker(parameters)
            result["diagnostics"]["source_unchanged_during_run"] = False
            return result, elapsed
        with tempfile.TemporaryDirectory() as temporary, patch.object(study, "source_binding", return_value=self.binding):
            output = Path(temporary) / "run"
            with patch.object(study, "_execute_variant", side_effect=altered_worker), self.assertRaises(ValueError):
                study.run_study(plan, output)
            self.assertTrue((output / "plan.json").exists())
            self.assertFalse((output / "report.json").exists())

    def test_negative_or_nonfinite_tolerances_are_rejected(self):
        for tolerance in (-1, float("nan"), float("inf"), True):
            with self.subTest(tolerance=tolerance), self.assertRaises(ValueError):
                study.make_plan(self.fixture, relative_tolerance=tolerance)

    def test_zero_and_near_zero_metrics_use_declared_absolute_tolerance(self):
        reference = {name: 0.0 for name in study.METRICS}
        candidate = {name: 1e-12 for name in study.METRICS}
        thresholds = {name: {"relative": 0.05, "absolute": 2e-12} for name in study.METRICS}
        self.assertTrue(all(row["within_declared_tolerance"] for row in
                            study.compare_metrics(reference, candidate, thresholds).values()))
        thresholds["red_6300_R"]["absolute"] = 0
        result = study.compare_metrics(reference, candidate, thresholds)
        self.assertFalse(result["red_6300_R"]["within_declared_tolerance"])
        self.assertEqual(study.compare_metrics(reference, reference, thresholds)["red_6300_R"]["relative_change"], 0)

    def test_atomic_writer_preserves_an_existing_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "record.json"
            study._write_new(path, {"original": True})
            with self.assertRaises(FileExistsError):
                study._write_new(path, {"replacement": True})
            self.assertEqual(study._read(path), {"original": True})
            self.assertEqual(list(Path(temporary).iterdir()), [path])


if __name__ == "__main__":
    unittest.main()
