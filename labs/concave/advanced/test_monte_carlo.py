"""Independent geometric, statistical and vector limits of 3-D transport."""
import unittest

import numpy as np
from numpy.polynomial.legendre import leggauss
from numpy.testing import assert_allclose

from .mie import mie_phase_grid
from .monte_carlo import (MiePhaseSampler, _sphere_distance, _voxel_segment, rayleigh_mueller,
                         rotate_stokes, scatter_packet, simulate_spherical)
from .radiation import LIGHT_SPEED, PLANCK


class MonteCarloTests(unittest.TestCase):
    def run_model(self, **kw):
        data = dict(z_edges_m=[0, 100, 200], earth_radius_m=1000,
                    wavelength_nm=550, solar_irradiance_W_m2_nm=1,
                    absorption_m_inv=0, rayleigh_m_inv=0,
                    n_packets=2000, seed=91)
        data.update(kw)
        return simulate_spherical(**data)

    def test_vacuum_earth_projected_area_and_shell_illumination(self):
        r = self.run_model(n_packets=6000)
        expected = (1000/1200)**2
        estimate = r["budget"]["fractions"]["ground_absorbed"]
        error = r["budget"]["fraction_standard_errors"]["ground_absorbed"]
        self.assertLess(abs(estimate-expected), 5*error)
        edges = np.array([1000., 1100, 1200])
        illuminated = .5+np.diff((edges**2-1000**2)**1.5)/(2*np.diff(edges**3))
        actinic = r["actinic_photon_flux_m2_s_nm"]*PLANCK*LIGHT_SPEED/(550e-9)
        actinic_error = r["actinic_standard_error_m2_s_nm"]*PLANCK*LIGHT_SPEED/(550e-9)
        self.assertTrue(np.all(np.abs(actinic-illuminated) < 5*actinic_error))
        self.assertEqual(r["budget"]["fractions"]["atmosphere_absorbed"], 0)

    def test_absorption_matches_independent_disk_integral(self):
        aperture, coefficient = 600., .01
        mu, weights = leggauss(128)
        radial = aperture*(mu+1)/2
        length = np.sqrt(1200**2-radial**2)-np.sqrt(1000**2-radial**2)
        transmission = np.dot(weights, radial/aperture*np.exp(-coefficient*length))
        r = self.run_model(absorption_m_inv=coefficient, n_packets=4000,
                           launch_disk_radius_m=aperture)
        actual = r["budget"]["fractions"]["ground_absorbed"]
        error = r["budget"]["fraction_standard_errors"]["ground_absorbed"]
        self.assertLess(abs(actual-transmission), 5*error)

    def test_heterogeneous_half_cloud_has_analytic_half_absorption(self):
        aperture, coefficient = 600., .01
        mu, weights = leggauss(128)
        radial = aperture*(mu+1)/2
        path = np.sqrt(1200**2-radial**2)-np.sqrt(1000**2-radial**2)
        expected = .5*(1-np.dot(weights, radial/aperture*np.exp(-coefficient*path)))
        def cloud(position, wave):
            return {"absorption_m_inv": coefficient if position[0] > 0 else 0}
        r = self.run_model(optical_properties=cloud, majorant_m_inv=coefficient,
                           launch_disk_radius_m=aperture, n_packets=4000)
        actual = r["budget"]["fractions"]["atmosphere_absorbed"]
        error = r["budget"]["fraction_standard_errors"]["atmosphere_absorbed"]
        self.assertLess(abs(actual-expected), 5*error)
        self.assertGreater(r["diagnostics"]["null_collisions"], 0)

    def test_majorant_violation_is_error(self):
        def invalid_cloud(position, wave):
            return {"absorption_m_inv": .1}
        with self.assertRaises(ValueError):
            self.run_model(optical_properties=invalid_cloud, majorant_m_inv=.01,
                           launch_disk_radius_m=100, n_packets=100)
        with self.assertRaises(ValueError):
            self.run_model(optical_properties=invalid_cloud)

    def test_multiple_scattering_energy_and_stokes_physicality(self):
        r = self.run_model(absorption_m_inv=.001, rayleigh_m_inv=.004,
                           surface_albedo=.6, n_packets=300)
        self.assertLess(r["budget"]["maximum_packet_closure_error"], 1e-12)
        self.assertGreater(r["diagnostics"]["maximum_scattering_order"], 1)
        self.assertLessEqual(r["diagnostics"]["maximum_degree_of_polarisation"], 1+1e-10)
        for record in r["escape_records"]:
            assert_allclose(np.dot(record["direction"], record["reference_axis"]), 0, atol=1e-10)
            self.assertLessEqual(np.linalg.norm(record["stokes_times_weight"][1:]), record["stokes_times_weight"][0]+1e-12)

    def test_unfinished_weight_is_reported_not_absorbed(self):
        r = self.run_model(rayleigh_m_inv=.1, max_events=1, n_packets=100)
        self.assertGreater(r["budget"]["fractions"]["unresolved"], .5)
        self.assertEqual(r["budget"]["fractions"]["atmosphere_absorbed"], 0)
        assert_allclose(sum(r["budget"]["fractions"].values()), 1, atol=1e-12)

    def test_rayleigh_matrix_and_sampled_angle_moments(self):
        out = rayleigh_mueller(0) @ np.array([1., 0, 0, 0])
        assert_allclose(out/out[0], [1, -1, 0, 0])
        assert_allclose(rotate_stokes([1, 1, 0, 0], np.pi/4), [1, 0, -1, 0], atol=1e-15)
        rng = np.random.default_rng(42)
        cosines = []
        for _ in range(4000):
            direction, first, state = scatter_packet(np.array([0., 0, 1]), np.array([1., 0, 0]),
                                                     np.array([1., 0, 0, 0]), rng)
            mu = direction[2]
            cosines.append(mu)
            self.assertAlmostEqual(state[1], -(1-mu*mu)/(1+mu*mu), places=11)
        self.assertLess(abs(np.mean(cosines)), .04)
        self.assertLess(abs(np.mean(np.square(cosines))-.4), .025)

    def test_mie_cdf_matches_coefficient_asymmetry(self):
        table = mie_phase_grid(2e-6, 550, 1.333)
        sampler, rng = MiePhaseSampler(table), np.random.default_rng(22)
        cosine = np.array([sampler.sample(rng)[0] for _ in range(4000)])
        self.assertLess(abs(np.mean(cosine)-table["g"]), 5*np.std(cosine)/np.sqrt(len(cosine))+table["tolerance"])

    def test_voxel_segment_lengths_and_actual_transport_tally(self):
        bounds = np.array([[0., 0, 0], [2, 2, 2]])
        score = np.zeros((2, 2, 2))
        _voxel_segment(score, np.array([-1., .5, .5]), np.array([1., 0, 0]), 5, .4, bounds, np.array([2, 2, 2]))
        assert_allclose(score[:, 0, 0], [.4, .4])
        self.assertAlmostEqual(score.sum(), .8)
        r = self.run_model(n_packets=600, launch_disk_radius_m=150,
                           voxel_detector={"bounds_xyz_m": [[-100, -100, 1010], [100, 100, 1190]], "shape": [2, 2, 3]})
        field = r["voxel_detector"]["actinic_photon_flux_m2_s_nm"]*PLANCK*LIGHT_SPEED/(550e-9)
        error = r["voxel_detector"]["actinic_standard_error_m2_s_nm"]*PLANCK*LIGHT_SPEED/(550e-9)
        self.assertTrue(np.all(np.abs(field-1) < 5*error+.01))
        assert_allclose(field[..., 0], field[..., -1], atol=1e-12)

    def test_roundoff_cannot_recross_the_departed_spherical_interface(self):
        # Regression for the default 2000-packet cloud run: packet1727 made a
        # false inner-interface crossing from a positive rounding-error root,
        # then stood on its enclosing outer boundary pointing outward. A fixed
        # 1e-7-m root cutoff could not exclude that root at grazing incidence.
        radius = 6373200.
        position = np.array([0., 0., radius-2e-9])
        direction = np.array([np.sqrt(1-.001**2), 0., .001])
        spurious = _sphere_distance(position, direction, radius)
        self.assertGreater(spurious, 1e-7)
        self.assertEqual(_sphere_distance(position, direction, radius, on_surface=True), np.inf)
        self.assertGreater(_sphere_distance(position, direction, radius+200), 0)
        # The far-side root of an inward ray remains a real future crossing.
        assert_allclose(_sphere_distance(position, -direction, radius, on_surface=True),
                        2*np.dot(position, direction), rtol=2e-15)


if __name__ == "__main__":
    unittest.main()
