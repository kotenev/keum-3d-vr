"""Regression tests for the neutral trajectory, including a real forcing switch."""
import unittest
import numpy as np
from experiments.horizons import seasons
from experiments.persistent import model, run, validation, ROOT


native = unittest.skipUnless(model.LIB.exists(), "Run sh experiments/persistent/build.sh")


class Continuous(unittest.TestCase):
    def test_sun_agrees_with_previous_climate(self):
        for n in (4, 9):
            area, _ = seasons.operator(n)
            weights = area/area.sum()
            mu, scale = run.sunlight(n, 24, weights)
            x = np.sin((np.arange(n)+.5)*np.pi/n-np.pi/2)
            for k, kind in enumerate(run.KINDS):
                expected = np.repeat(seasons.insolation(x, 24, kind), 2*n, axis=1)
                expected *= 340.25/(expected @ weights)[:, None]
                np.testing.assert_allclose(1361*(mu*scale)[:, 2*k], expected, atol=1.e-10)
            np.testing.assert_allclose((mu*scale) @ weights, .25, atol=1.e-14)

    @native
    def test_all_rates(self):
        _, t, _, state = model.atmosphere(20)
        j = np.geomspace(1.e-12, 1.e-3, 17)
        for temp, y in zip(t, state):
            ref = model.kinetics.Blocks(np.array([temp]), dict(zip(model.PHOTO, j[:, None])))
            start = y+np.linspace(1.e8, 1.e12, 22)
            expected = ref.rates(start[None])[0] @ model.MECH.stoichiometry.T
            np.testing.assert_allclose(model.box(temp, j, start), expected, rtol=2.e-12)

    @native
    def test_light_and_kinetics(self):
        p = model.Chemistry(4, 20, 12, 3600., 2)
        y = p.state[0, 0].copy()
        j = validation.column_rates(p.z, p.t, p.air, y)
        u = np.ones((4, 32))
        u[:, 1] = 0.
        v = np.ones_like(u)
        diag = p.update((p.t[0]+2)*v, .3*v, .5*v, .5*u)
        for col, source in enumerate((j, np.zeros_like(j))):
            oracle = np.stack([model.box(t, a, b, p.dt) for t, a, b in zip(p.t, source, y)])
            np.testing.assert_allclose(p.state[0, col], oracle, rtol=5.e-9, atol=1.e-5)
        np.testing.assert_array_equal(diag[..., :2], 0.)
        np.testing.assert_array_equal(p.state[::2], p.state[1::2])

    @native
    def test_ozone_flux(self):
        p = model.Chemistry(4, 20, 12, 60., 2)
        p.state[1, :, :, 5] *= 2.
        a = np.ones((4, 32))
        stats = p.update(a*290., .3*a, .5*a, .5*a)
        self.assertGreater(stats[1, :, 0].min(), 0.)
        self.assertGreater(stats[1, :, 1].min(), 0.)
        np.testing.assert_array_equal(stats[[0, 2, 3], :, :2], 0.)

    @native
    def test_invalid_input(self):
        c = model.Chemistry(4, 20, 12, 60., 1)
        a = np.ones((4, 32))
        for bad in (a[:, :-1], a*400., a*np.nan):
            with self.assertRaises(ValueError):
                c.update(bad, .3*a, .5*a, .5*a)
        with self.assertRaises(ValueError):
            model.box(200., np.zeros(17), -np.ones(22))

    def test_fallout_and_re_evaporation(self):
        vapor = np.full((2, 3), 1.e24)
        pool = np.zeros(2)
        dz = np.array([2000., 3000., 10000.])
        initial = vapor @ dz
        run.precipitate(vapor, pool, np.full_like(vapor, 210.), dz)
        previous = pool.copy()
        self.assertTrue((previous > 0).all())
        run.precipitate(vapor, pool, np.full_like(vapor, 300.), dz)
        self.assertTrue((pool < previous).all())
        np.testing.assert_allclose(vapor @ dz+pool, initial, rtol=1.e-14)

    @native
    def test_transport(self):
        p = run.Planet(4, 12, 20, 12, 2)
        data = np.random.default_rng(42).random(p.chem.state.shape)
        start = np.einsum("i,z,cizs->cs", p.weights, p.chem.dz, data)
        moved = p.horiz @ (p.vert @ data).reshape(4, 32, -1)
        p.chem.state[:] = moved.reshape(data.shape)
        np.testing.assert_allclose(p.inventory(), start, rtol=1.e-13)

    @native
    def test_checkpoint_boundary(self):
        for name in ("t24", "wet24", "ir48"):
            steps = 48 if name == "ir48" else 24
            p = run.Planet(4, steps, 20, 12, 2, rain=name != "t24", detailed=name == "ir48")
            with np.load(ROOT/name/"100.npz") as snapshot:
                p.restore(snapshot)
                self.assertEqual(p.step, 100*steps)
                bad = dict(snapshot, step=2399)
                with self.assertRaises(ValueError):
                    p.restore(bad)
            row, profile, inventory, *_ = p.year()
            with np.load(ROOT/name/"annual.npz") as annual:
                for k, v in zip(("history", "profile", "inventory"), (row, profile, inventory)):
                    np.testing.assert_allclose(v, annual[k][100], atol=1.e-11, rtol=1.e-11)
            self.assertLess(p.drift, 1.e-9)

    @native
    def test_bdf_convergence(self):
        result = validation.bdf()
        error = np.max(abs(np.array([e["ozone_relative"] for e in result["errors"]])), axis=1)
        self.assertTrue((np.diff(error) < 0).all())
        self.assertLess(error[-1], 4.e-4)

    @native
    def test_dynamic_thermal_bands(self):
        from experiments.persistent.benchmark import outgoing
        from experiments.persistent.thermal import feedback
        p = run.Planet(4, 24, 20, 12, 2, rain=True)
        for year in (100, 300):
            with np.load(ROOT/f"wet24/{year}.npz") as snapshot:
                p.restore(snapshot)
            ground = (p.t+run.THETA*(p.t-p.prev))[[0, 1, 3, 4]]+273.15
            c = p.chem
            t = c.t+np.exp(-c.z[:-1]/6500.)*(ground[:, :, None]-2.-c.t[0])
            signal = feedback(c, ground, t)
            for i in (0, 2):
                for j in (0, 12, 18, 30):
                    args = c, t[i+1, j], ground[i+1, j], c.state[i+1, j]
                    full = outgoing(*args, c.state[i, j, :, 5])-outgoing(*args, c.state[i+1, j, :, 5])
                    self.assertLess(abs(signal[i//2, j]-full), 1.e-10)
            c.state[1::2] = c.state[::2]
            np.testing.assert_allclose(feedback(c, ground, t), 0., atol=1.e-11)

    def test_archived_series(self):
        from experiments.persistent import audit, read
        self.assertEqual(audit.report(), read("report.json"))
