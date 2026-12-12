"""Numerical, archive and holdout controls for the crossed seasonal experiment."""

import math
import unittest
from itertools import product

import numpy as np

from experiments.contrast import (
    audit,
    collect,
    disk,
    envelope,
    run,
    score,
    timing,
    transfer,
)
from experiments.diurnal.radiation import sun
from experiments.seasonal.direct import pack


class ContrastTests(unittest.TestCase):
    def test_extremal_bounds(self):
        lo, hi = np.array([1.0, 2.0]), np.array([3.0, 4.0])
        a, b = np.array([1.5, 2.4]), np.array([2.5, 3.8])
        knots = np.stack([lo, hi, a, b])
        candidates = [(abs(a - v).sum() - abs(b - v).sum()) / sum(v) for v in product(*knots.T)]
        np.testing.assert_allclose(envelope.bounds((a, b), lo, hi), [min(candidates), max(candidates)])
        np.testing.assert_allclose(envelope.bounds((a, a), lo, hi), [0.0, 0.0], atol=1.0e-12)
        with self.assertRaises(ValueError):
            envelope.bounds((a, b), np.zeros_like(lo), hi)

    def test_interpolation(self):
        a = np.array([0.0, 5.0, 8.0])
        self.assertEqual(score.at(a, 1.5), 6.5)
        self.assertEqual(score.at(a, 2.0), 8.0)
        for t in (-0.001, 2.1, np.nan):
            with self.assertRaises(ValueError):
                score.at(a, t)

    def test_locked_samples(self):
        a, b = [score.observations(c) for c in (False, True)]
        self.assertEqual((len(a[0]), len(a[1]), len(b[0]), len(b[1])), (88, 11, 33, 13))
        self.assertFalse(collect.selection().keys() & collect.selection(True).keys())
        for s in collect.old.STATIONS:
            early, late = [
                {r["year"] for _, r, h in obs.values() if r["station"] == s} for obs, _ in (a, b)
            ]
            self.assertLess(max(early), min(late))
        for _, _, h in [*a[0].values(), *b[0].values()]:
            self.assertTrue(0 < h < h + 12 <= 24 * run.DAYS)

    def test_crossed_restarts(self):
        for state in run.KINDS:
            p, q = [run.initial(state, c) for c in ("full", "cross")]
            self.assertNotEqual(p.kind, q.kind)
            for k, v in pack(p).items():
                np.testing.assert_array_equal(v, pack(q)[k])
            np.testing.assert_array_equal(p.bound, q.bound)
            a, b = [sun(x.grid, x.time + 450, x.kind, x.day) for x in (p, q)]
            self.assertFalse(np.array_equal(a, b))
            for mu, scale in (a, b):
                self.assertAlmostEqual(p.weights @ (mu * scale), 0.25)
            q.grid.q = 0.0
            for k in run.KINDS:
                np.testing.assert_array_equal(
                    sun(q.grid, q.time, k, q.day), sun(q.grid, q.time, "outside", q.day)
                )

    def test_rerun_first_hour(self):
        for case in run.CASES:
            p = run.initial("inverse", case)
            for _ in range(4):
                p.advance(900)
            with np.load(run.FOLDER / case / "inverse" / "7.npz") as f:
                np.testing.assert_allclose(run.level(p), f["hourly"][0, 0], rtol=1.0e-12)
            self.assertEqual(p.grid.calls, 48)

    def test_split(self):
        self.assertEqual(
            audit.split(12, 5, 10, 7), {"total": 7, "light": 2, "state": 5, "interaction": 0}
        )
        self.assertEqual(audit.split(10, 4, 10, 4)["light"], 0)

    def test_sign_null(self):
        a = score.paired([-1, -1, -1, -1, -3, -3], list("abcdee"))
        self.assertAlmostEqual(a["stations"], -1.4)
        self.assertAlmostEqual(a["flights"], -10 / 6)
        self.assertEqual(a["sign_p"], 0.0625)
        self.assertEqual(a["omission"]["e"], -1.0)
        self.assertEqual(score.paired([0, 0], ["a", "b"])["sign_p"], 1.0)
        with self.assertRaises(ValueError):
            score.paired([0, 0], ["a", "a"])

    def test_dateline_and_pole(self):
        f = np.arange(4 * 8 * 2).reshape(1, 4, 8, 2)
        for i in range(4):
            for j in range(8):
                np.testing.assert_array_equal(
                    transfer.interpolate(f, i * 45 - 67.5, j * 45 + 21.25), f[:, i, j]
                )
        np.testing.assert_array_equal(transfer.interpolate(f, -90, 54), f[:, 0].mean(1))
        np.testing.assert_array_equal(transfer.interpolate(f, 67.5, 358.75), f[:, 3, [0, 7]].mean(1))

    def test_constrained_l1(self):
        w = np.ones(2)
        self.assertEqual(transfer.optimum(np.array([0.25, 0.75]), w, w), 0.25)
        self.assertEqual(transfer.optimum(w, 0 * w, w), 0.0)
        self.assertEqual(transfer.optimum(2 * w, w, w), 1.0)
        self.assertEqual(transfer.optimum(-w, w, w), 0.0)

    def test_no_leakage(self):
        row = {
            "station": "B",
            "year": 2000,
            "width": np.ones(8),
            "y": np.arange(8.0),
            "pred": np.ones((2, 8)),
        }
        with self.assertRaises(ValueError):
            transfer.estimate([row], row)
        other = dict(
            row, year=2001, y=np.full(8, np.nan), width=0.9 * row["width"], pred=0.9 * row["pred"]
        )
        base, pred = transfer.estimate([row], other)
        np.testing.assert_allclose(base, 0.9 * row["y"])
        np.testing.assert_allclose(pred, np.stack([base, base]))

    def test_rate(self):
        self.assertEqual(disk.predict(960.0, 0.0), 0.0)
        for q in (0.002, 0.02, 0.4):
            self.assertGreater(disk.predict(960.0, q), 0.0)
            for z in (30, 60):
                a = math.radians(z)
                d = disk.distance(z, q)
                self.assertAlmostEqual(d * d + 2 * q * d * math.cos(a) + q * q, 1.0)
                self.assertAlmostEqual(
                    timing.factor(a, q) * d, 1 - q * math.cos(a) * timing.factor(a, q)
                )
        with self.assertRaises(ValueError):
            disk.distance(60, 1.0)

    def test_transits(self):
        r, _ = disk.report()
        self.assertEqual(r["paired"], 379)
        for bias, q in r["max_q_by_bias"].items():
            self.assertAlmostEqual(
                (r["observed"] + float(bias)) / r["expected"],
                disk.predict(1.0, q) / disk.predict(1.0, r["q"]),
                places=8,
            )
        self.assertEqual(timing.report()["paired"], r["paired"])
