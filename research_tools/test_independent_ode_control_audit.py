"""Independent arithmetic, evidence corruption and dependency-boundary checks."""
import json
import subprocess
import sys
import unittest

from . import independent_ode_control_audit as audit
from . import test_atmosphere_ode_controls as control_tests


def known_interaction():
    # Nominal (110,100), tight (108,103): gap 10 -> 5, shifts -2 and +3.
    return {"signed_spatial_gap_nominal": 10., "signed_spatial_gap_tight": 5.,
            "coarse_grid_tolerance_shift": -2., "fine_grid_tolerance_shift": 3.,
            "spatial_gap_shift": -5., "compensated_four_value_difference": -5.,
            "floating_point_identity_residual": 0., "absolute_nominal_spatial_gap": 10.,
            "coarse_shift_over_nominal_spatial_gap": .2,
            "fine_shift_over_nominal_spatial_gap": .3,
            "gap_shift_over_nominal_spatial_gap": .5,
            "rigorous_error_bound": False, "convergence_established": False}


class IndependentArithmeticTests(unittest.TestCase):
    def test_signed_difference_matches_exact_decimal_of_four_inputs(self):
        value = audit.check_interaction([110., 100., 108., 103.], known_interaction())
        self.assertEqual(value["rounded_exact_difference"], -5.)
        self.assertEqual(value["nested_subtraction_minus_exact_rounded"], 0.)
        self.assertTrue(value["reported_arithmetic_consistent"])

    def test_sign_error_cannot_hide_behind_absolute_reported_ratios(self):
        value = known_interaction()
        value["coarse_grid_tolerance_shift"] = 2.
        with self.assertRaisesRegex(ValueError, "arithmetic differs"):
            audit.check_interaction([110., 100., 108., 103.], value)

    def test_fabricated_rigorous_error_bound_is_rejected(self):
        value = known_interaction()
        value["rigorous_error_bound"] = True
        with self.assertRaisesRegex(ValueError, "scope"):
            audit.check_interaction([110., 100., 108., 103.], value)

    def test_zero_nominal_gap_must_not_generate_finite_percent(self):
        value = control_tests.controls.tolerance_interaction(100., 100., 101., 102.)
        self.assertTrue(audit.check_interaction([100., 100., 101., 102.], value)["reported_arithmetic_consistent"])
        value["gap_shift_over_nominal_spatial_gap"] = 0.
        with self.assertRaisesRegex(ValueError, "undefined denominator"):
            audit.check_interaction([100., 100., 101., 102.], value)

    def test_decimal_retains_small_four_term_cancellation(self):
        values = [1e16, 1., 1e16, 2.]
        value = control_tests.controls.tolerance_interaction(*values)
        result = audit.check_interaction(values, value)
        self.assertEqual(result["rounded_exact_difference"], -1.)
        self.assertEqual(result["nested_subtraction_minus_exact_rounded"], -1.)
        self.assertEqual(value["spatial_gap_shift"], -2.)

    def test_auditor_imports_with_only_standard_library(self):
        script = ("import json,sys; from research_tools import independent_ode_control_audit; "
                  "print(json.dumps(sorted(name for name in sys.modules if "
                  "name.startswith(('numpy','scipy','labs.','research_tools.atmosphere_')))))")
        completed = subprocess.run([sys.executable, "-S", "-c", script], cwd=audit.ROOT,
                                   check=True, capture_output=True, text=True)
        self.assertEqual(json.loads(completed.stdout), [])


class IndependentPartReaderTests(unittest.TestCase):
    def setUp(self):
        self.fixture = control_tests.FrozenControlTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.save_all()
        self.directory, self.plan = self.fixture.directory, self.fixture.plan
        self.name = self.plan["new_tasks"][0]

    def read(self):
        return audit.load_parts(audit.independent.Inputs(), self.directory, self.plan, self.name, "test")

    def test_independent_reader_binds_raw_parameters_and_full_fields(self):
        result, receipt = self.read()
        self.assertEqual(result, self.fixture.result(self.name))
        self.assertEqual(receipt["plan_sha256"], self.plan["plan_sha256"])
        self.fixture.fixture.fixture.forbidden_solver.assert_not_called()

    def test_missing_part_rejects_without_any_solver(self):
        next((self.directory / "results").glob(self.name + "*.part001")).unlink()
        with self.assertRaisesRegex(ValueError, "Missing"):
            self.read()
        self.fixture.fixture.fixture.forbidden_solver.assert_not_called()

    def test_corrupted_compressed_part_rejects_before_decompression(self):
        target = next((self.directory / "results").glob(self.name + "*.part001"))
        blob = target.read_bytes()
        target.write_bytes(blob[:-1] + bytes([blob[-1] ^ 1]))
        with self.assertRaisesRegex(ValueError, "hash or size"):
            self.read()

    def test_reordered_or_escaping_receipt_part_path_rejects(self):
        target = self.directory / "receipts" / (self.name + ".json")
        receipt = json.loads(target.read_text())
        receipt["parts"][0]["path"] = "../outside.part001"
        target.write_text(json.dumps(receipt))
        with self.assertRaisesRegex(ValueError, "reordered"):
            self.read()


if __name__ == "__main__":
    unittest.main()
