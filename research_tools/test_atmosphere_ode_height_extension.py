"""Append-only four-grid provenance checks with synthetic raw-field fixtures."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from . import atmosphere_ode_height_extension as extension
from . import test_atmosphere_ode_controls as control_tests


class OdeHeightExtensionTests(unittest.TestCase):
    def setUp(self):
        self.fixture = control_tests.FrozenControlTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.save_all()
        context = patch.object(extension, "UPSTREAM", self.fixture.directory)
        context.start()
        self.addCleanup(context.stop)
        self.directory = self.fixture.fixture.root / "height-extension"
        self.plan = extension.prepare(self.directory)

    def save_new(self):
        for name, parameters in self.plan["tasks"].items():
            level = parameters["vertical_refinement"]
            result = self.fixture.fixture.result(extension.previous.task_name(level, 2.5))
            result["parameters"] = deepcopy(parameters)
            # This fixture tests provenance and raw-field replay. Use a
            # well-conditioned mixed-error sequence: a smaller .001 term leaves
            # an almost-zero order spread, where relative-only comparison of
            # the independent log2 and bisection calculations can reject
            # roundoff. This does not fix that auditor limitation or change
            # any physical result, frozen analysis code or convergence gate.
            factor = 1 + .1 / level**3
            for key in ("initial_concentrations_m3", "concentrations_m3"):
                result[key] = {species: [v * factor for v in values]
                               for species, values in result[key].items()}
            for key in ("direct_down_flux_W_m2_nm", "diffuse_down_flux_W_m2_nm"):
                result["radiation"][key] = [[v * factor for v in row] for row in result["radiation"][key]]
            result["emission_lines"][0]["photons_m3_s"] = [v * factor for v in result["emission_lines"][0]["photons_m3_s"]]
            for row in result["history"]:
                row["surface_direct_W_m2"] *= factor
                row["surface_diffuse_W_m2"] *= factor
                row["species_columns_m2"] = {key: value * factor for key, value in row["species_columns_m2"].items()}
                row["emission_lines"]["A_6300"]["vertical_R"] *= factor
            extension.previous.save_result(self.directory, self.plan, name, result, .01)

    def test_only_missing_coarse_grids_are_new_and_original_policy_is_unchanged(self):
        self.assertEqual(self.plan["new_tasks"], ["r1_dt2p5_rtol1e8", "r2_dt2p5_rtol1e8"])
        self.assertEqual(set(self.plan["upstream_reuse"]), {"r4_dt2p5_rtol1e8", "r8_dt2p5_rtol1e8"})
        self.assertEqual(self.plan["policy"]["original_conditional_policy"], extension.previous.convergence.POLICY)
        for parameters in self.plan["tasks"].values():
            nominal = self.fixture.fixture.plan["tasks"][extension.previous.task_name(parameters["vertical_refinement"], 2.5)]
            self.assertEqual(parameters, {**nominal, "chemistry_rtol": 1e-8})

    def test_incomplete_extension_cannot_analyze_or_run_solver_implicitly(self):
        with self.assertRaises((ValueError, FileNotFoundError)):
            extension.analyze(self.directory)
        self.fixture.fixture.fixture.forbidden_solver.assert_not_called()
        self.assertFalse((self.directory / "report.json").exists())

    def test_roundtrip_reintegrates_four_grids_without_replacing_upstream(self):
        self.save_new()
        before = {p.relative_to(self.fixture.directory).as_posix(): p.read_bytes()
                  for p in self.fixture.directory.rglob("*") if p.is_file()}
        report = extension.analyze(self.directory)
        extension.write_new(self.directory / "report.json", report)
        self.assertTrue(extension.verify(self.directory)["verification_passed"])
        self.assertEqual(report["total_parameter_points"], 4)
        self.assertEqual(report["new_coupled_runs"], 2)
        self.assertEqual(report["reused_coupled_runs"], 2)
        self.assertFalse(report["upstream_two_grid_report_replaced"])
        self.assertFalse(report["full_multidimensional_convergence_established"])
        self.assertTrue(all(row["reported_gate_consistent"] for row in report["independent_order_checks"].values()))
        self.assertEqual(before, {p.relative_to(self.fixture.directory).as_posix(): p.read_bytes()
                                  for p in self.fixture.directory.rglob("*") if p.is_file()})
        self.fixture.fixture.fixture.forbidden_solver.assert_not_called()

    def test_rehashed_plan_cannot_relax_existing_height_threshold(self):
        changed = deepcopy(self.plan)
        changed["policy"]["original_conditional_policy"]["relative_tolerance"] = .5
        changed["plan_sha256"] = extension.canonical({k: v for k, v in changed.items() if k != "plan_sha256"})
        (self.directory / "plan.json").write_bytes(extension.encoded(changed))
        with self.assertRaisesRegex(ValueError, "convergence policy"):
            extension.read_plan(self.directory)

    def test_changed_upstream_result_is_rejected(self):
        self.save_new()
        target = next((self.fixture.directory / "results").glob("r4*.part001"))
        original = target.read_bytes()
        target.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
        with self.assertRaisesRegex(ValueError, "bytes changed"):
            extension.analyze(self.directory)

    def test_reused_fine_grid_cannot_be_executed_as_new(self):
        with self.assertRaisesRegex(ValueError, "frozen new coarse"):
            extension.execute_task(str(self.directory), "r8_dt2p5_rtol1e8")
        self.fixture.fixture.fixture.forbidden_solver.assert_not_called()


if __name__ == "__main__":
    unittest.main()
