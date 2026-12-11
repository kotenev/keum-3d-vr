"""Integrity failures and independent signed arithmetic for ODE controls."""
from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

from . import atmosphere_ode_controls as controls
from . import test_atmosphere_time_height as previous_tests


class ToleranceInteractionTests(unittest.TestCase):
    def test_equal_common_shifts_do_not_masquerade_as_spatial_error(self):
        value = controls.tolerance_interaction(110., 100., 1110., 1100.)
        self.assertEqual(value["coarse_shift_over_nominal_spatial_gap"], 100.)
        self.assertEqual(value["fine_shift_over_nominal_spatial_gap"], 100.)
        self.assertEqual(value["spatial_gap_shift"], 0.)
        self.assertFalse(value["convergence_established"])

    def test_opposite_tolerance_shifts_change_signed_spatial_gap(self):
        value = controls.tolerance_interaction(110., 100., 108., 103.)
        self.assertEqual(value["signed_spatial_gap_nominal"], 10.)
        self.assertEqual(value["signed_spatial_gap_tight"], 5.)
        self.assertEqual(value["spatial_gap_shift"], -5.)
        self.assertEqual(value["gap_shift_over_nominal_spatial_gap"], .5)

    def test_unresolved_nominal_gap_has_no_invented_ratio_or_pass(self):
        value = controls.tolerance_interaction(100., 100., 100., 101.)
        self.assertIsNone(value["gap_shift_over_nominal_spatial_gap"])
        self.assertIsNone(value["coarse_shift_over_nominal_spatial_gap"])
        self.assertFalse(value["rigorous_error_bound"])

    def test_bad_values_are_rejected(self):
        for value in (True, float("nan"), float("inf"), -1.):
            with self.subTest(value=value), self.assertRaises(ValueError):
                controls.tolerance_interaction(value, 1., 2., 3.)


class FrozenControlTests(unittest.TestCase):
    def setUp(self):
        self.fixture = previous_tests.TimeHeightCampaignTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.all_checkpoints()
        controls.write_new(self.fixture.directory / "report.json",
                           controls.previous.analyze(self.fixture.directory))
        context = patch.object(controls, "BASELINE", self.fixture.directory)
        context.start()
        self.addCleanup(context.stop)
        self.directory = self.fixture.root / "ode-controls"
        self.plan = controls.prepare(self.directory)

    def result(self, name):
        level = self.plan["tasks"][name]["vertical_refinement"]
        result = self.fixture.result(controls.previous.task_name(level, 2.5))
        result["parameters"] = deepcopy(self.plan["tasks"][name])
        return result

    def save_all(self):
        for name in self.plan["tasks"]:
            controls.previous.save_result(self.directory, self.plan, name, self.result(name), .02)

    def test_plan_changes_only_rtol_and_all_reads_are_solver_free(self):
        self.assertEqual(controls.read_plan(self.directory), self.plan)
        for level in controls.LEVELS:
            nominal = self.fixture.plan["tasks"][controls.previous.task_name(level, 2.5)]
            tight = self.plan["tasks"][controls.task_name(level)]
            self.assertEqual([key for key in nominal if nominal[key] != tight[key]], ["chemistry_rtol"])
            self.assertEqual(tight["chemistry_rtol"], 1e-8)
        self.fixture.fixture.forbidden_solver.assert_not_called()

    def test_missing_result_does_not_trigger_solver_or_make_report(self):
        with self.assertRaises((ValueError, FileNotFoundError)):
            controls.analyze(self.directory)
        self.assertFalse((self.directory / "report.json").exists())
        self.fixture.fixture.forbidden_solver.assert_not_called()

    def test_roundtrip_reintegrates_all_fields_and_preserves_no_convergence_claim(self):
        self.save_all()
        report = controls.analyze(self.directory)
        controls.write_new(self.directory / "report.json", report)
        self.assertTrue(controls.verify(self.directory)["verification_passed"])
        self.assertEqual(report["new_coupled_runs"], 2)
        self.assertEqual(report["reused_coupled_runs"], 2)
        self.assertFalse(report["full_multidimensional_convergence_established"])
        self.assertFalse(report["observational_validation"])
        self.fixture.fixture.forbidden_solver.assert_not_called()

    def test_existing_completed_result_is_verified_without_reexecution(self):
        self.save_all()
        before = self.fixture.snapshot()
        self.assertEqual(controls.execute_task(str(self.directory), controls.task_name(4))["status"],
                         "verified_existing")
        self.assertEqual(before, self.fixture.snapshot())
        self.fixture.fixture.forbidden_solver.assert_not_called()

    def test_rehashed_plan_cannot_mutate_scientific_policy_or_tasks(self):
        changed = deepcopy(self.plan)
        changed["tasks"][controls.task_name(4)]["solar_scale"] = 2.
        changed["task_sha256"][controls.task_name(4)] = controls.canonical(changed["tasks"][controls.task_name(4)])
        changed["plan_sha256"] = controls.canonical({k: v for k, v in changed.items() if k != "plan_sha256"})
        (self.directory / "plan.json").write_bytes(controls.encoded(changed))
        with self.assertRaisesRegex(ValueError, "parameters changed"):
            controls.read_plan(self.directory)

    def test_changed_baseline_bytes_are_rejected(self):
        target = self.fixture.directory / "report.json"
        target.write_bytes(target.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "Baseline input bytes changed"):
            controls.read_plan(self.directory)

    def test_result_corruption_is_rejected_before_report(self):
        self.save_all()
        target = next((self.directory / "results").glob("*.part001"))
        target.write_bytes(target.read_bytes()[:-1] + b"x")
        with self.assertRaisesRegex(ValueError, "bytes changed"):
            controls.analyze(self.directory)


if __name__ == "__main__":
    unittest.main()
