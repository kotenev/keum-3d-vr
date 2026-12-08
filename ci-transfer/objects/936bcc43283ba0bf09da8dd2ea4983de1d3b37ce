"""Independent transfer checks for the external direct-beam boundary contract."""
import unittest

import numpy as np
from numpy.testing import assert_allclose

from .radiation import solve_column, spherical_direct_transmittance, _shell_length
from .settings import Experiment


class ExternalScreenTransferTests(unittest.TestCase):
    def base(self, **changes):
        value = dict(z_edges_m=[0., 1000., 3000.], wavelengths_nm=[150., 550.],
                     solar_irradiance_W_m2_nm=[2., 4.],
                     absorption_m_inv=[[1e-4, 2e-4], [3e-4, 1e-4]],
                     scattering_m_inv=0, solar_zenith_deg=60, n_streams=4,
                     direct_geometry="plane_parallel", max_layer_optical_depth=.2)
        return {**value, **changes}

    def test_plane_screen_attenuates_boundary_input_and_closes_local_energy(self):
        screen = np.array([.25, .6])
        result = solve_column(**self.base(direct_external_transmittance=
            lambda heights, angle, wave: np.full(len(heights), screen[wave])))
        tau = np.array([.7, .4])
        expected = .5*np.array([2., 4.])*screen*np.exp(-tau/.5)
        assert_allclose(result["direct_down_flux_W_m2_nm"][0], expected, rtol=2e-14)
        assert_allclose(result["budget"]["plane_parallel_input"], .5*np.array([2., 4.])*screen, rtol=1e-14)
        assert_allclose(result["budget"]["plane_parallel_closure_error"], 0, atol=3e-14)

    def test_spherical_product_matches_combined_shells_in_day_and_twilight(self):
        radius = 6371000.
        edges = np.array([0., 40000., 100000.])
        upper = np.array([100000., 150000., 250000.])
        lower_beta = np.array([[1e-7, 2e-8], [2e-7, 3e-8]])
        upper_beta = np.array([[2e-6, 8e-7], [4e-7, 2e-7]])
        solar = np.array([2., 4.])
        def screen(points, angle, wave):
            mu = np.cos(np.deg2rad(angle))
            lengths = np.array([[_shell_length(radius+z, mu, radius+a, radius+b, radius+upper[-1])
                                 for a, b in zip(upper[:-1], upper[1:])] for z in points])
            return np.exp(-lengths @ upper_beta[:, wave])
        for angle in (30., 96.):
            with self.subTest(angle=angle):
                result = solve_column(**self.base(z_edges_m=edges, absorption_m_inv=lower_beta,
                    direct_geometry="spherical", solar_zenith_deg=angle,
                    direct_external_transmittance=screen))
                combined = spherical_direct_transmittance(edges, np.r_[edges, upper[1:]],
                    np.vstack((lower_beta, upper_beta)), angle)
                mu = np.cos(np.deg2rad(angle))
                assert_allclose(result["direct_down_flux_W_m2_nm"], max(mu, 0)*solar*combined, atol=1e-14)
                assert_allclose(result["direct_up_flux_W_m2_nm"], max(-mu, 0)*solar*combined, atol=1e-14)

    def test_external_screen_does_not_attenuate_local_emission(self):
        emissive = self.base(emission_photons_m3_s_nm=1e8, scattering_m_inv=2e-5)
        screened = solve_column(**{**emissive, "direct_external_transmittance":
            lambda heights, angle, wave: np.zeros(len(heights))})
        dark_source = solve_column(**{**emissive, "solar_irradiance_W_m2_nm": [0., 0.]})
        for field in ("down_flux_W_m2_nm", "up_flux_W_m2_nm", "actinic_photon_flux_m2_s_nm"):
            assert_allclose(screened[field], dark_source[field], rtol=1e-13)
        self.assertGreater(float(screened["up_flux_W_m2_nm"].sum()), 0)

    def test_invalid_or_incompatible_screen_is_rejected(self):
        for value in (float("nan"), -.1, 1.01):
            with self.subTest(value=value), self.assertRaises(ValueError):
                solve_column(**self.base(direct_external_transmittance=
                    lambda points, angle, wave: np.full(len(points), value)))
        with self.assertRaises(ValueError):
            solve_column(**self.base(direct_external_transmittance=lambda points, angle, wave: .5))
        with self.assertRaisesRegex(ValueError, "independent of height"):
            solve_column(**self.base(direct_external_transmittance=lambda points, angle, wave: .5+points/100000))

    def test_night_screen_diagnostics_record_actual_boundary_transmission(self):
        result = solve_column(**self.base(solar_zenith_deg=110,
            direct_external_transmittance=lambda points, angle, wave: np.zeros(len(points))))
        assert_allclose(result["external_direct_screen"]["top_boundary_transmittance"], 0)
        assert_allclose(result["direct_down_flux_W_m2_nm"], 0)


class SurfaceAndRefinementTests(unittest.TestCase):
    def test_station_altitude_is_a_physical_grid_boundary(self):
        config = Experiment.from_dict({"surface_altitude_m": 213., "vertical_refinement": 4})
        edges, _ = config.grids()
        self.assertEqual(edges[0], 213.)
        self.assertEqual(edges[-1], 100000.)
        self.assertEqual(len(edges)-1, 19*4)
        self.assertTrue(np.all(np.diff(edges) > 0))

    def test_higher_refinements_preserve_cloud_interfaces_and_bounds(self):
        for refinement in (1, 2, 3, 4, 8):
            config = Experiment.from_dict({"case": "overcast", "vertical_refinement": refinement})
            edges, _ = config.grids()
            self.assertIn(config.cloud_base_m, edges)
            self.assertIn(config.cloud_base_m+config.cloud_thickness_m, edges)
        for value in ({"vertical_refinement": 9}, {"vertical_refinement": True},
                      {"upper_boundary_screen": "invented"}, {"surface_altitude_m": -1},
                      {"surface_altitude_m": 5001}, {"case": "overcast", "surface_altitude_m": 3000}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                Experiment.from_dict(value)


if __name__ == "__main__":
    unittest.main()
