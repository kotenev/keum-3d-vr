"""Numerical, physical-limit and conservation regressions for the extended experiments."""
import unittest
import numpy as np
from experiments.horizons import audit, bounds, climate, optics, quadrature, rings, seasons, sphere


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.grid = sphere.Shell(8)
        self.flows = sphere.fluxes(self.grid, 123., 100., 50.)

    def test_constant_and_poles(self):
        g = self.grid
        np.testing.assert_array_equal(self.flows[1][-1], 0.)
        np.testing.assert_allclose(g.divergence(*self.flows), 0., atol=1e-18)
        x = np.ones((3, 8, 16))
        y, _ = sphere.advance(g, x, self.flows, 60., 1.e4)
        np.testing.assert_allclose(x, y, atol=1.e-14)

    def test_impulse_wrap_and_budget(self):
        x = np.zeros((4, 3, 8, 16))
        x[:, 1, 4, -1] = np.arange(4)
        y, _ = sphere.advance(self.grid, x, self.flows, 100., 1.e4)
        self.assertTrue(y.min() >= 0 and y[1, 1, 4, 0] > 0)
        np.testing.assert_allclose(self.grid.mean(x), self.grid.mean(y), rtol=2.e-15)
        with self.assertRaises(ArithmeticError):
            sphere.advance(self.grid, x, self.flows, 1.e6, 0.)

    def test_rotation(self):
        self.assertLess(audit.circulation(16), audit.circulation(8)/2)

    def test_conservative_projection(self):
        field = np.random.default_rng(42).random((3, 10, 20))
        coarse = audit.restrict(field, 8)
        np.testing.assert_allclose(self.grid.mean(coarse), sphere.Shell(10).mean(field), rtol=2.e-15)

    def test_subtraction_preserves_constants(self):
        class Constant:
            x = [-1., .01]

            def __call__(self, x):
                return np.full((len(x), 4), 3.)

        np.testing.assert_allclose(quadrature.sampled([Constant(), Constant()], 8), 3.)

    def test_ring_integrals(self):
        for kind in sphere.KINDS:
            x = np.array(list(rings.tasks(kind, rings.LEVELS[-1])))
            fields = np.column_stack((x[:, 1]*x[:, 2], np.ones((len(x), 3))))
            result = rings.integrate(kind, fields)
            self.assertAlmostEqual(result["loss_m2"]["values"][-1], .25, places=8)
            self.assertAlmostEqual(result["olr"]["values"][-1], 1.)


class ClimateTests(unittest.TestCase):
    def test_equal_forcing(self):
        x = np.linspace(-.99, .99, 100)
        for kind in climate.KINDS:
            q = climate.insolation(x, 24, kind)
            np.testing.assert_allclose(q.mean(axis=1), 340.25, rtol=1.e-14)
            np.testing.assert_allclose(q[:12], q[12:, ::-1], atol=2.e-12)
            self.assertTrue(q.min() >= 0.)
        with self.assertRaises(ValueError):
            climate.insolation(x, 24, "other")

    def test_two_reservoir_balance(self):
        x, last, traj, worst = climate.simulate(18, 24, 5)
        self.assertLess(worst, 1.e-9)
        self.assertTrue(np.all((traj[:, 3] >= 0.) & (traj[:, 3] <= 1.)))
        out = climate.monthly(np.ones_like(last[:, :, 0]), x, [-90., 0., 90.])
        np.testing.assert_allclose(out, 1.)

    def test_planetary_diffusion(self):
        area, lap = seasons.operator(18)
        self.assertAlmostEqual(area.sum(), 4*np.pi)
        self.assertEqual((lap-lap.T).nnz, 0)
        np.testing.assert_allclose(lap @ np.ones_like(area), 0., atol=1.e-13)
        x = np.random.default_rng(42).normal(size=len(area))
        self.assertGreater(x @ (lap @ x), 0.)


class OpticalTests(unittest.TestCase):
    def test_cutoff_and_dispersion(self):
        x = np.linspace(optics.INNER, 1., 32)
        np.testing.assert_allclose(optics.phase(x), optics.WALL/x**2)
        with self.assertRaises(ValueError):
            optics.phase(1., .8*optics.F0)
        self.assertGreater(abs(optics.sweep(60, .99*optics.F0)[1]), .4)

    def test_conditional_radius(self):
        for h in (-.7, 0., 1.):
            for margin in (50, 75, 100):
                q = bounds.upper_q(h, margin)
                mu = optics.bent(np.sin(np.deg2rad(h)), 1., q)
                self.assertAlmostEqual(np.rad2deg(np.arcsin(mu)), -margin/60.)

    def test_rays_and_wave(self):
        for angle in (0., 30., 60.):
            self.assertLess(abs(optics.sweep(angle)[1]), 1.e-9)
        self.assertLess(optics.wave(100), 1.e-7)


if __name__ == "__main__":
    unittest.main()
