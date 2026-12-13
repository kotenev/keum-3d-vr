"""Check the published numbers independently against the frozen block tables."""
import csv
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import unittest

from astronomy.scene import observe


ROOT = Path(__file__).resolve().parents[2]


class SolarCheckTests(unittest.TestCase):
    def test_projection_and_observer_scale(self):
        data = json.loads((ROOT / "demos/solar-check.json").read_bytes())
        scene = observe(datetime(2025, 6, 15, 12, tzinfo=timezone.utc), 40, -85)
        radius = math.hypot(*scene["sun_inner_xyz"])
        self.assertGreater(math.hypot(*scene["moon_inner_xyz"]), scene["star_radius"])
        self.assertAlmostEqual(math.hypot(*scene["moon_inner_xyz"]), 20, places=6)
        self.assertLess(radius, scene["crystal_radius"])
        self.assertLess(scene["star_radius"], radius)
        self.assertLess(radius, scene["earth_shell_radius"])
        self.assertAlmostEqual(radius, scene["sun_orbit_radius"], places=6)
        model = data["orbit"]
        self.assertAlmostEqual(radius / scene["earth_shell_radius"], model["radius"] / model["earth"])

    def test_disk_fit_reduces_angular_error(self):
        summary = json.loads((ROOT / "demos/solar-check.json").read_bytes())
        fit = summary["solarDisk"]
        raw = ROOT / "data/contrast_2026-12-12/santiago.tsv"
        values = [float(line.split("\t")[-1]) for line in raw.read_text().splitlines()
                  if line.lstrip()[:1].isdigit() and line.split("\t")[-1].strip()]
        self.assertEqual(len(values), fit["observations"])
        self.assertAlmostEqual(math.fsum(values) / len(values), fit["meanSemidiameterArcsec"])
        target = 2 * fit["meanSemidiameterArcsec"]
        r, a = 6370.998, 6371 * 23 / 29
        distances = [math.hypot(a * math.cos(f), r - a * math.sin(f) * math.sin(.08),
                                a * math.sin(f) * math.cos(.08))
                     for f in map(math.radians, range(360))]

        def rms(radius):
            errors = [7200 * math.degrees(math.asin(radius / d)) - target for d in distances]
            return math.sqrt(math.fsum(e*e for e in errors) / len(errors))

        radius = fit["radiusKm"]
        self.assertAlmostEqual(rms(radius), fit["rmsArcsec"], delta=1e-5)
        for shift in (-.001, .001):
            self.assertLess(rms(radius), rms(radius + shift))

    def test_station_counts_and_flux_residuals(self):
        summary = json.loads((ROOT / "demos/solar-check.json").read_bytes())
        minimum = math.sqrt(1 - (6371 * 23 / 29 / 6370.998)**2)
        self.assertAlmostEqual(summary["orbit"]["floor"], math.degrees(math.asin(minimum)))
        for year, subdir in (("2024", ""), ("2025", "holdout")):
            path = ROOT / "data/concavity_2026-12-12" / subdir / "blocks.csv"
            with path.open() as stream:
                rows = list(csv.DictReader(stream))
            sample = summary["years"][year]
            self.assertEqual(set(sample["sites"]), {r["site"] for r in rows})
            for site, stats in dict(sample["sites"], all=sample["all"]).items():
                group = [r for r in rows if site == "all" or r["site"] == site]
                self.assertEqual(stats["blocks"], len(group))
                self.assertEqual(stats["excluded"], sum(float(r["upper"]) < minimum for r in group))
                residual = 0
                for row in group:
                    g, d, n = (float(row[k]) for k in ("ghi", "dhi", "dni"))
                    residual += max(d + n * minimum - g, g - d - n, 0)
                self.assertAlmostEqual(stats["minimumMaeWm2"], residual / len(group), delta=.005)
