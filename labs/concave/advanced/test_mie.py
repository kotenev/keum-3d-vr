"""Independent published Mie values plus physical and quadrature limits."""
import unittest

import numpy as np
from numpy.testing import assert_allclose

from .mie import mie_phase_grid, mie_sphere, water_data_provenance, water_refractive_index


class MieTests(unittest.TestCase):
    def test_published_nonabsorbing_sphere_benchmark(self):
        # Scott Prahl's official miepython algorithm documentation, Example 1:
        # https://miepython.readthedocs.io/en/latest/07_algorithm.html
        r = mie_sphere(.525e-6, 632.8, 1.55)
        assert_allclose([r[k] for k in ("qext", "qsca", "qback", "g")],
                        [3.1054255, 3.1054255, 2.9253406, .6331368], atol=6e-8)

    def test_published_absorbing_small_sphere_benchmark(self):
        r = mie_sphere(.0665*500e-9/(2*np.pi), 500, 1.5+.1j)
        assert_allclose([r[k] for k in ("qext", "qsca", "qabs", "qback", "g")],
                        [.0132877, .0000047, .0132830, .0000070, .0008752], atol=5e-8)

    def test_large_absorbing_sphere_benchmark(self):
        r = mie_sphere(1000*500e-9/(2*np.pi), 500, 1.5+.1j)
        assert_allclose([r[k] for k in ("qext", "qsca", "qback", "g")],
                        [2.0197025, 1.1069324, .0415336, .9508799], atol=6e-8)

    def test_small_size_rayleigh_limit_and_polarisation(self):
        x = .0001
        r = mie_sphere(x*500e-9/(2*np.pi), 500, 1.33, cos_angles=[-1, 0, 1])
        contrast = (1.33**2-1)/(1.33**2+2)
        assert_allclose(r["qsca"], 8/3*x**4*contrast**2)
        assert_allclose(r["phase_4pi"], [1.5, .75, 1.5])
        assert_allclose(r["mueller_4pi"][1, 1, 0]/r["mueller_4pi"][1, 0, 0], -1)
        assert_allclose(r["qabs"], 0)

    def test_mie_phase_integral_and_mean_cosine(self):
        r = mie_phase_grid(10e-6, 550, 1.333+1e-8j)
        self.assertLess(r["quadrature_absolute_error"], 1e-3)
        self.assertLess(abs(r["quadrature_mean_cosine"]-r["g"]), 1e-3)
        self.assertTrue(np.all(r["phase_4pi"] >= 0))
        self.assertTrue(np.all(np.abs(r["mueller_4pi"][:, 0, 1]) <= r["phase_4pi"]+1e-12))

    def test_forward_peak_resolves_size_1000(self):
        r = mie_phase_grid(1000*500e-9/(2*np.pi), 500, 1.5+.1j)
        self.assertLess(abs(r["quadrature_integral_over_4pi"]-1), 1e-3)
        self.assertGreaterEqual(r["points"], 4001)

    def test_water_sourced_values_and_outside_policy(self):
        assert_allclose(water_refractive_index([200, 550]).real, [1.396, 1.333])
        assert_allclose(water_refractive_index([200, 550]).imag, [1.1e-7, 1.96e-9])
        self.assertEqual(len(water_data_provenance()["sha256"]), 64)
        with self.assertRaises(ValueError):
            water_refractive_index([150])
        assert_allclose(water_refractive_index([150], outside="nearest"), water_refractive_index([200]))

    def test_unphysical_or_unsupported_inputs_fail(self):
        for args in ((-1, 500, 1.33), (1e-5, 500, 1.33-.1j), (1, 500, 1.33)):
            with self.assertRaises(ValueError):
                mie_sphere(*args)


if __name__ == "__main__":
    unittest.main()
