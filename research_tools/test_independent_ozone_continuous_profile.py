"""Analytical guards against hidden profile cancellation and invalid orders."""
import math
import unittest

from research_tools import independent_ozone_continuous_profile as audit

POLICY = {"minimum_observed_order": 0., "order_spread_relative_tolerance": .25,
          "relative_difference_noise_floor": 1e-8}


class ContinuousProfileTests(unittest.TestCase):
    def test_exact_overlap_on_non_nested_grids(self):
        profiles = [{"edges": [0., 1., 3.], "values": [1., 3.]},
                    {"edges": [0., .5, 2., 3.], "values": [2., 4., 0.]}]
        row = audit.linear_combination_norm(profiles, [1, -1])
        self.assertEqual(row["union_edges_m"], [0., .5, 1., 2., 3.])
        self.assertEqual(row["L1_m2"], 6.)
        self.assertEqual(row["signed_integral_m2"], 0.)
        self.assertEqual(row["component_columns_m2"], [7., 7.])

    def test_absolute_norm_detects_within_coarse_cell_cancellation(self):
        coarse = {"edges": [0., 1., 2.], "values": [10., 10.]}
        fine = {"edges": [0., .5, 1., 1.5, 2.], "values": [9., 11., 9., 11.]}
        row = audit.linear_combination_norm([coarse, fine], [1, -1])
        self.assertEqual(row["signed_integral_m2"], 0.)
        self.assertEqual(row["L1_m2"], 2.)

    def test_piecewise_constant_linear_function_has_first_order_L1(self):
        series = {}
        for level in audit.LEVELS:
            values = [10. + (i + .5) / level for i in range(level)]
            series[level] = {"edges": [i / level for i in range(level + 1)],
                             "O3": values, "initial_O3": values}
        row = audit.profile_analysis(series, POLICY)
        self.assertEqual([pair["L1_m2"] for pair in row["pairs"]], [1 / 16, 1 / 32, 1 / 64])
        self.assertEqual(row["observed_orders"], [1., 1.])
        self.assertTrue(row["conditional_continuous_L1_diagnostic_passed"])

    def test_common_temporal_shift_cancels_in_interaction_but_not_full_shift(self):
        def constant(value):
            return {"edges": [0., 2.], "values": [value]}
        interaction = audit.linear_combination_norm([constant(12.), constant(11.),
                                                    constant(10.), constant(9.)], [1, -1, -1, 1])
        shift = audit.linear_combination_norm([constant(12.), constant(10.)], [1, -1])
        self.assertEqual(interaction["L1_m2"], 0.)
        self.assertEqual(shift["L1_m2"], 4.)

    def test_decimal_preserves_small_resolved_difference_against_large_background(self):
        background, delta = float(2**70), float(2**18)
        left = {"edges": [0., 1., 2.], "values": [background + delta, background - delta]}
        right = {"edges": [0., 2.], "values": [background]}
        row = audit.linear_combination_norm([left, right], [1, -1])
        self.assertEqual(row["L1_m2"], 2 * delta)
        self.assertEqual(row["signed_integral_m2"], 0.)

    def test_identical_profiles_do_not_identify_a_convergence_order(self):
        series = {level: {"edges": [0., 1.], "O3": [10.], "initial_O3": [10.]} for level in audit.LEVELS}
        row = audit.profile_analysis(series, POLICY)
        self.assertEqual(row["observed_orders"], [])
        self.assertFalse(row["conditional_continuous_L1_diagnostic_passed"])

    def test_invalid_profiles_are_rejected(self):
        valid = {"edges": [0., 1.], "values": [1.]}
        for invalid in ({"edges": [0., 1.], "values": [-1.]},
                        {"edges": [0., 1.], "values": [math.nan]},
                        {"edges": [0., 2.], "values": [1.]},
                        {"edges": [0., 1., .5], "values": [1., 1.]},
                        {"edges": [0., 1.], "values": [True]}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                audit.linear_combination_norm([valid, invalid], [1, -1])


if __name__ == "__main__":
    unittest.main()
