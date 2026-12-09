"""Independent integral/conservation checks for opt-in vertical projection.

The saved legacy fixture was generated before this change from the preserved
1e0a279 source snapshot. It retains hashes of the three original source files.
It is a compatibility check, not a physical reference atmosphere measurement.
"""
import json
import math
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np
from scipy.integrate import quad

from . import coupled, photodata
from .column_profiles import log_linear_cell_means, normalized_exponential_cell_means
from .settings import Experiment, json_ready


class LogLinearIntegralTests(unittest.TestCase):
    def test_constant_and_nearly_constant_profiles(self):
        edges = [0.1, 0.3, 0.9]
        np.testing.assert_allclose(log_linear_cell_means([0, 1], [7, 7], edges), 7,
                                   rtol=2e-15)
        result = log_linear_cell_means([0, 1], [3, 3 * (1 + 1e-12)], [0, 1])
        np.testing.assert_allclose(result, [3 * (1 + 0.5e-12)], rtol=2e-15)

    def test_exact_exponential_on_irregular_cells(self):
        native = np.array([0., .2, 1., 3., 7.])
        edges = np.array([.13, .7, 2.4, 6.8])
        rate = -.7
        expected = 12 * (np.exp(rate * edges[1:]) - np.exp(rate * edges[:-1])) / (rate * np.diff(edges))
        actual = log_linear_cell_means(native, 12 * np.exp(rate * native), edges)
        np.testing.assert_allclose(actual, expected, rtol=4e-15)

    def test_multiple_native_knots_match_independent_adaptive_quadrature(self):
        native = np.array([0., 1., 3., 7.])
        values = np.exp([0., 2., -1., 3.])
        edges = np.array([.25, 2.4, 6.6])
        expected = [quad(lambda z: np.exp(np.interp(z, native, np.log(values))), lower, upper,
                         points=native[(native > lower) & (native < upper)],
                         epsabs=1e-12, epsrel=1e-12)[0] / (upper - lower)
                    for lower, upper in zip(edges, edges[1:])]
        np.testing.assert_allclose(log_linear_cell_means(native, values, edges), expected,
                                   rtol=1e-13)

    def test_large_density_contrasts_do_not_overflow_the_mean(self):
        expected = (1e200 - 1e-200) / (400 * math.log(10))
        for values in ([1e-200, 1e200], [1e200, 1e-200]):
            with self.subTest(values=values):
                np.testing.assert_allclose(log_linear_cell_means([0, 1], values, [0, 1]),
                                           expected, rtol=5e-14)

    def test_every_coarse_cell_conserves_its_integral_under_nonuniform_splitting(self):
        native = [0., 1., 3., 7.]
        values = [5., 12., .2, 17.]
        coarse = np.array([.2, 2.7, 6.9])
        fine = np.array([.2, .4, 1.2, 2.7, 3., 6., 6.9])
        cm = log_linear_cell_means(native, values, coarse)
        fm = log_linear_cell_means(native, values, fine)
        for i, (lower, upper) in enumerate(zip(coarse, coarse[1:])):
            inside = (fine[:-1] >= lower) & (fine[1:] <= upper)
            self.assertAlmostEqual(float(np.dot(fm[inside], np.diff(fine)[inside]))
                                   / (cm[i] * (upper - lower)), 1, places=14)

    def test_invalid_profiles_and_extrapolation_fail_explicitly(self):
        cases = [([0, 0], [1, 2], [0, 1]), ([0, 1], [1], [0, 1]),
                 ([0, 1], [1, 0], [0, 1]), ([0, 1], [-1, 2], [0, 1]),
                 ([0, 1], [1, np.inf], [0, 1]), ([0, 1], [1, 2], [-.1, 1]),
                 ([0, 1], [1, 2], [0, 1.1]), ([0, 1], [1, 2], [0, 0]),
                 ([0, np.nan], [1, 2], [0, 1]), ([0, 1], [1, 2], [[0, 1]])]
        for args in cases:
            with self.subTest(args=args), self.assertRaises(ValueError):
                log_linear_cell_means(*args)


class ExponentialAerosolTests(unittest.TestCase):
    def test_layer_fractions_match_analytic_cumulative_distribution(self):
        edges = np.array([213., 550., 1275., 3444., 5000., 100000.])
        scale = 1200.
        cdf = (1 - np.exp(-(edges - edges[0]) / scale)) / (1 - np.exp(-(edges[-1] - edges[0]) / scale))
        actual = normalized_exponential_cell_means(edges, scale)
        np.testing.assert_allclose(actual * np.diff(edges), np.diff(cdf), rtol=2e-14)
        self.assertAlmostEqual(float(np.dot(actual, np.diff(edges))), 1, places=15)

    def test_cell_columns_are_invariant_under_refinement_and_altitude_offset(self):
        coarse = np.array([213., 701., 2300., 19000.])
        fine = np.unique(np.concatenate([np.linspace(a, b, 5) for a, b in zip(coarse, coarse[1:])]))
        cm = normalized_exponential_cell_means(coarse, 1200.)
        fm = normalized_exponential_cell_means(fine, 1200.)
        np.testing.assert_allclose((fm * np.diff(fine)).reshape(3, 4).sum(axis=1),
                                   cm * np.diff(coarse), rtol=3e-15)
        np.testing.assert_array_equal(normalized_exponential_cell_means(coarse - 1e6, 1200.), cm)

    def test_optics_receives_the_exact_prescribed_aerosol_cell_columns(self):
        edges = np.array([213., 1000., 5000., 100000.])
        config = Experiment(vertical_profile_policy="conservative", aerosol_optical_depth_550=.2)
        optics = coupled.build_optics(config, edges, np.array([550., 600.]), np.full(3, 250.),
                                      np.zeros(3), {"O3": np.zeros(3)})
        actual = (optics["absorption_m_inv"] + optics["scattering_m_inv"])[:, 0] * np.diff(edges)
        cumulative = np.exp(-edges / 1200.)
        expected = .2 * (cumulative[:-1] - cumulative[1:]) / (cumulative[0] - cumulative[-1])
        np.testing.assert_allclose(actual, expected, rtol=3e-15)
        self.assertAlmostEqual(float(actual.sum()), .2, places=15)

    def test_invalid_scale_and_grid_fail(self):
        for scale in (0, -1, np.nan, np.inf):
            with self.subTest(scale=scale), self.assertRaises(ValueError):
                normalized_exponential_cell_means([0, 1000], scale)
        for edges in ([0], [0, 0], [1, 0], [0, np.nan]):
            with self.subTest(edges=edges), self.assertRaises(ValueError):
                normalized_exponential_cell_means(edges, 1200)


class AtmosphereProjectionTests(unittest.TestCase):
    def test_afgl_columns_match_independent_quadrature_on_all_four_grids(self):
        raw = json.loads((photodata.DATA / "atmosphere_reference.json").read_text())
        native = np.array(raw["altitude_m"])
        fields = {"air": raw["air_number_density_m3"], **raw["concentrations_m3"]}
        for lower in (0., 213., 5000.):
            exact = {name: quad(lambda z: np.exp(np.interp(z, native, np.log(values))), lower, 100000.,
                                points=native[(native > lower) & (native < 100000.)],
                                epsabs=1e-10, epsrel=1e-12, limit=200)[0]
                     for name, values in fields.items()}
            for refinement in (1, 2, 4, 8):
                edges, _ = Experiment(surface_altitude_m=lower, vertical_refinement=refinement).grids()
                result = photodata.reference_atmosphere(edges, vertical_profile_policy="conservative")
                output = {"air": result["air_number_density_m3"], **result["concentrations_m3"]}
                for name, target in exact.items():
                    with self.subTest(lower=lower, refinement=refinement, species=name):
                        self.assertAlmostEqual(float(np.dot(output[name], np.diff(edges))) / target,
                                               1, places=13)
                np.testing.assert_allclose(sum(result["concentrations_m3"].values()),
                                           result["air_number_density_m3"], rtol=2e-15)

    def test_temperature_and_pressure_remain_prescribed_centre_values(self):
        edges = [213., 1050., 18725., 53250., 100000.]
        legacy = photodata.reference_atmosphere(edges)
        conservative = photodata.reference_atmosphere(edges, vertical_profile_policy="conservative")
        for field in ("T_K", "pressure_Pa"):
            np.testing.assert_array_equal(conservative[field], legacy[field])
        self.assertIn("centre", conservative["diagnostics"]["temperature_representation"])
        self.assertIn("not reconstructed", conservative["diagnostics"]["pressure_representation"])

    def test_real_coupling_initializes_conservative_columns(self):
        edges = np.array([0., 1735., 17031., 54623., 100000.])
        waves = np.array([360., 550., 830.])
        parameters = {"vertical_profile_policy": "conservative", "duration_s": 0.,
                      "solar_scale": 0., "n_streams": 2}
        with patch.object(Experiment, "grids", return_value=(edges, waves)):
            result = coupled.run_experiment(parameters)
        expected = photodata.reference_atmosphere(edges, vertical_profile_policy="conservative")
        np.testing.assert_array_equal(result["initial_concentrations_m3"]["O3"],
                                      expected["concentrations_m3"]["O3"])
        self.assertEqual(result["parameters"]["vertical_profile_policy"], "conservative")
        self.assertEqual(result["background"]["provenance"]["vertical_profile_policy"], "conservative")
        self.assertEqual(result["optics"]["diagnostics"]["aerosol_vertical_projection"]["policy"], "conservative")

    def test_saved_legacy_profile_optics_and_parameter_contract_remain_unchanged(self):
        fixture = json.loads((Path(__file__).with_name("testdata") / "vertical_legacy.json").read_text())
        config = Experiment.from_dict(fixture["parameters"])
        self.assertEqual(config.to_dict(), fixture["parameters"])
        self.assertNotIn("vertical_profile_policy", config.to_dict())
        reference = photodata.reference_atmosphere(fixture["edges_m"])
        optics = coupled.build_optics(config, fixture["edges_m"], fixture["wavelengths_nm"],
                                      reference["T_K"], reference["air_number_density_m3"],
                                      reference["concentrations_m3"])
        # Comparing every saved field also catches accidental legacy metadata
        # changes while allowing normal floating-library rounding differences.
        def compare(actual, expected):
            actual = json_ready(actual)
            if isinstance(expected, dict):
                self.assertEqual(set(actual), set(expected))
                for key in expected:
                    compare(actual[key], expected[key])
            elif isinstance(expected, list):
                self.assertEqual(len(actual), len(expected))
                for a, b in zip(actual, expected):
                    compare(a, b)
            elif isinstance(expected, (int, float)) and not isinstance(expected, bool):
                np.testing.assert_allclose(actual, expected, rtol=5e-14, atol=0)
            else:
                self.assertEqual(actual, expected)
        compare(reference, fixture["reference"])
        compare({k: v for k, v in optics.items() if k != "phase_function"}, fixture["optics"])
        phases = [[optics["phase_function"](np.array([-1., .2, 1.]), i, j)
                   for j in range(len(fixture["wavelengths_nm"]))]
                  for i in range(len(fixture["edges_m"]) - 1)]
        compare(phases, fixture["phase_samples"])

    def test_opt_in_policy_is_serialized_and_invalid_modes_are_rejected(self):
        legacy = Experiment.from_dict({"vertical_profile_policy": "legacy_midpoint"})
        self.assertNotIn("vertical_profile_policy", legacy.to_dict())
        opted = Experiment.from_dict({"vertical_profile_policy": "conservative"})
        self.assertEqual(Experiment.from_dict(opted.to_dict()), opted)
        for invalid in ("unknown", None, False, [], {}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                Experiment.from_dict({"vertical_profile_policy": invalid})
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                photodata.reference_atmosphere([0, 1000], vertical_profile_policy=invalid)


if __name__ == "__main__":
    unittest.main()
