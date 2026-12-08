"""Analytic eikonal, Snell and refractive-invariant tests."""
import unittest

import numpy as np

from .refraction import (
    trace_ray, refract_direction, standard_dry_air_refractivity,
    spherical_exponential_index, column_index,
)


class RefractionTests(unittest.TestCase):
    def test_vacuum_and_uniform_index_are_straight_with_exact_optical_path(self):
        origin = np.array([2.0, -3.0, 4.0])
        direction = np.array([2.0, 1.0, 2.0]) / 3
        for index in (1.0, 1.25):
            medium = lambda point, wavelength: (index, np.zeros(3))
            result = trace_ray(origin, direction, 10000, medium, sample_step_m=1000)
            np.testing.assert_allclose(result["positions_m"][-1], origin + 10000 * direction, rtol=1e-12)
            self.assertAlmostEqual(result["optical_path_m"], 10000 * index, places=8)
            self.assertLess(result["momentum_constraint_max_error"], 1e-12)

    def test_linear_index_gradient_matches_exact_ray_and_path_integral(self):
        slope, distance, px, pz = 1e-5, 10000, 0.8, 0.6
        medium = lambda point, wavelength: (1 + slope * point[2], np.array([0, 0, slope]))
        result = trace_ray([0, 0, 0], [px, 0, pz], distance, medium, max_step_m=500)
        final_pz = pz + slope * distance
        expected_x = px / slope * (np.arcsinh(final_pz / px) - np.arcsinh(pz / px))
        expected_z = (np.hypot(px, final_pz) - 1) / slope
        primitive = lambda value: 0.5 * (value * np.hypot(px, value) + px ** 2 * np.arcsinh(value / px))
        optical = (primitive(final_pz) - primitive(pz)) / slope
        np.testing.assert_allclose(result["positions_m"][-1], [expected_x, 0, expected_z], atol=2e-6)
        self.assertAlmostEqual(result["optical_path_m"], optical, delta=2e-6)
        np.testing.assert_allclose(result["momenta"][:, 0], px, atol=1e-13)

    def test_plane_event_terminates_at_actual_intersection(self):
        medium = lambda point, wavelength: (1.1, np.zeros(3))
        result = trace_ray([0, 0, 0], [np.sqrt(0.75), 0, 0.5], 100, medium,
                           events={"top": lambda point: point[2] - 20}, sample_step_m=7)
        self.assertEqual(result["termination"], "top")
        self.assertAlmostEqual(result["geometric_length_m"], 40, places=10)
        self.assertAlmostEqual(result["optical_path_m"], 44, places=10)
        self.assertAlmostEqual(result["positions_m"][-1, 2], 20, places=10)

    def test_snell_transmission_fresnel_and_total_internal_reflection(self):
        angle = np.deg2rad(30)
        result = refract_direction([np.sin(angle), 0, np.cos(angle)], [0, 0, 1], 1.0, 1.5)
        self.assertTrue(result["transmitted"])
        self.assertAlmostEqual(result["direction"][0], 1 / 3, places=13)
        self.assertAlmostEqual(np.linalg.norm(result["direction"]), 1, places=13)
        normal = refract_direction([0, 0, 1], [0, 0, 1], 1, 1.5)
        self.assertAlmostEqual(normal["reflectance_s"], 0.04)
        self.assertAlmostEqual(normal["reflectance_p"], 0.04)
        tir = refract_direction([np.sqrt(0.75), 0, 0.5], [0, 0, 1], 1.5, 1)
        self.assertTrue(tir["total_internal_reflection"])
        self.assertAlmostEqual(tir["direction"][2], -0.5)
        self.assertEqual(tir["power_transmission_unpolarized"], 0)

    def test_spherical_radial_optical_path_and_angular_momentum(self):
        radius, scale, length = 6371000.0, 8000.0, 50000.0
        medium = spherical_exponential_index(radius_m=radius, scale_height_m=scale)
        refractivity = float(standard_dry_air_refractivity(550))
        radial = trace_ray([radius, 0, 0], [1, 0, 0], length, medium)
        expected = length + refractivity * scale * (1 - np.exp(-length / scale))
        self.assertAlmostEqual(radial["optical_path_m"], expected, delta=3e-6)
        oblique = trace_ray([radius + 100, 0, 0], [0.01, 1, 0], 100000, medium)
        angular = np.cross(oblique["positions_m"], oblique["momenta"])
        np.testing.assert_allclose(angular, np.broadcast_to(angular[0], angular.shape), rtol=5e-10, atol=1e-7)

    def test_density_dispersion_and_domain_are_explicit(self):
        self.assertGreater(float(standard_dry_air_refractivity(400)), float(standard_dry_air_refractivity(700)))
        with self.assertRaisesRegex(ValueError, "300--1690"):
            standard_dry_air_refractivity(200)
        profile = column_index([0, 1000, 10000], [2e25, 1.5e25, 0])
        n, gradient = profile([0, 0, 500], 550)
        self.assertGreater(n, 1)
        self.assertLess(gradient[2], 0)
        top, top_gradient = profile([0, 0, 20000], 550)
        self.assertEqual(top, 1)
        np.testing.assert_array_equal(top_gradient, [0, 0, 0])
        with self.assertRaises(ValueError):
            trace_ray([0, 0, 0], [0, 0, 0], 100, profile)


if __name__ == "__main__":
    unittest.main()
