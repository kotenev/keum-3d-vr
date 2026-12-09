"""Independent scalar-shell oracle for vectorized radiative geometry."""
import math
import unittest
import numpy as np

from .radiation import _shell_length, spherical_direct_transmittance


class VectorizedShellTests(unittest.TestCase):
    def test_many_heights_angles_and_spectral_extinctions_match_scalar_intersections(self):
        edges = np.array([213., 1000., 7000., 20000., 50000., 100000.])
        heights = np.unique(np.r_[edges, np.linspace(213., 100000., 29)])
        beta = np.array([[1e-5, 2e-6], [4e-6, 8e-7], [5e-7, 1e-7],
                         [2e-8, 3e-8], [1e-9, 6e-10]])
        earth = 6371000.
        for angle in (0., 35., 89.9, 90., 93., 95., 100., 179.99):
            mu = math.cos(math.radians(angle))
            expected = []
            for z in heights:
                radius = earth+z
                if mu < 0 and radius**2*(1-mu**2) < (earth+edges[0])**2:
                    expected.append([0., 0.])
                    continue
                lengths = [_shell_length(radius, mu, earth+a, earth+b, earth+edges[-1])
                           for a, b in zip(edges[:-1], edges[1:])]
                expected.append(np.exp(-np.asarray(lengths) @ beta))
            actual = spherical_direct_transmittance(heights, edges, beta, angle)
            with self.subTest(angle=angle):
                np.testing.assert_allclose(actual, expected, rtol=2e-13, atol=1e-15)

    def test_no_extinction_preserves_illuminated_rays_and_zeroes_occulted_rays(self):
        tr = spherical_direct_transmittance([0, 100000], [0, 100000], [0], 95)
        np.testing.assert_array_equal(tr, [0., 1.])

    def test_empty_height_array_remains_supported(self):
        self.assertEqual(spherical_direct_transmittance([], [0, 1000], [1e-5], 0).shape, (0,))


if __name__ == '__main__':
    unittest.main()
