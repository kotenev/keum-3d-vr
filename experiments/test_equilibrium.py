"""Numerical controls for the equilibrium experiments."""

import unittest
from math import cos, radians

import numpy as np

from experiments.concavity.trajectory import bent
from experiments.equilibrium import (
    annual,
    compare,
    guide,
    maxwell,
    mesh,
    pulse,
    refinement,
    satellite,
    shadow,
)
from experiments.persistent import read
from experiments.seasonal.direct import pack


class Atmosphere(unittest.TestCase):
    def test_pulse(self):
        for kind in mesh.KINDS:
            p = annual.initial(kind)
            inv = p.inventory()
            before = p.ozone()
            gases = p.gas.copy()
            pulse.perturb(p, 1)
            np.testing.assert_allclose(p.inventory(), inv, rtol=1.0e-13)
            np.testing.assert_allclose(p.ozone(), 1.05 * before)
            np.testing.assert_allclose(
                (p.gas[:, :, 3] - gases[:, :, 3]) + 1.5 * (p.gas[:, :, 5] - gases[:, :, 5]),
                0.0,
                atol=2.0e-15 * gases[:, :, 3].max(),
            )
            with self.assertRaises(ValueError):
                pulse.perturb(p, 0)

    def test_annual_restart(self):
        p = annual.initial("inverse")
        self.assertEqual(p.time, 1186 * 86400)
        with np.load(annual.run.FOLDER / "full" / "inverse" / "91.npz") as a:
            for k, v in pack(p).items():
                np.testing.assert_array_equal(a[k], v)
        with self.assertRaises(ValueError):
            annual.restart(p, annual.run.FOLDER / "full" / "inverse", "91", 1187)

    def test_thirds(self):
        p = mesh.Model("inverse", 4, 60)
        self.assertTrue(np.all(p.dz[:18] == 2500.0 / 3))
        row, m = p.advance(300)
        self.assertEqual(p.grid.calls, 4)
        self.assertAlmostEqual(m[0] @ p.weights, row[0])
        np.testing.assert_allclose(p.inventory(), p.start, rtol=1.0e-10)
        with self.assertRaises(ValueError):
            p.advance(200)

    def test_identical_mesh(self):
        for kind in mesh.KINDS:
            a = refinement.load((4, 20, 900), kind, 3)
            d = refinement.distance(a, a)
            self.assertTrue(all(v == 0 for v in d.values()))

    def test_overlap(self):
        x = np.arange(32.0).reshape(4, 8)

        def trial(n):
            values = x.repeat(n // 4, 0).repeat(n // 4, 1).ravel()
            return {"n": n, "m": np.tile(values, (2, 6, 1))}

        np.testing.assert_array_equal(refinement.overlap(trial(12), trial(16)), 0)
        a, b = trial(12), trial(8)
        a["m"] += 1
        np.testing.assert_allclose(refinement.overlap(a, b), 1.0)

    def test_spectral_control(self):
        a = refinement.load((4, 20, 900), "outside", 24)
        b = refinement.load((12, 3, 6), "outside", 24, True)
        np.testing.assert_array_equal(a["h"], b["h"])


class Climate(unittest.TestCase):
    def test_area_weights(self):
        w = satellite.weights()
        self.assertAlmostEqual(w.sum(), 1.0)
        np.testing.assert_allclose(w, w[::-1], atol=1.0e-15)
        self.assertGreater(w.min(), 0.0)
        np.testing.assert_allclose(compare.remap(np.ones((361, 720))), 1.0)

    def test_seam(self):
        v = np.zeros((361, 720))
        v[:, 359] = 1.0
        a = compare.remap(v).reshape(4, 8)
        np.testing.assert_allclose(a[:, 0], 1 / 90)
        np.testing.assert_array_equal(a[:, 1:], 0.0)

    def test_calendar(self):
        v = np.repeat(np.arange(12.0), compare.MONTHS)
        np.testing.assert_array_equal(compare.monthly(v), np.arange(12.0))
        with self.assertRaises(ValueError):
            compare.monthly(v[:-1])

    def test_provenance(self):
        self.assertEqual(len(set(satellite.KEYS)), 120)
        self.assertEqual(read("plan.json", satellite.DIR), satellite.PLAN)
        self.assertTrue(all(satellite.path(k).is_file() for k in satellite.KEYS))


class Optics(unittest.TestCase):
    def test_zenith(self):
        for a in (4.0, 32.0, 70.0):
            self.assertAlmostEqual(shadow.zenith(a, 0), a)
            for q in (0.01, 0.02):
                self.assertAlmostEqual(cos(radians(shadow.zenith(a, q))), bent(cos(radians(a)), 1.0, q))
        with self.assertRaises(ValueError):
            shadow.zenith(-1, 0.03)

    def test_rod_corrections(self):
        self.assertLess(shadow.sight(45, 0.0, 0.0), 45.0)
        self.assertAlmostEqual(shadow.sight(45, 0.0, 15.0, 0.0), 44.75)
        self.assertEqual(shadow.DATA[-1][6], 754.5)

    def test_inversion(self):
        x = np.linspace(guide.INNER, 1.0, 101)
        np.testing.assert_allclose(
            np.sqrt(1 - (guide.WAVELENGTH / (2 * guide.gap(x))) ** 2), guide.A / x**2
        )
        for a in (0.0, 30.0, 60.0):
            self.assertLess(abs(guide.ray(a)["error_deg"]), 1.0e-10)
        with self.assertRaises(ValueError):
            guide.ray(45, 0.5)

    def test_cutoff_margin(self):
        for x in (0.02, 0.2, 0.9):
            r = guide.limits(x, 0.8)
            margin = r["cutoff_margin_Hz"] / guide.FREQ
            self.assertTrue(r["outer"] ** 2 / 2 <= margin <= r["outer"] ** 2)

    def test_discrete_wave(self):
        self.assertGreater(guide.wave(512, 283) / guide.wave(1024, 283), 15.0)
        with self.assertRaises(ValueError):
            guide.wave(256, 1000)

    def test_maxwell(self):
        flat = maxwell.solve(96, 1, flat=True)
        self.assertLess(abs(flat["phase_offset_rad"]), 1.0e-5)
        self.assertLess(flat["reflected"], 1.0e-12)
        for mode in (1, 4, 8):
            v = maxwell.solve(96, mode)
            self.assertAlmostEqual(v["reflected"] + v["transmitted"], 1.0, places=10)
        with self.assertRaises(ValueError):
            maxwell.solve(48, 2, 0.4)
