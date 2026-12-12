"""Conservation and independent controls for the common-state paired experiment."""
import unittest
import numpy as np
from experiments.continuum.globe import Shell, DAY, CP
from experiments.continuum.weather import LV, LF
from experiments.diurnal import ROOT, audit, wind, ions, radiation, moist, validation
from experiments.diurnal.run import Model, read
from experiments.coupled.tiles import WATER

native = unittest.skipUnless(ions.LIB.exists(), "Run sh experiments/diurnal/build.sh")


class Diurnal(unittest.TestCase):
    def test_sun_and_polar_night(self):
        for kind in ("outside", "inverse"):
            g = Shell(8)
            for day in (0., 79.5, 171.):
                for time in (0., DAY/4, DAY, 6*DAY):
                    mu, factor = radiation.sun(g, time, kind, day)
                    self.assertTrue(np.all((mu > 0) & (mu <= 1)))
                    self.assertAlmostEqual(g.mean((mu*factor).reshape(8,16)), .25, places=14)
                    self.assertTrue((factor == 0).any())
                    if day == 0:
                        self.assertTrue((factor.reshape(8, 16)[-1] == 0).all())

    def test_cloud_phase_enthalpy(self):
        t = np.array([202., 259., 267., 287.])
        dz = np.full(4, 2500.)
        cap, _ = moist.capacity(t, dz)
        initial = cap*1.25
        heat = CP*np.full(4, 2400.)
        temp, vapor, cloud, ice = moist.equilibrate(t, initial, 0., 0., dz, heat)
        np.testing.assert_allclose(vapor+cloud+ice, initial, rtol=2.e-15)
        np.testing.assert_allclose(temp*heat+LV*vapor-LF*ice, t*heat+LV*initial, rtol=1.e-14)
        self.assertGreater(ice[0], 0.)
        self.assertGreater(cloud[-1], 0.)
        self.assertEqual(ice[-1], 0.)

    def test_closed_surface(self):
        p = Model("inverse", case="humid")
        start = p.total_water(), p.energy()
        for _ in range(4):
            moist.surface(p, 900.)
            moist.phases(p, 900.)
        np.testing.assert_allclose((p.total_water(), p.energy()), start, rtol=1.e-14)
        self.assertGreater(p.water[2].max(), 0.)
        self.assertGreaterEqual(p.store.min(), 0.)

    def test_redistribution(self):
        a, b = [Model("inverse", case=k) for k in ("humid", "marine")]
        np.testing.assert_allclose(a.inventory(), b.inventory(), rtol=1.e-13)
        np.testing.assert_allclose(a.energy(), b.energy(), rtol=1.e-14)

    def test_each_species_transport(self):
        p = Model("inverse")
        rng = np.random.default_rng(26)
        p.gas[:] = rng.uniform(.1, 1., p.gas.shape)*p.air[:, None]*1.e-6
        p.water[:] = rng.uniform(0., .0001, p.water.shape)*p.mass
        p.v[:, :-1] = rng.normal(size=p.v[:, :-1].shape)

        def totals():
            return (np.einsum("i,z,izs->s", p.weights, p.dz, p.gas),
                    p.water.sum(-1) @ p.weights, p.weights @ (p.t @ p.mass))

        original = totals()
        for _ in range(6):
            wind.advance(p, 450.)
        for x, y in zip(totals(), original):
            np.testing.assert_allclose(x, y, rtol=1.e-13)
        self.assertGreaterEqual(p.gas.min(), 0.)

    def test_refined_initial_state(self):
        baseline = Model("inverse")
        for n in (4, 6, 8, 10, 12):
            q = Model("outside", n=n, layers=40)
            np.testing.assert_allclose(baseline.inventory(), q.inventory(), rtol=1.e-12)
            np.testing.assert_allclose(q.total_water(), baseline.total_water(), rtol=1.e-12)

    def test_vertical_diffusion(self):
        u = ions.u
        p = ions.Plasma(Shell(4), 1)
        p.y[:, :, 7:11] = np.random.default_rng(2026).random((32, 40, 4))*1.e10
        x = dict(zip(ions.IONS, p.y[0].copy().T))
        u.transport(x, 450.)
        ions.vertical(p.y, 450.)
        np.testing.assert_allclose(p.y[0, :, 7:], np.stack([x[k] for k in ions.IONS[7:]], axis=1), rtol=1.e-12)

    @native
    def test_ion_refinement(self):
        a = validation.compare()
        error = np.array([x["relative_L1"] for x in a["errors"]])
        self.assertTrue(np.all(np.diff(error, axis=0) < 0))
        self.assertLess(error[-1].max(), .0006)

    @native
    def test_dark_columns(self):
        p = Model("inverse")
        mu, f = radiation.sun(p.grid, 0., p.kind, 0.)
        flux, j = radiation.short(p, mu, f, np.zeros_like(p.t), 60.)
        np.testing.assert_array_equal(j[f == 0], 0.)
        np.testing.assert_array_equal(flux[f == 0], 0.)
        self.assertGreater(j.max(), 0.)
        self.assertGreaterEqual(np.diff(flux, axis=1).min(), -1.e-9)

    @native
    def test_restart_from_shared_state(self):
        a, b = Model("inverse"), Model("outside")
        np.testing.assert_array_equal(a.gas, b.gas)
        np.testing.assert_array_equal(a.store, b.store)
        for p in (a, b):
            row, maps = p.step(900.)
            with np.load(ROOT/f"t96/{p.kind}/result.npz") as data:
                np.testing.assert_allclose(maps, data["maps"][0], rtol=1.e-10, atol=1.e-9)
            self.assertLess(abs(row[17]), 1.e-10)
            self.assertLess(abs(row[18]), 1.e-6)
        self.assertFalse(np.array_equal(a.gas, b.gas))

    def test_archive(self):
        summary, csv = audit.report()
        self.assertEqual(summary, read("summary.json", ROOT))
        self.assertEqual(csv, audit.CSV.read_text())
