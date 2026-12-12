"""Conservation, regression, data separation and synthetic sensor controls."""

import itertools
import unittest
from pathlib import Path

import numpy as np
from scipy.linalg import solve_banded

from experiments.closure.cloud import Coherent
from experiments.diurnal.radiation import sun
from experiments.stability import (
    cloud_audit,
    collect,
    fall,
    mixing,
    optical,
    profiles,
    swap,
    transport,
    year,
)
from experiments.validation.collect import frozen
from experiments.validation.vertical import refine


class Sediment(unittest.TestCase):
    def test_conservation(self):
        x = np.random.default_rng(42).random((8, 13))
        for c in (0.0, 0.1, 0.5, 1.0, 2.0, 2.8, 12.7, 13.0, 14.0):
            y, lost = fall.translate(x, c)
            self.assertGreaterEqual(y.min(), 0)
            np.testing.assert_allclose(x.sum(1), y.sum(1) + lost, rtol=1e-14)
        with self.assertRaises(ValueError):
            fall.translate(x, -1.0)

    def test_translation(self):
        a = np.array([[1.0, 2.0, 3.0, 4.0, 5.0]])
        x, out = fall.translate(a, 2.0)
        np.testing.assert_array_equal(x, [[3, 4, 5, 0, 0]])
        np.testing.assert_array_equal(out, [3])
        x, out = fall.translate(a, 0.5)
        np.testing.assert_allclose(x[:, 1:3], [[2.5, 3.5]])

    def test_analytic_pulse(self):
        rows = cloud_audit.manufactured()
        self.assertLess(rows[-1]["limited"], 0.001)
        self.assertLess(rows[-1]["limited"], rows[-1]["donor"] / 20)
        self.assertTrue(all(b["limited"] < a["limited"] for a, b in itertools.pairwise(rows)))

    @unittest.skipUnless(Path("build/closure.so").exists(), "Compiled optics not built")
    def test_same_radiation(self):
        p = fall.Plume("outside", case="humid", workers=2, face_height=True)
        refine(p, 80)
        p.phases(p, 450.0)
        mu, _ = sun(p.grid, 450, p.kind, p.day)
        for a, b in zip(Coherent.transfer(p, mu, True), p.transfer(mu, True)):
            np.testing.assert_array_equal(a, b)


class Mixing(unittest.TestCase):
    def test_m_matrix(self):
        mass = np.array([45.0, 2.0, 5.0, 10.0])
        matrix = mixing.operator(np.full(4, 20.0), mass, 900.0, 10.0)
        weights = solve_banded((1, 1), matrix, np.diag(mass))
        self.assertGreaterEqual(weights.min(), 0.0)
        np.testing.assert_allclose(weights.sum(1), 1.0)
        np.testing.assert_allclose(mass @ weights, mass)

    def test_mixed_state(self):
        p = mixing.Mixed("inverse", case="humid", workers=2, face_height=True)
        refine(p, 80)
        h = p.energy()
        w = p.total_water()
        a = p.inventory()
        mixing.diffuse(p, 450)
        np.testing.assert_allclose(p.inventory(), a, rtol=1e-13)
        np.testing.assert_allclose(p.total_water(), w, rtol=1e-13)
        np.testing.assert_allclose(p.energy(), h, rtol=1e-13)


class Tracer(unittest.TestCase):
    def test_transport(self):
        rng = np.random.default_rng(440)
        q = rng.random((15, 18))
        mass = rng.uniform(0.5, 2.0, (15, 1))
        w = rng.uniform(-0.1, 0.1, q.shape)
        w[-1] = 0.0
        # Horizontal flux divergence chosen to balance the local air divergence.
        h = -q * transport.difference(w)
        donor = w * np.where(w > 0, q, np.roll(q, -1, 0))
        base = q - (h + transport.difference(donor)) / mass
        flux = transport.correction(q, mass, w, h, 1.0)
        self.assertTrue(np.any(flux))
        result = base - transport.difference(flux) / mass
        self.assertTrue(result.min() >= q.min() - 1e-14 and result.max() <= q.max() + 1e-14)
        np.testing.assert_allclose((result * mass).sum(0), (base * mass).sum(0), rtol=1e-14)
        np.testing.assert_array_equal(
            transport.correction(q * 0 + 1, mass, w, -transport.difference(w), 1.0), 0.0
        )
        with self.assertRaises(ValueError):
            transport.correction(q, mass, w + 0.1, h, 1.0)

    @unittest.skipUnless(Path("build/closure.so").exists(), "Compiled optics not built")
    def test_coupled_step(self):
        p = year.source("inverse")
        p.grid = transport.Limited(p)
        before = p.weights @ p.ozone()
        _, terms, loss = p.advance(900)
        self.assertEqual(p.grid.calls, 12)
        self.assertAlmostEqual(terms[0].sum(), 0.0, places=10)
        self.assertAlmostEqual((p.weights @ p.ozone() - before).sum(), terms[1].sum() - loss, places=10)


class Observations(unittest.TestCase):
    def test_disjoint(self):
        plan = collect.selection()
        self.assertFalse(set(plan) & set(frozen()))
        obs, rejected = profiles.read_profiles()
        self.assertEqual(len(plan), 37)
        self.assertEqual(len(obs), 32)
        self.assertEqual(len(rejected), 5)

    def test_relative(self):
        self.assertAlmostEqual(optical.delta(1.0), -12.20703125)
        record = optical.report()
        self.assertTrue(record["relative_only"])
        self.assertEqual(len(record["thresholds"]["48"]["daily"]), 9)
        with self.assertRaises(ValueError):
            optical.delta(1.0, 0.0)

    def synthetic(self):
        rows = []
        for i, sensors in enumerate(("AB", "BA", "BA", "AB")):
            for j, sensor in enumerate(sensors):
                # The sensor gains drift in log-index. True index is constant.
                bias = (i + 1) * 1e-6 if sensor == "A" else -2e-6
                row = [
                    "synthetic",
                    sensor,
                    str(i),
                    f"2026-01-01T10:0{i}:00Z",
                    "633",
                    str(j * 100),
                    "0",
                    "1",
                    "0",
                    str(1.00027 * np.exp(bias) - 1),
                    "1e-9",
                    "test",
                ]
                rows.append(dict(zip(swap.COLUMNS, row, strict=True)))
        return rows

    def test_cancel_drift(self):
        result = swap.reduce_cycle(self.synthetic()[::-1])
        a, b = result["observed_ppm_km"]
        self.assertLess(a, 0.0)
        self.assertGreater(b, 0.0)
        self.assertLess(b, 0.05)
        self.assertEqual(result["classification"], "below")

    def test_failure_controls(self):
        with self.assertRaises(ValueError):
            swap.analyze(swap.TEMPLATE)
        rows = self.synthetic()
        rows[-1]["instrument"] = "A"
        with self.assertRaises(ValueError):
            swap.reduce_cycle(rows)
        rows = self.synthetic()
        for r in rows[-2:]:
            r["time_utc"] = "2026-01-01T10:07:00Z"
        with self.assertRaises(ValueError):
            swap.reduce_cycle(rows)
