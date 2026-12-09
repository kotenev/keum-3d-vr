"""Independent checks of signed integration, cancellation, and temporal gaps."""
from copy import deepcopy
from decimal import Decimal
import json
import math
import unittest

from .atmosphere_error_budget import common_grid_ozone_budget, differential_temporal_change


def result(edges, initial, final):
    return {"grid": {"z_edges_m": edges}, "initial_concentrations_m3": {"O3": initial},
            "concentrations_m3": {"O3": final}}


class CommonGridBudgetTests(unittest.TestCase):
    def setUp(self):
        self.coarse = result([0, 1, 2], [4, 4], [13, 7])
        self.fine = result([0, .5, 1, 1.5, 2], [4, 4, 4, 4], [9, 9, 10, 10])

    def test_signed_cancellation_and_change_from_initial(self):
        actual = common_grid_ozone_budget(self.coarse, self.fine)
        self.assertEqual(actual["final"]["signed_coarse_minus_fine_m2"], [4, -3])
        self.assertEqual(actual["final"]["coarse_cell_columns_m2"], [13, 7])
        self.assertEqual(actual["final"]["fine_cell_columns_m2"], [9, 10])
        self.assertEqual(actual["final"]["net_signed_difference_m2"], 1)
        self.assertEqual(actual["final"]["absolute_net_difference_m2"], 1)
        self.assertEqual(actual["final"]["l1_cell_difference_m2"], 7)
        self.assertEqual(actual["final"]["cancellation_ratio_l1_over_abs_net"], 7)
        self.assertEqual(actual["final"]["retained_fraction_abs_net_over_l1"], 1 / 7)
        self.assertEqual(actual["change_from_initial"]["signed_coarse_minus_fine_m2"], [4, -3])
        self.assertEqual(actual["initial"]["l1_cell_difference_m2"], 0)
        self.assertIsNone(actual["initial"]["cancellation_ratio_l1_over_abs_net"])
        self.assertIsNone(actual["initial"]["retained_fraction_abs_net_over_l1"])
        self.assertFalse(actual["convergence_established"])
        json.dumps(actual, allow_nan=False)

    def test_complete_cancellation_keeps_nonzero_l1(self):
        self.coarse["concentrations_m3"]["O3"][1] = 6
        values = common_grid_ozone_budget(self.coarse, self.fine)["final"]
        self.assertEqual(values["net_signed_difference_m2"], 0)
        self.assertEqual(values["l1_cell_difference_m2"], 8)
        self.assertIsNone(values["cancellation_ratio_l1_over_abs_net"])
        self.assertEqual(values["retained_fraction_abs_net_over_l1"], 0)

    def test_declared_common_grid_changes_partition_not_net(self):
        actual = common_grid_ozone_budget(self.coarse, self.fine, common_edges_m=[0, 2])
        self.assertEqual(actual["common_cells"], 1)
        self.assertEqual(actual["final"]["signed_coarse_minus_fine_m2"], [1])
        self.assertEqual(actual["final"]["l1_cell_difference_m2"], 1)
        self.assertEqual(actual["final"]["retained_fraction_abs_net_over_l1"], 1)

    def test_projection_difference_and_evolution_difference_are_separate(self):
        coarse = result([0, 1], [10], [11])
        fine = result([0, .5, 1], [8, 8], [10, 10])
        actual = common_grid_ozone_budget(coarse, fine)
        self.assertEqual(actual["initial"]["net_signed_difference_m2"], 2)
        self.assertEqual(actual["final"]["net_signed_difference_m2"], 1)
        self.assertEqual(actual["change_from_initial"]["net_signed_difference_m2"], -1)

    def test_nonuniform_nested_cells_match_independent_decimal_arithmetic(self):
        coarse = result([0, 1, 4], [2, 3], [4, 5])
        fine = result([0, .25, 1, 2, 4], [1, 2, 3, 4], [3, 5, 7, 9])
        actual = common_grid_ozone_budget(coarse, fine)["final"]
        expected = [Decimal(4) - (Decimal(3) / 4 + Decimal(5) * 3 / 4),
                    Decimal(5) * 3 - (Decimal(7) + Decimal(9) * 2)]
        self.assertEqual(actual["signed_coarse_minus_fine_m2"], list(map(float, expected)))
        self.assertEqual(actual["net_signed_difference_m2"], float(sum(expected)))

    def test_fsum_preserves_small_signed_layer_contribution(self):
        coarse = result([0, 3], [1e16], [1e16])
        fine = result([0, 1, 2, 3], [1e16, 1, 2e16], [1e16, 1, 2e16])
        actual = common_grid_ozone_budget(coarse, fine)["final"]
        self.assertEqual(actual["signed_coarse_minus_fine_m2"], [-1])
        self.assertEqual(actual["net_signed_difference_m2"], -1)

    def test_identical_grids_and_inputs_are_not_mutated(self):
        before = deepcopy(self.coarse)
        actual = common_grid_ozone_budget(self.coarse, self.coarse)
        self.assertEqual(actual["final"]["l1_cell_difference_m2"], 0)
        self.assertEqual(self.coarse, before)

    def test_wrong_grid_domains_nesting_and_common_interfaces_fail(self):
        for edges in ([0, .5, 1, 1.5, 3], [0, .5, 1.1, 1.5, 2],
                      [0, 1, .5, 1.5, 2], [0, .5, .5, 1.5, 2]):
            with self.subTest(edges=edges):
                broken = deepcopy(self.fine)
                broken["grid"]["z_edges_m"] = edges
                with self.assertRaises(ValueError):
                    common_grid_ozone_budget(self.coarse, broken)
        for common in ([0, 1], [0, .5, 2], [0, 2, 1], [0, 0, 2], []):
            with self.subTest(common=common), self.assertRaises(ValueError):
                common_grid_ozone_budget(self.coarse, self.fine, common_edges_m=common)

    def test_nearly_coincident_edges_are_not_silently_matched(self):
        self.fine["grid"]["z_edges_m"][2] = math.nextafter(1.0, 2.0)
        with self.assertRaisesRegex(ValueError, "every coarse edge exactly"):
            common_grid_ozone_budget(self.coarse, self.fine)

    def test_nonfinite_negative_boolean_and_malformed_fields_fail(self):
        for field in ("initial_concentrations_m3", "concentrations_m3"):
            for value in (float("nan"), float("inf"), -1, True, "1", None):
                with self.subTest(field=field, value=value):
                    broken = deepcopy(self.coarse)
                    broken[field]["O3"][0] = value
                    with self.assertRaises(ValueError):
                        common_grid_ozone_budget(broken, self.fine)
            for shape in ([], [1], [1, 2, 3], "12", None):
                with self.subTest(field=field, shape=shape):
                    broken = deepcopy(self.coarse)
                    broken[field]["O3"] = shape
                    with self.assertRaises(ValueError):
                        common_grid_ozone_budget(broken, self.fine)
        for invalid in ({}, None, {"grid": []}, {"grid": {"z_edges_m": [0]}}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                common_grid_ozone_budget(invalid, self.fine)
        for edge in (-1, float("nan"), float("inf"), True):
            broken = deepcopy(self.coarse)
            broken["grid"]["z_edges_m"][0] = edge
            with self.subTest(edge=edge), self.assertRaises(ValueError):
                common_grid_ozone_budget(broken, self.fine)

    def test_finite_input_with_overflowing_column_fails(self):
        huge = result([0, 1e308], [1e308], [1e308])
        with self.assertRaisesRegex(ValueError, "nonfinite"):
            common_grid_ozone_budget(huge, huge)


class DifferentialTemporalTests(unittest.TestCase):
    def test_large_common_temporal_shift_cancels(self):
        actual = differential_temporal_change(1000, 990, 101000, 100990)
        self.assertEqual(actual["coarse_grid_temporal_change"], 100000)
        self.assertEqual(actual["fine_grid_temporal_change"], 100000)
        self.assertEqual(actual["signed_gap_at_coarse_dt"], 10)
        self.assertEqual(actual["signed_gap_at_fine_dt"], 10)
        self.assertEqual(actual["difference_of_differences"], 0)
        self.assertEqual(actual["absolute_differential_change"], 0)

    def test_signed_differential_change_and_shift_identity(self):
        actual = differential_temporal_change(110, 100, 105, 97)
        self.assertEqual(actual["coarse_grid_temporal_change"], -5)
        self.assertEqual(actual["fine_grid_temporal_change"], -3)
        self.assertEqual(actual["difference_of_differences"], -2)
        self.assertEqual(actual["grid_shift_difference"], -2)
        self.assertEqual(actual["absolute_differential_change"], 2)
        self.assertEqual(actual["compensated_four_value_difference"], -2)
        self.assertEqual(actual["floating_point_identity_residual"], 0)
        self.assertFalse(actual["rigorous_error_bound"])

    def test_rounding_identity_discrepancy_is_preserved(self):
        actual = differential_temporal_change(1e16, 1, 1e16, 2)
        self.assertEqual(actual["difference_of_differences"], -2)
        self.assertEqual(actual["grid_shift_difference"], -1)
        self.assertEqual(actual["compensated_four_value_difference"], -1)
        self.assertEqual(actual["floating_point_identity_residual"], -1)

    def test_zero_and_invalid_metrics(self):
        self.assertEqual(differential_temporal_change(0, 0, 0, 0)["difference_of_differences"], 0)
        for value in (-1, True, None, "1", float("nan"), float("inf")):
            for index in range(4):
                values = [1, 1, 1, 1]
                values[index] = value
                with self.subTest(value=value, index=index), self.assertRaises(ValueError):
                    differential_temporal_change(*values)


if __name__ == "__main__":
    unittest.main()
