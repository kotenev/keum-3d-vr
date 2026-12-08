"""Analytic limits, budgets and convergence of the scalar transfer solver."""
import unittest

import numpy as np
from numpy.testing import assert_allclose

from .radiation import (LIGHT_SPEED, PLANCK, angular_quadrature,
                        mixture_phase_moments, rayleigh_cross_section,
                        solve_column, spherical_direct_transmittance)


class RadiationTests(unittest.TestCase):
    def run_column(self, **kw):
        data = dict(z_edges_m=[0, 1000], wavelengths_nm=[500, 700],
                    solar_irradiance_W_m2_nm=[1, 2], absorption_m_inv=0,
                    scattering_m_inv=0, solar_zenith_deg=60, phase="isotropic")
        data.update(kw)
        return solve_column(**data)

    def test_vacuum_actinic_has_no_cosine_factor(self):
        r = self.run_column()
        photon_energy = PLANCK*LIGHT_SPEED/(np.array([500, 700])*1e-9)
        assert_allclose(r["down_flux_W_m2_nm"], [[.5, 1], [.5, 1]])
        assert_allclose(r["actinic_photon_flux_m2_s_nm"], [[1, 2]]/photon_energy)
        assert_allclose(r["up_flux_W_m2_nm"], 0)
        assert_allclose(r["budget"]["plane_parallel_closure_error"], 0, atol=1e-14)

    def test_beer_lambert_and_exact_layer_mean(self):
        r = self.run_column(absorption_m_inv=.001)
        beam = np.array([1., 2.])
        assert_allclose(r["down_flux_W_m2_nm"][0], .5*beam*np.exp(-2))
        assert_allclose(r["absorbed_W_m2_nm"][0], .5*beam*(1-np.exp(-2)))
        assert_allclose(r["actinic_photon_flux_m2_s_nm"][0]*PLANCK*LIGHT_SPEED/(np.array([500, 700])*1e-9), beam*(1-np.exp(-2))/2)

    def test_conservative_scattering_and_reflective_ground(self):
        for streams in (4, 8, 16):
            for albedo in (0, .6, 1):
                r = self.run_column(scattering_m_inv=.003, surface_albedo=albedo,
                                    phase="rayleigh", n_streams=streams)
                assert_allclose(r["budget"]["plane_parallel_closure_error"], 0, atol=2e-12)
                assert_allclose(r["absorbed_W_m2_nm"], 0)
                self.assertTrue(np.all(r["actinic_photon_flux_m2_s_nm"] > 0))

    def test_absorption_scattering_emission_budget(self):
        r = self.run_column(scattering_m_inv=.001, absorption_m_inv=.0003,
                            emission_photons_m3_s_nm=1e15, surface_albedo=.4)
        assert_allclose(r["budget"]["plane_parallel_closure_error"], 0, atol=2e-12)
        self.assertTrue(np.all(r["absorbed_W_m2_nm"] > 0))

    def test_symmetric_isotropic_internal_source_in_vacuum(self):
        r = self.run_column(solar_irradiance_W_m2_nm=0,
                            emission_photons_m3_s_nm=1e15)
        emission = 1e18*PLANCK*LIGHT_SPEED/(np.array([500, 700])*1e-9)
        assert_allclose(r["down_flux_W_m2_nm"][0], emission/2)
        assert_allclose(r["up_flux_W_m2_nm"][-1], emission/2)

    def test_vertical_refinement_changes_distribution_not_energy(self):
        values = []
        for tau_limit in (.5, .1, .02):
            r = self.run_column(scattering_m_inv=.0009, absorption_m_inv=.0001,
                                max_layer_optical_depth=tau_limit, max_subdivisions=512)
            values.append(r["up_flux_W_m2_nm"][-1, 0])
            assert_allclose(r["budget"]["plane_parallel_closure_error"], 0, atol=1e-12)
        self.assertLess(abs(values[2]-values[1]), abs(values[1]-values[0])/10)

    def test_spherical_vertical_path_matches_plane(self):
        tr = spherical_direct_transmittance([0, 500, 1000], [0, 1000], [.001], 0)
        assert_allclose(tr, np.exp(-np.array([1, .5, 0])))

    def test_spherical_invalid_coordinates_cannot_appear_transparent(self):
        inputs = dict(z_m=[500], z_edges_m=[0, 1000],
                      extinction_m_inv=[.001], solar_zenith_deg=30)
        invalid = (
            dict(z_m=[np.nan]), dict(z_m=[np.inf]), dict(z_m=[[500]]),
            dict(z_edges_m=[0, np.nan]), dict(z_edges_m=[0, np.inf]),
            dict(extinction_m_inv=.001), dict(extinction_m_inv=[np.nan]),
            dict(earth_radius_m=0), dict(earth_radius_m=np.nan),
            dict(earth_radius_m=1000, z_edges_m=[-1000, 1000]),
            dict(earth_radius_m=1000, z_edges_m=[-2000, 1000]),
            dict(solar_zenith_deg=np.nan),
        )
        for values in invalid:
            with self.subTest(values=values), self.assertRaises(ValueError):
                spherical_direct_transmittance(**(inputs | values))
        # A scalar finite coordinate still uses the analytic vertical result.
        assert_allclose(spherical_direct_transmittance(500, [0, 1000], [.001], 0),
                        [np.exp(-.5)])

    def test_twilight_occultation_and_volume_source_budget(self):
        r = self.run_column(z_edges_m=[0, 10000, 30000, 100000],
                            scattering_m_inv=1e-6, solar_zenith_deg=95,
                            direct_geometry="spherical")
        assert_allclose(r["direct_down_flux_W_m2_nm"][0], 0)
        assert_allclose(r["direct_actinic_photon_flux_m2_s_nm"][0], 0)
        self.assertGreater(np.max(r["direct_actinic_photon_flux_m2_s_nm"][-1]), 0)
        self.assertGreater(np.max(r["diffuse_down_flux_W_m2_nm"][0]), 0)
        self.assertIsNone(r["budget"]["plane_parallel_closure_error"])
        self.assertTrue(r["budget"]["spherical_side_illumination"])
        assert_allclose(r["budget"]["diffuse_closure_error"], 0, atol=1e-12)

    def test_coarse_twilight_cell_splits_the_exact_shadow_boundary(self):
        r = self.run_column(z_edges_m=[0, 100000], solar_zenith_deg=95,
                            direct_geometry="spherical")
        shadow = 6371000*(1/np.cos(np.deg2rad(5))-1)
        photon_energy = PLANCK*LIGHT_SPEED/(np.array([500, 700])*1e-9)
        assert_allclose(r["direct_actinic_photon_flux_m2_s_nm"][0]*photon_energy,
                        np.array([1., 2.])*(1-shadow/100000), rtol=2e-13)

    def test_phase_moments_and_hemispheric_quadrature(self):
        mu, w = angular_quadrature(8)
        assert_allclose(np.sum(w), 2)
        assert_allclose(np.sum(w[mu > 0]*mu[mu > 0]), .5)
        assert_allclose(mixture_phase_moments(1, 0, .8, 4), [1, 0, .1, 0])
        assert_allclose(mixture_phase_moments(0, 1, .8, 4), .8**np.arange(4))

    def test_rayleigh_source_units_and_explicit_uv_policy(self):
        sigma = rayleigh_cross_section([550, 830])
        assert_allclose(sigma, 4.02e-32/np.array([.55**(3.6772+.389*.55+.09426/.55), .83**4.04]))
        with self.assertRaises(ValueError):
            rayleigh_cross_section([150])
        assert_allclose(rayleigh_cross_section([100], uv_policy="lambda4"), 16*rayleigh_cross_section([200]))

    def test_input_rejection_and_subdivision_limit_disclosed(self):
        for values in (dict(scattering_m_inv=-1), dict(solar_zenith_deg=181),
                       dict(n_streams=3), dict(surface_albedo=1.1)):
            with self.assertRaises(ValueError):
                self.run_column(**values)
        r = self.run_column(scattering_m_inv=.1, max_subdivisions=2)
        self.assertGreater(r["convergence"]["maximum_sub_layer_optical_depth"][0], 1)
        self.assertFalse(r["convergence"]["resolution_convergence_tested"])


if __name__ == "__main__":
    unittest.main()
