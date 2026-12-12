"""Recompute the evidence in the local archive. No network or instruments needed."""

import argparse
import csv
import subprocess
from datetime import date
from pathlib import Path

import numpy as np

from experiments.continuum.medium import FIT
from experiments.equilibrium import ROOT as PREVIOUS
from experiments.persistent import read, save, sha

from . import ROOT, coupon, kit, plot, resolution, sun, vertical, years

CODE = Path("experiments/bench")
MANIFEST = ROOT / "manifest.json"


def inventory():
    files = {
        p
        for d in (CODE, ROOT)
        for p in d.rglob("*")
        if p.is_file() and p != MANIFEST and not p.name.startswith(".") and "__pycache__" not in p.parts
    }
    files.update(sun.ASSETS.glob("bench*"))
    files.update(sun.ASSETS / name for name in kit.FILES)
    files.update(
        [
            kit.DOC,
            PREVIOUS / "manifest.json",
            FIT,
            Path("experiments/test_bench.py"),
            Path("experiments/stability/swap.py"),
            Path("experiments/closure/field.py"),
            Path("experiments/validation/interferometer.py"),
            Path("experiments/dynamo/cad.py"),
        ]
    )
    return {str(p): sha(p.read_bytes()) for p in sorted(files)}


def inspect_cad():
    folder = ROOT / "cad"
    records = read("solids.json", folder)
    if set(records) != {"cover", "graded", "reference", "graded-assembly", "reference-assembly"}:
        raise ValueError("Incomplete CAD set")
    for key, v in records.items():
        path = folder / (key + ".step")
        if (
            sha(path.read_bytes()) != v["sha"]
            or abs(v["imported_mm3"] / v["target_mm3"] - 1) > 1.0e-6
            or v["wall_error_mm"] > 0.0001
        ):
            raise ValueError(path)
    with (folder / "inspection.csv").open() as f:
        rows = list(csv.DictReader(f))
    x = np.arange(0.0, 160.01, 0.5)
    np.testing.assert_array_equal(x, [float(r["x_mm"]) for r in rows])
    w = coupon.shape(x)[0]
    for key, y in (
        ("graded_width_mm", w),
        ("graded_y_left_mm", -w / 2),
        ("graded_y_right_mm", w / 2),
        ("reference_width_mm", coupon.PORT),
        ("depth_mm", coupon.HEIGHT),
    ):
        np.testing.assert_allclose([float(r[key]) for r in rows], y, atol=6.0e-9, rtol=0.0)
    with (folder / "holes.csv").open() as f:
        holes = list(csv.DictReader(f))
    if len(holes) != 66:
        raise ValueError("Missing pilot holes")


def verify(record=False, lean=None):
    hashes = inventory()
    if not record and read(MANIFEST.name, ROOT) != hashes:
        raise ValueError("Evidence changed")
    for name, digest in read("manifest.json", PREVIOUS).items():
        if sha(Path(name).read_bytes()) != digest:
            raise ValueError(name)
    kit.check()
    inspect_cad()
    if sun.PLAN.read_text() != sun.plan(date(2027, 6, 21), 55.7558, 37.6173):
        raise ValueError("Solar plan")
    for path, fields in ((sun.TEMPLATE, sun.COLUMNS), (sun.ASSETS / "bench-vna.csv", coupon.COLUMNS)):
        if path.read_text() != ",".join(fields) + "\n":
            raise ValueError(path)
    for name, module, paths in (
        ("wave", coupon, [coupon.PREDICTION]),
        ("resolution", resolution, [resolution.CSV]),
        ("years", years, [years.CSV, years.DAILY, years.LAYERS]),
    ):
        result, *files = module.report()
        if result != read(name + ".json", ROOT) or files != [p.read_text() for p in paths]:
            raise ValueError(name)
    if (
        vertical.report()[1] != vertical.CSV.read_text()
        or resolution.horizontal() != resolution.HORIZONTAL.read_text()
    ):
        raise ValueError("Spatial maps")
    if plot.render() != plot.SVG.read_text():
        raise ValueError("Plot mismatch")
    if lean:
        s = subprocess.check_output([lean, CODE / "Bench.lean"], text=True)
        if "sorryAx" in s or s != (ROOT / "lean.txt").read_text():
            raise ValueError("Lean")
    if record:
        save(MANIFEST, hashes)
    print(
        "Verified",
        len(hashes),
        "files, two fifth-year budgets, 38 cloud simulations and 324 frequency points.",
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--lean")
    cli.add_argument("--record", action="store_true")
    verify(**vars(cli.parse_args()))
