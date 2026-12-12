"""Numerical and observation safeguards for the closure trials."""

import csv
import tempfile
import unittest
from pathlib import Path

import numpy as np

from experiments.closure import ROOT, balance, cloud, fast, field, surface
from experiments.continuum import infrared
from experiments.persistent import read


class Clouds(unittest.TestCase):
    def test_exact_overlap(self):
        raw = np.array([[[0.4, 0.8], [0.8, 1.2]]])
        f = np.array([[0.25, 0.5]])
        a, b = raw[0] / f[0, :, None]
        for beam in (None, [1.25]):

            def trans(x, beam=beam):
                return np.exp(-1.66 * x) if beam is None else 1.25 / (1.25 + x)

            result = cloud.equivalent(raw, f, 2, beam)
            np.testing.assert_allclose(
                trans(result.sum(1)[0]), 0.25 * trans(a + b) + 0.25 * trans(b) + 0.5
            )
            self.assertTrue((result <= raw + 1e-14).all())

    def test_opaque(self):
        raw = np.full((2, 4, 3), 2000.0)
        np.testing.assert_allclose(cloud.equivalent(raw, np.ones((2, 4)), 4), raw)
        with self.assertRaises(ValueError):
            cloud.equivalent(raw, np.zeros((2, 4)), 4)

    def test_uniform_refinement(self):
        raw = np.array([[[0.3]], [[0.8]]])
        f = np.array([[0.53], [0.9]])
        for beam in (None, [0.2, 0.3]):
            actual = cloud.equivalent(raw.repeat(8, 1) / 8, f.repeat(8, 1), 8, beam)
            np.testing.assert_allclose(actual.sum(1), cloud.equivalent(raw, f, 1, beam).sum(1))

    def test_non_cancellation(self):
        a, b = [balance.load((4, z, 900, 24), "inverse") for z in (20, 40)]
        gap = balance.distance(a, b)
        self.assertGreater(gap["toa_l1"], gap["toa"])
        with self.assertRaises(ValueError):
            balance.distance(a, balance.load((4, 20, 900, 3), "inverse"))


class Surface(unittest.TestCase):
    def test_budget(self):
        p = surface.initial("inverse", "uptake")
        oxygen = p.inventory()
        before = p.gas[:, 0, 5].copy()
        loss = p.deposit(900)
        np.testing.assert_allclose(p.inventory(), oxygen, rtol=1e-14)
        np.testing.assert_allclose(p.gas[:, 0, 5], before * np.exp(-900 * p.velocity / p.dz[0]))
        self.assertGreater(loss, 0.0)

    @unittest.skipUnless(Path("build/closure.so").exists(), "Optional compiled kernel")
    def test_table_corners(self):
        g = infrared.load("gas")
        p, t = np.meshgrid(g["press_ref"], np.array([160.0, 210.0, 250.0, 298.0, 355.0]))
        p, t = p.ravel(), t.ravel()
        dry = np.full_like(t, 1e21)
        mix = {k: np.linspace(0.0, 1e-5, len(t)) for k in g["gas_names"]}
        for a, b in zip(fast.optics(p, t, dry, mix), infrared.gas_optics(p, t, dry, mix)):
            np.testing.assert_array_equal(a, b)

    def test_absorption(self):
        rng = np.random.default_rng(42)
        tau = rng.random((8, 3, 256))
        frac = rng.random(tau.shape)
        temp = 180 + rng.random((8, 3)) * 100
        ground = np.full(3, 288.0)
        up, down, _ = infrared.solve(tau, frac, temp, ground, emissivity=1.0, order=3)
        np.testing.assert_array_equal(
            fast.absorption_flux(tau, frac, temp, ground, 3), (down - up).sum(-1).T
        )


class Field(unittest.TestCase):
    def setUp(self):
        # Synthetic equal-index levels and a positive angular excess.
        base = ["test", "2026-03-01T10:00:00+00:00", "633"]
        pair = [base + [str(h), "0.005", "1", "0", "0.00027", "1e-8", "synthetic"] for h in (1, 101)]
        self.phase = [dict(zip(field.PHASE, v)) for v in pair]
        self.angle = dict(
            zip(
                field.COLUMNS,
                base
                + [
                    "800",
                    "0.01",
                    "90",
                    str(90 + 800 * field.ARCSEC / field.R / 3600),
                    ".1",
                    ".1",
                    "synthetic",
                ],
            )
        )

    def test_combined(self):
        result = field.combine(self.angle, self.phase)
        self.assertTrue(result["outside"]["compatible"])
        self.assertFalse(result["inverse"]["compatible"])
        self.phase[1]["excess_path_m"] = str(1.00027 * ((field.R - 1) / (field.R - 101)) ** 2 - 1)
        result = field.combine(self.angle, self.phase)
        self.assertTrue(result["inverse"]["compatible"])
        self.assertFalse(result["outside"]["compatible"])

    def test_missing(self):
        with self.assertRaises(ValueError):
            field.analyze(field.TEMPLATE, Path("mkdocs/assets/refractometer-template.csv"))
        with self.assertRaises(ValueError):
            field.combine(dict(self.angle, channel="1542"), self.phase)
        with self.assertRaises(ValueError):
            field.normalized(dict(self.angle, arc_m="nan"))

    def test_repeated(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = (Path(d) / k for k in ["a.csv", "b.csv"])
            for p, items in ((a, [self.angle]), (b, self.phase)):
                with p.open("w") as f:
                    writer = csv.DictWriter(f, fieldnames=items[0])
                    writer.writeheader()
                    writer.writerows(items)
            self.assertEqual(len(field.analyze(a, b)["observations"]), 1)
            with a.open("a") as f:
                csv.DictWriter(f, fieldnames=self.angle).writerow(self.angle)
            with self.assertRaises(ValueError):
                field.analyze(a, b)

    def test_report(self):
        self.assertEqual(read("field.json", ROOT), field.report())
        self.assertEqual(field.report()["epochs"], 1987)
