"""Analytic limits, independent path factorization and photon budgets."""
import json
import unittest

import numpy as np

from . import radiation
from .ionosphere import euv_photoionization, reference_thermosphere
from .upper_boundary import (
    AbsorptionScreen, euv_boundary_spectrum, reference_o2_screen,
    spherical_external_path_lengths,
)


class ExternalGeometryTests(unittest.TestCase):
    def test_vertical_beer_lambert_and_vacuum_are_exact(self):
        edges = [100000, 110000, 130000]
        beta = np.array([[2e-5, 0], [1e-5, 0]])
        screen = AbsorptionScreen(edges, [150, 550], beta)
        transmission = screen([0, 50000, 100000], 0)
        expected = np.tile([np.exp(-.4), 1], (3, 1))
        np.testing.assert_allclose(transmission, expected, rtol=2e-14)
        self.assertEqual(screen.transmittance([0, 100000], 0, wavelength_index=1).tolist(), [1., 1.])

    def test_boundary_tangent_path_uses_half_chord_not_secant(self):
        radius = 6371000.
        result = spherical_external_path_lengths([100000], [100000, 150000, 500000], 90)
        expected = np.sqrt((radius+500000)**2-(radius+100000)**2)
        self.assertAlmostEqual(result["path_lengths_m"].sum()/expected, 1, places=13)
        self.assertFalse(result["shadowed"][0])
        screen = AbsorptionScreen([100000, 500000], [150], [[1e-7]])
        transmission = screen([0, 50000, 100000], 90)[:, 0]
        self.assertTrue(np.all(np.diff(transmission) < 0))

    def test_twilight_lower_interface_is_not_treated_as_opaque_earth(self):
        result = spherical_external_path_lengths([0, 80000, 100000], [100000, 500000], 94)
        self.assertEqual(result["shadowed"].tolist(), [True, False, False])
        self.assertEqual(result["path_lengths_m"][0, 0], 0)
        self.assertTrue(np.all(result["path_lengths_m"][1:] > 0))
        self.assertTrue(spherical_external_path_lengths([100000], [100000, 500000], 180)["shadowed"][0])

    def test_screen_times_lower_path_matches_independent_full_shell_solution(self):
        lower = np.array([0., 50000., 100000.])
        upper = np.array([100000., 150000., 500000.])
        beta_low = np.array([[2e-6, 3e-9, 0], [3e-7, 4e-9, 0]])
        beta_high = np.array([[1e-7, 4e-9, 0], [2e-8, 1e-10, 0]])
        screen = AbsorptionScreen(upper, [130, 200, 550], beta_high)
        points = np.array([1000., 20000., 80000., 100000.])
        for angle in (0, 35, 88, 90, 92, 96, 180):
            with self.subTest(angle=angle):
                local = radiation.spherical_direct_transmittance(points, lower, beta_low, angle)
                full = radiation.spherical_direct_transmittance(
                    points, np.r_[lower, upper[1:]], np.vstack([beta_low, beta_high]), angle)
                np.testing.assert_allclose(local*screen(points, angle), full, rtol=2e-11, atol=1e-90)

    def test_constant_density_refinement_does_not_change_transmitted_beam(self):
        coarse = AbsorptionScreen([100000, 500000], [150, 200], [[1e-7, 3e-10]])
        fine = AbsorptionScreen(np.linspace(100000, 500000, 81), [150, 200],
                                np.tile([1e-7, 3e-10], (80, 1)))
        for angle in (0, 70, 90, 95):
            np.testing.assert_allclose(coarse([50000, 100000], angle),
                                       fine([50000, 100000], angle), rtol=2e-13)

    def test_plane_parallel_secant_and_large_radius_limit(self):
        edges = [100000, 110000, 140000]
        beta = [[1e-5, 3e-6], [3e-6, 8e-7]]
        plane = AbsorptionScreen(edges, [150, 200], beta, geometry="plane_parallel")
        sphere = AbsorptionScreen(edges, [150, 200], beta, earth_radius_m=1e12)
        tau = np.diff(edges) @ np.asarray(beta)
        expected = np.exp(-tau/.5)
        np.testing.assert_allclose(plane([0, 50000, 100000], 60), np.tile(expected, (3, 1)), rtol=1e-14)
        np.testing.assert_allclose(sphere([0, 50000, 100000], 60), plane([0, 50000, 100000], 60), rtol=1e-6)
        self.assertFalse(plane([100000], 90).any())
        self.assertFalse(plane([100000], 91).any())

    def test_invalid_or_overlapping_domains_do_not_silently_extrapolate(self):
        screen = AbsorptionScreen([100000, 500000], [150], [[1e-7]])
        for points, angle in (([-1], 0), ([100001], 0), ([np.nan], 0), ([0], np.nan), ([0], 181)):
            with self.subTest(points=points, angle=angle), self.assertRaises(ValueError):
                screen(points, angle)
        for index in (-1, 1, .5, True):
            with self.assertRaises(ValueError):
                screen.transmittance([0], 0, wavelength_index=index)
        with self.assertRaises(ValueError):
            AbsorptionScreen([100000, 100000], [150], [[1]])
        with self.assertRaises(ValueError):
            AbsorptionScreen([100000, 200000], [150], [[-1]])


class PackagedScreenTests(unittest.TestCase):
    def test_reference_o2_reduces_uv_and_exposes_unrepresented_absorption(self):
        screen = reference_o2_screen([121.6, 140, 150, 200, 300, 550])
        report = screen.boundary_report(0)
        json.dumps(report, allow_nan=False)
        transmission = np.asarray(report["transmittance"])
        self.assertTrue(np.all((transmission >= 0) & (transmission <= 1)))
        self.assertLess(transmission[2], .99)
        np.testing.assert_array_equal(transmission[-2:], [1, 1])
        diagnostics = report["diagnostics"]
        self.assertEqual(diagnostics["represented_absorbers"], ["O2"])
        self.assertEqual(diagnostics["outside_tabulated_o2_indices"], [4, 5])
        self.assertIn("O", diagnostics["unrepresented_absorbers_in_profile"])
        self.assertIn("N2", diagnostics["unrepresented_absorbers_in_profile"])
        self.assertIn("Not matched", diagnostics["lower_profile_consistency"])
        self.assertFalse(diagnostics["profile_is_observation"])
        self.assertTrue(diagnostics["profile_provenance"]["generated_with_actual_backend"])
        self.assertTrue(all(len(value) == 64 for value in diagnostics["source_files_sha256"].values()))

    def test_cached_reference_cannot_be_modified_through_returned_diagnostics(self):
        first = reference_o2_screen([150, 550])
        original = first([100000], 0).copy()
        with self.assertRaises(ValueError):
            first.absorption_m_inv[0, 0] = 100
        changed = first.diagnostics
        changed["profile_model_inputs"]["f107_previous_day_sfu"] = -1
        changed["represented_absorbers"].append("invented")
        second = reference_o2_screen([150, 550])
        np.testing.assert_array_equal(second([100000], 0), original)
        self.assertEqual(second.diagnostics["profile_model_inputs"]["f107_previous_day_sfu"], 80)
        self.assertEqual(first.diagnostics["represented_absorbers"], ["O2"])

    def test_single_wavelength_callback_matches_full_matrix(self):
        screen = reference_o2_screen([121.6, 145, 180, 550])
        for angle in (30, 94):
            all_values = screen([0, 50000, 100000], angle)
            for wave in range(4):
                np.testing.assert_allclose(screen.transmittance([0, 50000, 100000], angle,
                                                                wavelength_index=wave), all_values[:, wave], rtol=1e-12)


class EUVBoundaryTests(unittest.TestCase):
    def test_vertical_boundary_matches_existing_independent_finite_volume_budget(self):
        profile = reference_thermosphere()
        expected = euv_photoionization(profile["z_edges_m"], profile["concentrations_m3"], 0)["vertical_photon_budget"]
        result = euv_boundary_spectrum(0)
        json.dumps(result, allow_nan=False)
        for field in ("transmitted_photons_m2_s_per_bin", "absorbed_photons_m2_s_per_bin"):
            np.testing.assert_allclose(result[field], expected[field], rtol=3e-12, atol=1e-100)
        self.assertLess(result["maximum_relative_photon_residual"], 2e-15)
        budget = result["energy_budget_W_m2"]
        self.assertAlmostEqual(budget["incident"], budget["absorbed"]+budget["transmitted"], places=15)
        self.assertEqual(sum(result["spectrum"]["line_bin"]), 17)
        self.assertTrue(result["provenance"]["solar_background_indices_match"])

    def test_caller_supplied_integrated_line_flux_is_not_divided_by_zero_width(self):
        incident = np.zeros(37)
        incident[8] = 2e13  # A zero-width line bin in the original EUVAC table.
        profile = {"z_edges_m": [100000, 110000], "temperature_K": [300],
                   "concentrations_m3": {"O": [0], "O2": [0], "N2": [0], "NO": [0]}}
        result = euv_boundary_spectrum(0, profile=profile, incident_photons_m2_s_per_bin=incident)
        self.assertTrue(result["spectrum"]["line_bin"][8])
        np.testing.assert_array_equal(result["spectrum"]["photons_m2_s_per_bin"], incident)
        np.testing.assert_array_equal(result["transmitted_photons_m2_s_per_bin"], incident)
        self.assertFalse(np.any(result["absorbed_photons_m2_s_per_bin"]))
        self.assertEqual(result["energy_budget_W_m2"]["incident"], result["energy_budget_W_m2"]["transmitted"])
        self.assertEqual(result["provenance"]["profile_source"], "caller supplied")

    def test_occultation_is_not_falsely_counted_as_gas_absorption(self):
        result = euv_boundary_spectrum(180)
        self.assertTrue(result["shadowed"])
        self.assertFalse(np.any(result["transmitted_photons_m2_s_per_bin"]))
        self.assertFalse(np.any(result["absorbed_photons_m2_s_per_bin"]))
        np.testing.assert_array_equal(result["occulted_photons_m2_s_per_bin"], result["incident_photons_m2_s_per_bin"])
        self.assertEqual(result["maximum_relative_photon_residual"], 0)

    def test_solar_proxy_scaling_leaves_density_screen_fixed_and_reports_mismatch(self):
        low = euv_boundary_spectrum(0)
        high = euv_boundary_spectrum(0, f107_sfu=100, f107a_sfu=100)
        np.testing.assert_array_equal(low["transmittance"], high["transmittance"])
        self.assertFalse(high["provenance"]["solar_background_indices_match"])
        self.assertGreater(high["energy_budget_W_m2"]["incident"], low["energy_budget_W_m2"]["incident"])
        with self.assertRaises(ValueError):
            euv_boundary_spectrum(0, incident_photons_m2_s_per_bin=[1])


if __name__ == "__main__":
    unittest.main()
