"""Synthetic checks of mathematics/measurement code; no plant observations."""

import math
import unittest

from research_dynamics import (GOLDEN_ANGLE_DEGREES, bootstrap_mean_interval,
                               circular_distance_degrees, classify_phase_lock,
                               equal_plant_mean, evolve_difference, interval_decision,
                               phase_difference_rate, phase_rates, plant_golden_error,
                               scale_charge_assuming_calibration, sector_contrast)


class TwoOscillatorTests(unittest.TestCase):
    def test_pair_normalization_and_mean_phase_invariant(self):
        for theta1, theta2 in [(0.8, -0.5), (-1.9, 0.3), (0, math.pi / 2)]:
            first, second = phase_rates(theta1, theta2, 1.7, 0.9, 2.4)
            self.assertAlmostEqual(first - second, phase_difference_rate(theta1 - theta2, 0.8, 2.4))
            self.assertAlmostEqual((first + second) / 2, 1.3)
        first, second = phase_rates(math.pi / 2, 0, 0, 0, 2)
        self.assertAlmostEqual(first, -1)
        self.assertAlmostEqual(second, 1)

    def test_known_stable_and_unstable_roots(self):
        lock = classify_phase_lock(1, 2)
        self.assertEqual(lock.regime, "locked")
        self.assertAlmostEqual(lock.stable_phase, math.pi / 6)
        self.assertAlmostEqual(lock.unstable_phase, 5 * math.pi / 6)
        self.assertAlmostEqual(lock.stable_linear_rate, -math.sqrt(3))
        for root in (lock.stable_phase, lock.unstable_phase):
            self.assertAlmostEqual(phase_difference_rate(root, 1, 2), 0)
        self.assertGreater(phase_difference_rate(lock.stable_phase - 0.01, 1, 2), 0)
        self.assertLess(phase_difference_rate(lock.stable_phase + 0.01, 1, 2), 0)
        self.assertLess(phase_difference_rate(lock.unstable_phase - 0.01, 1, 2), 0)
        self.assertGreater(phase_difference_rate(lock.unstable_phase + 0.01, 1, 2), 0)

    def test_negative_detuning_is_symmetric(self):
        plus, minus = classify_phase_lock(0.7, 1), classify_phase_lock(-0.7, 1)
        self.assertAlmostEqual(minus.stable_phase, -plus.stable_phase)
        self.assertAlmostEqual(minus.stable_linear_rate, plus.stable_linear_rate)

    def test_critical_points_exist_but_are_only_one_sided_stable(self):
        for sign in (-1, 1):
            lock = classify_phase_lock(sign * 2, 2)
            self.assertEqual(lock.regime, "critical_semistable")
            self.assertIsNone(lock.stable_phase)
            self.assertAlmostEqual(phase_difference_rate(lock.critical_phase, sign * 2, 2), 0)
            for displacement in (-0.01, 0.01):
                self.assertGreater(sign * phase_difference_rate(lock.critical_phase + displacement, sign * 2, 2), 0)

    def test_no_tolerance_erases_critical_boundary(self):
        self.assertEqual(classify_phase_lock(math.nextafter(1, 0), 1).regime, "locked")
        self.assertEqual(classify_phase_lock(1, 1).regime, "critical_semistable")
        self.assertEqual(classify_phase_lock(math.nextafter(1, 2), 1).regime, "drifting")

    def test_zero_coupling_distinguishes_neutrality_from_drift(self):
        self.assertEqual(classify_phase_lock(0, 0).regime, "neutral_continuum")
        self.assertEqual(classify_phase_lock(0.4, 0).regime, "drifting")
        self.assertAlmostEqual(evolve_difference(0.3, 0.4, 0, 5), 2.3)
        self.assertEqual(evolve_difference(0.3, 0, 0, 5), 0.3)

    def test_unlocked_flow_has_a_fixed_sign(self):
        for sign in (-1, 1):
            self.assertEqual(classify_phase_lock(sign * 3, 2).regime, "drifting")
            for i in range(101):
                self.assertGreaterEqual(sign * phase_difference_rate(i * math.tau / 100, sign * 3, 2), 1)

    def test_rk4_matches_independent_closed_form_for_identical_frequencies(self):
        # tan(delta(t)/2) = tan(delta(0)/2) exp(-K*t), on (-pi, pi).
        for initial in (-1.2, 0.8, 2.5):
            exact = 2 * math.atan(math.tan(initial / 2) * math.exp(-1.3 * 2.1))
            self.assertAlmostEqual(evolve_difference(initial, 0, 1.3, 2.1), exact, places=9)

    def test_rejects_nonfinite_and_out_of_scope_parameters(self):
        for invalid in (float("nan"), float("inf"), True):
            with self.assertRaises(ValueError):
                classify_phase_lock(invalid, 1)
        with self.assertRaises(ValueError):
            classify_phase_lock(0, -1)
        with self.assertRaises(ValueError):
            evolve_difference(0, 0, 1, 1, max_step=0)


class MeasurementTests(unittest.TestCase):
    def test_charge_requires_additional_dimensional_information(self):
        with self.assertRaises(ValueError):
            scale_charge_assuming_calibration(45)
        big = scale_charge_assuming_calibration(45, coulombs_per_unit=1)
        small = scale_charge_assuming_calibration(45, coulombs_per_unit=1e-6)
        self.assertEqual(big, 45)
        self.assertAlmostEqual(small, 0.000045)
        self.assertAlmostEqual(big / small, 1_000_000)

    def test_circular_distance_respects_wrap_and_known_non_golden_pattern(self):
        self.assertEqual(circular_distance_degrees(359, 1), 2)
        self.assertAlmostEqual(circular_distance_degrees(180, GOLDEN_ANGLE_DEGREES), 42.49223594996215)
        self.assertAlmostEqual(GOLDEN_ANGLE_DEGREES, 137.50776405003785)

    def test_handedness_is_frozen_per_plant_not_refit_per_observation(self):
        g = GOLDEN_ANGLE_DEGREES
        self.assertAlmostEqual(plant_golden_error([-g, -g - 360], chirality=-1), 0)
        self.assertGreater(plant_golden_error([g, -g], chirality=1), 40)
        with self.assertRaises(ValueError):
            plant_golden_error([], chirality=1)

    def test_plants_not_organs_are_the_independent_units(self):
        one = plant_golden_error([GOLDEN_ANGLE_DEGREES] * 100, chirality=1)
        other = plant_golden_error([180], chirality=1)
        self.assertAlmostEqual(equal_plant_mean({"plant-a": one, "plant-b": other}), other / 2)
        self.assertNotAlmostEqual(equal_plant_mean({"plant-a": one, "plant-b": other}), other / 101)

    def test_sector_contrast_distinguishes_uniform_pattern_from_no_signal(self):
        self.assertEqual(sector_contrast([5] * 24), 0)
        self.assertAlmostEqual(sector_contrast([1] * 12 + [9] * 12), 0.8)
        self.assertAlmostEqual(sector_contrast([3] * 12 + [27] * 12), 0.8)
        self.assertAlmostEqual(sector_contrast([1e308] * 12 + [1.5e308] * 12), 0.2)
        for missing in ([0] * 24, [1] * 23, [-1] + [1] * 23):
            with self.assertRaises(ValueError):
                sector_contrast(missing)

    def test_bootstrap_is_replayable_and_counts_plants(self):
        values = {"a": 2, "b": 3, "c": 8, "d": 11}
        first = bootstrap_mean_interval(values, resamples=200)
        self.assertEqual(first, bootstrap_mean_interval(values, resamples=200))
        self.assertEqual(first["n_units"], 4)
        constant = bootstrap_mean_interval({"a": 7, "b": 7}, resamples=50)
        self.assertEqual((constant["lower"], constant["mean"], constant["upper"]), (7, 7, 7))

    def test_stratified_bootstrap_preserves_fixed_block_composition(self):
        values = {"a": 1, "b": 1, "c": 9, "d": 9}
        strata = {"a": "day1", "b": "day1", "c": "day2", "d": "day2"}
        result = bootstrap_mean_interval(values, strata=strata, resamples=100)
        self.assertEqual((result["lower"], result["upper"]), (5, 5))
        self.assertEqual(result["n_strata"], 2)
        self.assertEqual(result, bootstrap_mean_interval(dict(reversed(list(values.items()))),
                                                        strata=strata, resamples=100))
        with self.assertRaises(ValueError):
            bootstrap_mean_interval(values, strata={"a": "day1"}, resamples=100)

    def test_empirical_decisions_leave_uncertainty_and_equality_unresolved(self):
        self.assertEqual(interval_decision(3, 10, 15, direction="at_most"), "supported_in_scope")
        self.assertEqual(interval_decision(16, 20, 15, direction="at_most"), "falsified_in_scope")
        self.assertEqual(interval_decision(10, 18, 15, direction="at_most"), "inconclusive")
        self.assertEqual(interval_decision(15, 15, 15, direction="at_most"), "inconclusive")
        self.assertEqual(interval_decision(0.2, 0.3, 0.1, direction="at_least"), "supported_in_scope")
        self.assertEqual(interval_decision(-0.3, 0, 0.1, direction="at_least"), "falsified_in_scope")


if __name__ == "__main__":
    unittest.main()
