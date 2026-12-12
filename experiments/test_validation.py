"""Conservation, independence, optical sensitivity and archive checks."""

import csv
import tempfile
import unittest
from pathlib import Path

import numpy as np

from experiments.persistent import read
from experiments.seasonal.model import CloudModel
from experiments.validation import (
    ROOT,
    audit,
    cloud_clock,
    collect,
    laboratory,
    overlap,
    sondes,
    vertical,
)
from experiments.validation import interferometer as instrument


class ResolutionTests(unittest.TestCase):
    def test_conservative_vertical_split(self):
        for z in (40, 80):
            p = CloudModel("outside", case="humid", workers=1)
            old = p.gas * p.dz[:, None]
            old_heat = p.t * p.mass
            vertical.refine(p, z)
            np.testing.assert_allclose(
                (p.gas * p.dz[:, None]).reshape(32, 20, -1, 22).sum(2), old, rtol=3e-14
            )
            np.testing.assert_allclose((p.t * p.mass).reshape(32, 20, -1).sum(2), old_heat, rtol=3e-14)
            with self.assertRaises(ValueError):
                vertical.refine(p, 40)

    def test_weighted_pool(self):
        n = 12
        w = np.arange(1.0, 2 * n * n + 1)
        w /= w.sum()
        x = np.arange(3 * w.size).reshape(3, -1)
        y, u = audit.pool(x, w, n)
        self.assertEqual(y.shape, (3, 32))
        np.testing.assert_allclose(y @ u, x @ w)
        self.assertAlmostEqual(u.sum(), 1.0)

    def test_fixed_cloud_scale(self):
        # Identical homogeneous child layers must sum to the parent's optical depth.
        def depths(m):
            liq = np.full(m, 0.05 / m)
            ice = liq * 0.2
            f = np.full(m, 0.4)
            radius = np.full(m, 9.0)
            scale = np.full(m, float(m))
            sw = overlap.sunlight(liq[None, :], ice[None, :], 0.0, np.array([0.6]), radius, f, scale)
            lw = overlap.thermal(liq, ice, radius, f, scale)
            return np.r_[sw.sum(), lw.sum(0)]

        for m in (2, 4, 8):
            np.testing.assert_allclose(depths(1), depths(m), rtol=1.0e-13)

    def test_clock_rejects_fractional_cycle(self):
        p = cloud_clock.Subcycled("outside", case="humid", workers=1)
        p.interval = 112.5
        with self.assertRaises(ValueError):
            p.phases(p, 100.0)

    def test_archive(self):
        result = read("resolution.json", ROOT)
        self.assertEqual(len(result["rows"]), 27)
        self.assertEqual(len(result["metrics"]["joint"]), 2)
        self.assertTrue(all(v["end_DU"] < 0 for v in result["rows"]))
        for row in result["rows"]:
            self.assertAlmostEqual(row["inverse_DU"] - row["outside_DU"], row["end_DU"])
        clock = read("cloud_limit.json", ROOT)
        self.assertLess(clock["matched_gap"], clock["old_gap"])


class ObservationTests(unittest.TestCase):
    def test_station_holdout(self):
        data = read("sondes.json", ROOT)
        self.assertEqual(len(collect.frozen()), 172)
        self.assertEqual(data["matched"], 36)
        self.assertEqual(data["ozone"]["flights"], 33)
        self.assertEqual(sum(r["flights"] for r in data["by_site"].values()), 33)
        self.assertEqual(data["disjoint"], 109)
        self.assertEqual(data["optics"], 109)
        self.assertLess(data["air_max_ppm"][-1], data["minimum_ppm"][0])

    def test_coverage_and_partial_bins(self):
        row = {
            "latitude_deg": 19.0,
            "longitude_deg": -155.0,
            "rows": [{"altitude_m": x, "O3_number_density_m3": 1.0e18} for x in range(5000, 25001, 100)],
        }
        models = np.full((2, 4, 8, 8), 1.0e18)
        r = sondes.compare(row, models)
        self.assertEqual(r["covered_m"], 20000)
        self.assertEqual((r["lat_index"], r["lon_index"]), (2, 4))
        self.assertAlmostEqual(r["inverse_loss"], 0.0)
        row["rows"] = row["rows"][4:]
        self.assertIsNone(sondes.compare(row, models))

    def test_polar_averaging(self):
        row = {
            "latitude_deg": -90.0,
            "longitude_deg": 0.0,
            "rows": [{"altitude_m": x, "O3_number_density_m3": 3.5e18} for x in range(5000, 25001, 100)],
        }
        values = np.broadcast_to(np.arange(8)[None, None, :, None] * 1.0e18, (2, 4, 8, 8))
        r = sondes.compare(row, values)
        self.assertEqual(r["lon_index"], -1)
        self.assertAlmostEqual(r["outside_loss"], 0.0)

    def test_domain_and_pressure(self):
        self.assertIsNone(sondes.envelope(99.0, -2.0, 30.0))
        x, lo, hi = sondes.envelope(99.0, 21.0, 40.0)
        self.assertLess(lo, x)
        self.assertLess(x, hi)
        result, _ = laboratory.report()
        self.assertEqual(result["rows"], 900)
        self.assertAlmostEqual(result["targets"][4]["red_kPa"], 218.31245, places=4)
        with self.assertRaises(ValueError):
            laboratory.solve(
                np.array([95.0, 103.0]),
                np.array([1.00024, 1.00027]),
                np.array([1.00022, 1.00025]),
                [3000.0],
            )

    def test_second_period(self):
        annual = read("annual.json", ROOT)
        self.assertEqual(annual["mean"]["days"], 730)
        self.assertEqual(annual["repeated"]["flights"], 7)
        for y in annual["years"]:
            self.assertAlmostEqual(y["inverse"] - y["outside"], y["daily_delta"])
        self.assertAlmostEqual(annual["years"][0]["daily_delta"], 0.382431418)

    def test_fixed_length_replication(self):
        result = read("daylight.json", ROOT)
        self.assertEqual([r["layers"] for r in result], [20, 40, 80])
        original = [
            r
            for r in read("resolution.json", ROOT)["rows"]
            if r["hours"] == 24 and r["n"] == 8 and r["dt"] == 900
        ]
        self.assertEqual(result[0]["toa"], original[0]["toa"])
        self.assertLess(
            abs(result[2]["toa"] - result[1]["toa"]), abs(original[2]["toa"] - original[1]["toa"])
        )
        self.assertGreater(
            abs(result[2]["delta_DU"] - result[1]["delta_DU"]),
            abs(original[2]["end_DU"] - original[1]["end_DU"]),
        )

    def test_budget_partition(self):
        for row in read("budget.json", ROOT).values():
            self.assertAlmostEqual(sum(row["transport"]), 0.0, places=10)
            self.assertAlmostEqual(sum(row["change"]), row["net"], places=10)
            np.testing.assert_allclose(
                np.add(row["transport"], row["chemistry"]), row["change"], atol=1.0e-11
            )


class InstrumentTests(unittest.TestCase):
    def setUp(self):
        self.low = dict(
            zip(
                instrument.COLUMNS,
                [
                    "unit-test",
                    "2025-01-01T10:00:00Z",
                    "633",
                    "0",
                    "0.1",
                    "1",
                    "0.000001",
                    "0.00027",
                    "0.0000001",
                    "synthetic",
                ],
                strict=True,
            )
        )
        self.high = dict(self.low, height_m="1000", excess_path_m="0.00024")

    def test_bounds_and_order(self):
        for path, status in (("0.00024", "below"), ("0.0009", "above")):
            r = instrument.assess([dict(self.high, excess_path_m=path), self.low])
            self.assertEqual(r["classification"], status)
        wide = dict(self.high, path_bound_m="0.001")
        self.assertEqual(instrument.assess([wide, self.low])["classification"], "unresolved")

    def test_invalid_or_empty(self):
        for field, value in (
            ("height_m", "0"),
            ("channel", "1542"),
            ("length_m", "nan"),
            ("calibration", ""),
            ("time_utc", "2025-01-01T10:01:00Z"),
        ):
            with self.assertRaises(ValueError):
                instrument.assess([self.low, dict(self.high, **{field: value})])
        with self.assertRaises(ValueError):
            instrument.analyze(instrument.TEMPLATE)

    def test_csv(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "input.csv"
            with path.open("w") as f:
                out = csv.DictWriter(f, fieldnames=instrument.COLUMNS)
                out.writeheader()
                out.writerows([self.low, self.high])
            self.assertEqual(instrument.analyze(path)["pairs"]["unit-test"]["classification"], "below")
