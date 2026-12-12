"""Synthetic controls for the instrument kit and the coupled atmosphere."""

import csv
import io
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

from experiments.bench import (
    clouds,
    coupon,
    field,
    fifth,
    resolution,
    sun,
    vertical,
    vna,
    years,
)
from experiments.closure import field as reciprocal
from experiments.continuum.medium import R
from experiments.discrimination.solar import as_csv
from experiments.stability import swap


class Projection(unittest.TestCase):
    def setUp(self):
        plan = csv.DictReader(io.StringIO(sun.plan(date(2027, 6, 21), 55.7558, 37.6173)))
        self.pred = next(r for r in plan if "09:30" in r["plan_utc"])
        self.row = dict(
            zip(
                sun.COLUMNS,
                ["id", self.pred["plan_utc"], 55.7558, 37.6173, 1000, 626, 639, 0.5, 1, 1, 1, 2, "ref"],
                strict=True,
            )
        )

    def test_blind_models(self):
        for label in sun.models():
            row = dict(
                self.row, near_mm=self.pred[label + "_near_mm"], far_mm=self.pred[label + "_far_mm"]
            )
            info = sun.observation(row)
            self.assertEqual([k for k in sun.models() if info[k]["compatible"]], [label])
        broad = sun.observation(dict(self.row, sky_bound_arcmin=65))
        self.assertTrue(all(broad[k]["compatible"] for k in sun.models()))
        neither = sun.observation(dict(self.row, near_mm=700, far_mm=714))
        self.assertFalse(any(neither[k]["compatible"] for k in sun.models()))

    def test_reject(self):
        for key, val in [
            ("time_utc", "2027-06-21T09:30"),
            ("near_mm", "nan"),
            ("height_mm", 0),
            ("far_mm", 660),
            ("level_bound_arcmin", -1),
            ("calibration", " "),
        ]:
            with self.assertRaises(ValueError):
                sun.observation(dict(self.row, **{key: val}))
        with self.assertRaises(ValueError):
            sun.analyze(sun.TEMPLATE)
        with self.assertRaises(ValueError):
            sun.plan(date(2027, 1, 1), 90, 0)
        with TemporaryDirectory() as d:
            f = Path(d) / "obs.csv"
            f.write_text(as_csv([self.row, dict(self.row, id="again")]))
            with self.assertRaises(ValueError):
                sun.analyze(f)


class Field(unittest.TestCase):
    def test_two_instruments(self):
        angles, phase = [], []
        for n, (a, b) in enumerate(("AB", "BA", "BA", "AB")):
            t = f"2026-03-20T13:0{n}:00Z"
            for j, device in enumerate((a, b)):
                excess = 270.0e-6 + (1 if device == "A" else -1) * (n + 1) * 1.0e-8
                phase.append(
                    dict(
                        zip(
                            swap.COLUMNS,
                            [
                                "abba",
                                device,
                                n,
                                t,
                                633,
                                1 + j * 2,
                                0.001,
                                1,
                                1.0e-6,
                                excess,
                                1.0e-8,
                                "cert",
                            ],
                            strict=True,
                        )
                    )
                )
            z = 90 + 800 * reciprocal.ARCSEC / R / 7200
            angles.append(
                dict(zip(reciprocal.COLUMNS, [n, t, 633, 800, 0.02, z, z, 1, 1, "survey"], strict=True))
            )
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "phase.csv"
            q = Path(tmp) / "angles.csv"
            p.write_text(as_csv(phase))
            q.write_text(as_csv(angles))
            info = field.analyze(q, p, 0.1)["cycles"]["abba"]
            self.assertTrue(info["outside"])
            self.assertFalse(info["inverse"])
            self.assertEqual(info["classification"], "below")
            with self.assertRaises(ValueError):
                field.analyze(q, p, 0)
            angles[-1]["time_utc"] = angles[0]["time_utc"]
            q.write_text(as_csv(angles))
            with self.assertRaises(ValueError):
                field.analyze(q, p, 0.1)


class Microwave(unittest.TestCase):
    def test_shape(self):
        for x in (10, 30, 130, 150):
            w, s = coupon.shape([x - 0.00001, x, x + 0.00001])
            self.assertAlmostEqual((w[2] - w[0]) / 0.00002, s[1], places=6)
        for x in (0, 160):
            self.assertEqual(coupon.shape(x)[0], coupon.PORT)
        with self.assertRaises(ValueError):
            coupon.shape(-0.01)

    def test_port(self):
        f = 30000
        beta = np.sqrt((2 * np.pi * f * 1.0e3 / coupon.c) ** 2 - (np.pi / coupon.PORT) ** 2)
        s = coupon.solve(f, flat=True)
        self.assertLess(abs(s[1] - np.exp(-160j * beta)), 1.0e-7)
        graded = coupon.solve(f)
        self.assertLess(abs(graded[1] - graded[2]), 1.0e-9)
        self.assertLess(abs(sum(abs(graded[:2]) ** 2) - 1), 1.0e-9)
        with self.assertRaises(ValueError):
            coupon.solve(20000)

    def test_sweeps(self):
        predicted = vna.read_sweeps(coupon.PREDICTION, True)["model", "model"]
        rows = [
            dict(mount=i, sample=k, calibration="test", MHz=f, **coupon.coefficients(s))
            for i in range(3)
            for k, v in predicted.items()
            for f, s in zip(coupon.GRID, v, strict=True)
        ]
        with TemporaryDirectory() as tmp:
            f = Path(tmp) / "s.csv"
            f.write_text(as_csv(rows))
            report = vna.analyze(f)
            self.assertAlmostEqual(report["predicted_change_ps_30GHz"], 155.1963, places=3)
            self.assertLess(report["mounts"][0]["mae_delay_ps"], 1.0e-9)
            for bad in (rows[:-1], rows + [rows[0]], rows[:162]):
                f.write_text(as_csv(bad))
                with self.assertRaises(ValueError):
                    vna.analyze(f)


class Atmosphere(unittest.TestCase):
    @unittest.skipUnless(Path("build/bench-phase.so").exists(), "compile phase.cpp first")
    def test_scalar(self):
        self.assertLess(max(resolution.scalar()["max_abs"]), 1.0e-6)
        x = np.ones((2, 6))
        with self.assertRaises(ValueError):
            clouds.partition(x, -x, x, x, x[0], x[0], 0.2)

    def test_sublayers(self):
        for z in vertical.LAYERS:
            w, t, _ = clouds.samples(z, 240)
            np.testing.assert_allclose(w.sum(1), 1.0, atol=1.0e-14)
            np.testing.assert_allclose((w * t).sum(1), 0.0, atol=2.0e-13)
        with self.assertRaises(ValueError):
            clouds.samples(100, 240)

    def test_conservation(self):
        for kind in fifth.KINDS:
            start, h, terms, sink, profiles = years.trace(kind, 1470)
            self.assertEqual(len(h), 10)
            self.assertAlmostEqual(
                profiles[-1].sum() - start.sum(), terms[:, 1].sum() - sink.sum(), places=8
            )
        with (
            patch.object(years, "read", return_value={"first": 0, "last": 1470}),
            self.assertRaises(ValueError),
        ):
            years.trace("inverse", 1470)

    def test_height_projection(self):
        rows, _ = vertical.report()
        self.assertEqual(len(rows), 56)
        for r in rows:
            self.assertLessEqual(r["condensate_column"], r["condensate_3d"] + 1.0e-13)


if __name__ == "__main__":
    unittest.main()
