"""Conservation, restart, projection, and failure handling of the new experiments."""
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
import numpy as np
from experiments.continuum import infrared
from experiments.continuum.globe import Shell, DAY
from experiments.diurnal import ions
from experiments.diurnal.moist import LV, LF
from experiments.seasonal import cloud, direct, wind, geometry
from experiments.seasonal.model import CloudModel, Exchange

native = unittest.skipUnless(ions.LIB.exists(), "Build the diurnal kernel first")


class Seasonal(unittest.TestCase):
    def test_fraction_integral(self):
        for width in (0., .2, .4):
            q = np.array([0., .5, .99, 1., 1.2, 1.5])
            m, f = cloud.distribution(q, 1., width)
            samples = q[:, None]*(1+width*np.linspace(-.99999, .99999, 100000))
            np.testing.assert_allclose(m, np.maximum(samples-1., 0).mean(1), atol=1.e-10)
            np.testing.assert_allclose(f, (samples>1.).mean(1), atol=1.e-5)

    def test_enthalpy(self):
        temp = np.linspace(215., 295., 30)
        sat = cloud.capacity(temp, 1000.)[0]
        heat = 1.1e6
        t, vapor, liq, ice, f = cloud.equilibrium(temp, sat, 0., 0., 1000., heat, .2)
        np.testing.assert_allclose(vapor+liq+ice, sat, rtol=2.e-15)
        np.testing.assert_allclose(t*heat+vapor*LV-ice*LF, temp*heat+sat*LV, rtol=1.e-14)
        self.assertTrue(((f > 0) & (f < 1)).all())

    def test_collection(self):
        def rate(n, rain):
            return cloud.collide(np.array([1.]), rain, 1000., .5, n, 300.)[0]
        self.assertLess(rate(300., 0.), rate(50., 0.))
        self.assertLess(rate(50., 0.), rate(50., .03))
        self.assertLessEqual(rate(50., 10.), 1.)

    def test_absorption_tables(self):
        r = np.linspace(2.5, 21.5, 39)
        a = np.ones_like(r)*.025
        full = cloud.absorption(a, 2*a, r, np.ones_like(a))
        # This scheme interpolates absorption, not the product of interpolants.
        nodes = np.stack([infrared.particles(25., 50., radius=x)[0] for x in r[::2]])
        np.testing.assert_allclose(full[::2], nodes, rtol=2.e-14)
        np.testing.assert_allclose(full[1::2], .5*(nodes[1:]+nodes[:-1]), rtol=2.e-14)
        self.assertTrue((cloud.absorption(a, 2*a, r, a*10) <= full+1.e-13).all())

    def test_staggered_rotation(self):
        rng = np.random.default_rng(42)
        for n in (4, 8, 16, 20):
            g = Shell(n)
            u, v = rng.normal(size=(2, 5, n, 2*n))*15.
            v[:, -1] = 0.
            x, y = wind.rotate(g, u, v, 900.)
            np.testing.assert_allclose(g.mean(u*u+v*v), g.mean(x*x+y*y), rtol=2.e-14)
            np.testing.assert_array_equal(y[:, -1], 0.)

    def test_nesting(self):
        base = CloudModel("inverse", case="humid")
        for n in (8, 12, 16, 20):
            p = CloudModel("outside", case="humid", n=n)
            np.testing.assert_allclose(p.inventory(), base.inventory(), rtol=2.e-13)
            np.testing.assert_allclose(p.energy(), base.energy(), rtol=2.e-14)

    def test_face_energy(self):
        p = CloudModel("inverse", n=8, case="humid", face_height=True)
        p.v[:, :-1] = np.random.default_rng(2026).normal(size=p.v[:, :-1].shape)
        before = p.inventory(), p.energy(), p.total_water()
        for _ in range(12):
            wind.advance(p, 75.)
        for a, b in zip(before, (p.inventory(), p.energy(), p.total_water())):
            np.testing.assert_allclose(a, b, rtol=5.e-13)

    def test_exchange_conservation(self):
        p = Exchange("outside")
        matrix = np.linalg.inv(np.eye(len(p.weights))+900*p.rate)
        self.assertGreaterEqual(matrix.min(), 0.)
        np.testing.assert_allclose(p.weights @ matrix, p.weights, rtol=2.e-14)
        np.testing.assert_allclose(matrix.sum(1), 1., rtol=2.e-14)

    def test_wide_grids(self):
        from experiments.seasonal import column
        p = CloudModel("outside")
        totals = []
        for n in (4, 8, 16, 32):
            block, weights = column.initial(n, p)
            totals.append([weights @ x for x in column.budget(block)])
        np.testing.assert_allclose(totals, np.tile(totals[0], (len(totals), 1)), rtol=5.e-14)

    def test_ion_retry_restores_both_sides(self):
        p = CloudModel("outside")
        calls = []
        def solve(gas, dz, mu, scale, velocity, dt, substeps):
            calls.append(dt)
            gas[:, -1, 0] += 1.e13
            p.plasma.y[..., 7] += 1.
            if dt > 450:
                raise ArithmeticError(("plasma CFL", 1.))
            return (0., 0., 2.)
        top = p.gas[:, -1, 0].copy()
        p.splits = 0
        with patch.object(p.plasma, "step", solve):
            self.assertEqual(p.ion_update(None, None, None, 900), (0., 0., 2.))
        self.assertEqual(calls, [900, 450, 450])
        np.testing.assert_allclose(p.gas[:, -1, 0], top+2.e13)
        np.testing.assert_allclose(p.plasma.y[..., 7], 2.)

    @native
    def test_replay(self):
        for variant in ("staggered", "cloud", "exchange"):
            with tempfile.TemporaryDirectory() as temp:
                folder = Path(temp)/"case"
                cfg = direct.configuration("inverse", 900, 2, variant)
                a, _, _ = direct.resume(folder, cfg)
                a.step(900)
                direct.commit(folder, a, 1, [], 0.)
                b, _, _ = direct.resume(folder, cfg)
                np.testing.assert_array_equal(a.step(900)[0], b.step(900)[0])
                for name, value in direct.pack(a).items():
                    np.testing.assert_array_equal(value, direct.pack(b)[name])

    def test_history_blocks(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)/"case"
            cfg = direct.configuration("outside", 900, 2)
            a, _, _ = direct.resume(folder, cfg)
            a.time = DAY*direct.BLOCK
            rows = np.zeros((direct.BLOCK, 4, len(direct.FIELDS)))
            direct.commit(folder, a, 96*direct.BLOCK, rows, 0.)
            np.testing.assert_array_equal(direct.resume(folder, cfg)[2], rows)
            rows[0] = 1.
            np.save(folder/"daily-0000.npy", rows)
            with self.assertRaisesRegex(ValueError, "Corrupt daily"):
                direct.resume(folder, cfg)

    def test_cross_site(self):
        tr, test = geometry.load(2024), geometry.load(2023)
        mask = test["site"] == "bon"
        first, _ = geometry.calibrated(tr, test, .02)
        tr["ghi"][tr["site"] == "bon"] += 500.
        second, _ = geometry.calibrated(tr, test, .02)
        np.testing.assert_array_equal(first[mask], second[mask])
        self.assertGreater(abs(first-second).max(), 1.)
