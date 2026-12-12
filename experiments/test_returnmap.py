"""Synthetic regressions and integrity checks for the optical and atmospheric experiments."""

import csv
import unittest
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from experiments.continuum.medium import R
from experiments.persistent import read
from experiments.returnmap import (
    air,
    factor,
    field,
    fields,
    fixture,
    mature,
    readout,
    spatial,
    stability,
    tank,
)


class OpticalTests(unittest.TestCase):
    def test_invariant_and_interface(self):
        for h in tank.HEIGHTS:
            v = tank.ray(h, tank.law("target"))
            self.assertAlmostEqual(v["exit_mm"], tank.integral(h), places=8)
            self.assertLess(v["invariant_error"], 1.0e-9)
            water = tank.ray(h, tank.law("water"))["screen_mm"]
            self.assertAlmostEqual(water, tank.layered(h, [tank.WATER] * 20), places=8)
            self.assertGreater(v["screen_mm"] - water, 23)
        with self.assertRaises(ValueError):
            tank.ray(98, tank.law("water"))

    def test_fixture(self):
        n, v = fixture.validate(fixture.FOLDER / "mask.stl")
        audit = read("audit.json", fixture.FOLDER)
        self.assertEqual(n, audit["triangles"])
        self.assertAlmostEqual(v, audit["target_mm3"], places=3)

    def test_profile_discrimination(self):
        z = tank.CENTERS
        samples = np.stack([tank.target(z), np.full(20, 20.0)], axis=1)
        info, _ = readout.profile(samples, 0.00005)
        self.assertTrue(info["absolute_inverse_square"])
        self.assertFalse(info["linear"])
        samples[:, 0] = tank.law("linear")[0](z)
        info, _ = readout.profile(samples, 0.00005)
        self.assertTrue(info["linear"])
        self.assertFalse(info["scaled_inverse_square"])
        samples[0, 1] = 21
        with self.assertRaises(ValueError):
            readout.profile(samples, 0.00005)

    def test_monotone_envelope(self):
        for h in tank.HEIGHTS:
            n = tank.target(tank.CENTERS)
            lo, hi = readout.envelope(h, n, 0.0001)
            ref = tank.ray(h, tank.law("target"))["screen_mm"]
            self.assertLess(lo, ref)
            if h < 40:
                self.assertGreater(hi, ref)
            if hi is not None:
                self.assertGreater(hi, ref)
            water = np.full(20, tank.WATER)
            lo, hi = readout.envelope(h, water, 0)
            self.assertAlmostEqual(lo, hi, places=8)
            self.assertAlmostEqual(lo, tank.ray(h, tank.law("water"))["screen_mm"], places=8)

    def test_paired_fills(self):
        rays = tank.report()[0]
        with TemporaryDirectory() as d:
            s, p = [Path(d) / name for name in ("s.csv", "p.csv")]
            with s.open("w") as a, p.open("w") as b:
                x, y = csv.writer(a), csv.writer(b)
                x.writerow(tank.SPOTS)
                y.writerow(tank.PROFILES)
                for i in range(3):
                    for row in rays:
                        x.writerow(
                            [
                                i,
                                "a",
                                row["entry_mm"],
                                row["water_screen_mm"],
                                row["ideal_screen_mm"],
                                0.1,
                            ]
                        )
                    for z in tank.CENTERS:
                        y.writerow([i, "b", z, tank.target(z), 20])
            result = readout.analyze(s, p, 0.0001, 0.2)
            for info in result["runs"].values():
                self.assertTrue(all(r["measured"]["within"] for r in info["rays"]))
            original = s.read_text()
            s.write_text(original.replace(str(rays[0]["water_screen_mm"]), "37"))
            with self.assertRaisesRegex(ValueError, "water control"):
                readout.analyze(s, p, 0.0001, 0.2)
            s.write_text(original + original.splitlines()[1])
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                readout.analyze(s, p, 0.0001, 0.2)

    def test_absolute_swap(self):
        self.assertEqual(R, field.R)
        with TemporaryDirectory() as d:
            path = Path(d) / "pairs.csv"
            rows = [",".join(field.HEADER)]
            for i in range(6):
                a, b = ("x", "y") if i % 2 == 0 else ("y", "x")
                rows.append(f"2026-01-01T10:0{i}:00Z,test,{a},{b},100,100,.1,1.00027,1.000268,.1,.1")
            path.write_text("\n".join(rows))
            data = field.analyze(path)["swaps"]
            self.assertEqual(len(data), 3)
            self.assertTrue(all(r["disjoint"] and r["bounds"][1] < 0 for r in data))
            path.write_text(
                "\n".join(rows).replace("1.000268", str(1.00027 * ((R - 100) / (R - 200)) ** 2))
            )
            self.assertFalse(any(r["disjoint"] for r in field.analyze(path)["swaps"]))
            path.write_text("\n".join(rows).replace(",y,x,", ",x,y,"))
            with self.assertRaises(ValueError):
                field.analyze(path)

    def test_missing_data(self):
        a, b = (100, 100, 20, None, True), (1100, 90, 16, None, False)
        self.assertIsNone(air.pair([(True, a), (False, b)], 300))
        self.assertEqual(air.pair([(True, a), (False, b)], 1000), (a, b))
        row = air.measure(a, b)
        self.assertIsNone(row["gradient"])
        self.assertLess(row["scenario_high"], row["required_min"])
        self.assertIsNone(air.bounds((0, 100, 0, 90, False)))
        with self.assertRaises(ValueError):
            air.measure(b, a)


class CloudTests(unittest.TestCase):
    def test_intersection(self):
        a, b = np.zeros((4, 32, 20)), np.zeros((4, 128, 40))
        a[0, :, 0] = 1
        b[0, :, :2] = 0.5
        a[3, :, :6] = b[3, :, :12] = 0.8
        self.assertTrue(np.allclose(spatial.intersect(a, b, 4, 8)[:8], 0))
        b[0, :, :2] = [0.0, 1.0]
        row = spatial.intersect(a, b, 4, 8)
        self.assertAlmostEqual(row[4], 1)
        self.assertTrue(np.allclose(row[5:8], 0))
        b[0] = 0
        b[1, :, :2] = 0.5
        row = spatial.intersect(a, b, 4, 8)
        self.assertAlmostEqual(row[0] + row[1], 2)
        self.assertAlmostEqual(row[4], 0)

    def test_factor_interaction(self):
        errors = {(i, j, k): 10 - 2 * i - j - 6 * i * j - k for i, j, k in product(range(2), repeat=3)}
        np.testing.assert_allclose(list(factor.contributions(errors).values()), [5, 4, 1])

    def test_archive(self):
        case = fields.CASES[0]
        v, h, m = mature.load(case, "inverse")
        self.assertEqual(v.shape, fields.load(case, "inverse").shape)
        v[0, 0, 0, 0] += 1
        with self.assertRaises(AssertionError):
            mature.validate(case, v, h, m)

    def test_annual_overlap(self):
        for kind in ("inverse", "outside"):
            h = stability.history(kind)
            self.assertGreaterEqual(len(h), stability.DAYS)
            self.assertTrue(np.isfinite(h).all())
