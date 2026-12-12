"""Conservation, singular limits, periodic remapping and independent analytic solutions."""
import unittest
import numpy as np
from scipy.constants import c
from scipy.special import hankel1
from experiments.dynamo import atmosphere, convergence, electric, measure, multiscale, verification, wave
from experiments.horizons.sphere import Shell


class Potential(unittest.TestCase):
    def setUp(self):
        self.g = Shell(6)
        self.grad = electric.gradients(self.g)
        self.x = np.ones((6, 12))

    def test_vacuum(self):
        z = self.x*0.
        maps, err, power = electric.solve(self.g, self.grad, z, z, self.x, self.x)
        self.assertEqual(err+power, 0)
        np.testing.assert_array_equal(maps["potential"], z)
        np.testing.assert_array_equal(maps["joule"], z)

    def test_hall_current_does_no_work(self):
        p = self.x*(1+.3*np.sin(self.g.lat))
        h = self.x*np.sin(self.g.lon)
        maps, err, power = electric.solve(self.g, self.grad, p, h, self.x, h)
        self.assertLess(err, 1.e-10)
        self.assertLess(power, 1.e-10)
        self.assertGreater(self.g.mean(maps["joule"]), 0)
        self.assertAlmostEqual(self.g.mean(maps["joule"]), self.g.mean(maps["mechanical"]))

    def test_zero_field_and_collision_limit(self):
        mp, mh = electric.mobility(np.ones((40, 6, 12))*1.e17, 0.)
        np.testing.assert_array_equal(mh, 0.)
        self.assertTrue((mp[:-1] > 0).all() and (mp[-1] < 0).all())
        with self.assertRaises(ValueError):
            electric.mobility(self.x, 0., 0.)

    def test_conditioning(self):
        p = self.x.copy()
        p[:, :5] = 1.e-26
        maps, err, _ = electric.solve(self.g, self.grad, p, .5*p, self.x, self.x)
        self.assertLess(err, 1.e-10)
        self.assertLess(abs(maps["Ex"]).max(), 10)

    def test_manufactured(self):
        coarse, fine = [verification.manufactured(n) for n in (8, 16)]
        self.assertLess(fine["relative_L2"], coarse["relative_L2"]/3.5)


class Climate(unittest.TestCase):
    def test_daylight(self):
        for kind in atmosphere.KINDS:
            for month in multiscale.MONTHS:
                g = Shell(6)
                mu, scale = atmosphere.sunlight(g, 50., kind, month)
                self.assertAlmostEqual(g.mean(mu*scale), .25)
                self.assertTrue(np.all((mu >= 0) & (mu <= 1)))
                self.assertEqual(np.count_nonzero(scale[mu == 0]), 0)

    def test_area_transfer(self):
        data = np.ones((48, 12, 24, 2))
        np.testing.assert_allclose(multiscale.checkpoint(data, 12, "outside"), 1.)
        with np.load(atmosphere.SOURCE) as src:
            ref = src["monthly"][2, :, :, 1]+273.15
        self.assertAlmostEqual(Shell(4).mean(atmosphere.surface(4, "inverse", 3)), Shell(72).mean(ref))

    def test_limited_3d(self):
        for n in (8, 16):
            row = convergence.transport(n)
            self.assertLess(row["limited_mass"], 1.e-16)
            self.assertLess(row["limited_L2"], row["relative_L2"])
            self.assertLess(row["max_constant_tendency"], 1.e-16)

    def test_warm_bracket(self):
        t = np.array([308., 265.])
        q = np.array([.038, .001])
        z = t*0
        new, gas, liquid, ice = atmosphere.adjust(t, q, z, z, np.array([98000., 60000.]))
        np.testing.assert_allclose(q, gas+liquid+ice)
        cv = atmosphere.tiles.CV
        np.testing.assert_allclose(cv*t+2.5e6*q, cv*new+2.5e6*gas-3.34e5*ice, rtol=1.e-12)


class Bench(unittest.TestCase):
    def test_straight_annulus(self):
        beta = np.sqrt((2*np.pi*wave.F0/c)**2-(np.pi/.0032)**2)
        analytic = hankel1(1, beta*wave.B)/hankel1(1, beta*wave.A)
        s = wave.solve(elements=192, count=2, flat=True)
        self.assertLess(abs(s[0, 0]), 1.e-7)
        self.assertLess(abs(s[1, 0]-analytic/abs(analytic)), 1.e-5)

    def test_reciprocity_and_loss(self):
        s = wave.solve(elements=64)
        np.testing.assert_allclose(s.T, s, atol=1e-10)
        np.testing.assert_allclose(s.conj().T @ s, np.eye(2), atol=1.e-10)
        self.assertLess(np.linalg.norm(wave.solve(elements=64, conductivity=5.8e7), 2), 1.)
        with self.assertRaises(ValueError):
            wave.solve(elements=64, frequency=30.e9)

    def test_measurement_format(self):
        freqs = np.arange(60.e9, 60.5e9, 1.e8)
        x = np.zeros((len(freqs), 9))
        x[:, 0] = freqs
        x[:, [3, 7]] = 1.
        self.assertEqual(measure.compare(x, x)["differential_delay_rms_ps"], 0.)
        with self.assertRaises(ValueError):
            measure.compare(x, x[::-1])
        with self.assertRaises(ValueError):
            measure.compare(x, np.full_like(x, np.nan))


if __name__ == "__main__":
    unittest.main()
