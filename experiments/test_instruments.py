"""Portable exercises, atmospheric limits and the printed recipe."""

import csv
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from experiments.concavity.refraction import index
from experiments.instruments import figures, pack, weather


class InstrumentTests(unittest.TestCase):
    def test_formula(self):
        for p, t, rh in [(50, 0, 0), (95, 20, 45), (120, 35, 100)]:
            self.assertEqual(index(p, t, rh), weather.index(p, t, rh))
        with self.assertRaises(ValueError):
            weather.measure([100, 0, 50], [0.1, 0.2, 3, 0.3])
        with self.assertRaises(ValueError):
            weather.index(1013, 20, 10)

    def test_weather(self):
        row = "2026-01-01T10:00:00Z,DEMO,100,100,0.1,A,B,100,20,50,98.8,19.4,50,0.1,0.2,3,0.3"
        with tempfile.TemporaryDirectory() as d:
            fn = Path(d) / "meteo.csv"
            header = ",".join(weather.KEYS) + "\n"
            for body in (
                "",
                row + "\n" + row,
                row.replace("A,B", "A,A"),
                row.replace("100,20", "nan,20"),
                row.replace("Z", ""),
            ):
                fn.write_text(header + body)
                with self.assertRaises(ValueError):
                    weather.process(fn)
            fn.write_text(header + row)
            result = weather.process(fn)["rows"][0]
            self.assertAlmostEqual(result["estimate_ppm_km"], -26.57, places=2)
            self.assertLess(result["scenario_ppm_km"][1], 0)

    def test_materials(self):
        doc = pack.BOOK.read_text()
        with (pack.ASSETS / "returnmap-recipe.csv").open() as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 20)
        for r in rows:
            text = "| {} | {} | {:.2f} | {:.2f} | {:.3f} | {:.6f} |".format(
                r["order"],
                r["depth_mm"],
                *[float(r[k]) for k in ("sucrose_g", "water_g", "percent_mass", "index_589")],
            )
            self.assertIn(text.replace(".", ","), doc)
        for p in pack.ASSETS.glob("instruments-*.svg"):
            self.assertEqual(figures.draw(p.stem.removeprefix("instruments-")), p.read_text())

    def test_portable(self):
        with tempfile.TemporaryDirectory() as d, ZipFile(pack.KIT) as z:
            folder = Path(d)
            for name, data in pack.contents().items():
                self.assertEqual(data, z.read(name))
            z.extractall(folder)
            for row in (folder / "SHA256SUMS").read_text().splitlines():
                digest, name = row.split("  ")
                self.assertEqual(hashlib.sha256((folder / name).read_bytes()).hexdigest(), digest)
            for cmd in [
                "-m returnmap.readout demo/spots.csv demo/profile.csv demo-tank.json --index-bound 0.0001 --water-bound 0.3",
                "-m returnmap.field demo/field.csv demo-air.json",
                "weather.py demo/weather.csv demo-weather.json",
            ]:
                self.assertIn(cmd, pack.BOOK.read_text())
                subprocess.run([sys.executable, *cmd.split()], cwd=folder, check=True)
            data = json.loads((folder / "demo-tank.json").read_text())
            self.assertAlmostEqual(data["runs"]["D1"]["rays"][0]["shift"], 23.43, places=2)
            air = json.loads((folder / "demo-air.json").read_text())["swaps"]
            self.assertEqual(len(air), 3)
            self.assertAlmostEqual(air[0]["gradient_ppm_km"], -19.99, places=2)
