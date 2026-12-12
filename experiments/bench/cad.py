"""Generate and round-trip two channel bodies and a shared cover (millimetres)."""

import argparse
import csv
from itertools import pairwise, product
from pathlib import Path

import numpy as np
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.BRepBuilderAPI import (
    BRepBuilderAPI_MakeEdge,
    BRepBuilderAPI_MakeFace,
    BRepBuilderAPI_MakeWire,
)
from OCP.BRepPrimAPI import (
    BRepPrimAPI_MakeBox,
    BRepPrimAPI_MakeCylinder,
    BRepPrimAPI_MakePrism,
)
from OCP.collections import HArray1_gp_Pnt
from OCP.GeomAPI import GeomAPI_Interpolate
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Vec
from scipy.integrate import quad

from experiments.dynamo.cad import export
from experiments.persistent import save, sha

from . import ROOT
from .coupon import HEIGHT, shape

SPLIT = HEIGHT / 2
KNOTS = (0, 10, 30, 130, 150, 160)
FOLDER = ROOT / "cad"


def slot(flat):
    wire = BRepBuilderAPI_MakeWire()
    err = 0.0

    def point(x, side):
        return gp_Pnt(x, side * float(shape(x, flat=flat)[0]) / 2, -SPLIT)

    def line(a, b):
        wire.Add(BRepBuilderAPI_MakeEdge(a, b).Edge())

    for side in (-1, 1):
        for a, b in pairwise(KNOTS if side < 0 else KNOTS[::-1]):
            if flat or min(a, b) == 0 or max(a, b) == 160:
                line(point(a, side), point(b, side))
                continue
            n = abs(b - a) * 2 + 1
            points = HArray1_gp_Pnt(1, n)
            for i, x in enumerate(np.linspace(a, b, n), 1):
                points.SetValue(i, point(x, side))
            spline = GeomAPI_Interpolate(points, False, 1.0e-9)
            spline.Perform()
            curve = spline.Curve()
            pts = [
                curve.Value(u)
                for u in np.linspace(curve.FirstParameter(), curve.LastParameter(), n * 12)
            ]
            w = shape(np.array([p.X() for p in pts]))[0]
            err = max(err, float(max(abs(np.array([p.Y() for p in pts]) - side * w / 2))))
            wire.Add(BRepBuilderAPI_MakeEdge(curve).Edge())
        end = 160 if side < 0 else 0
        line(point(end, side), point(end, -side))
    face = BRepBuilderAPI_MakeFace(wire.Wire()).Face()
    return BRepPrimAPI_MakePrism(face, gp_Vec(0, 0, HEIGHT + 1)).Shape(), err


def holes(lid):
    for x, y in product(range(12, 149, 17), (-8.25, 8.25)):
        yield (
            x,
            y,
            10 if lid else SPLIT,
            "-Z",
            3.4 if lid else 2.5,
            10 - SPLIT if lid else 9,
            "through" if lid else "M3x0.5 depth 7",
        )
    for x, y in product((0, 160), (-6.35, 6.35)):
        yield x, y, 6.731 if lid else -6.731, "+X" if x == 0 else "-X", 2.05, 9, "M2.5x0.45 depth 6"


def build(key):
    lid = key == "cover"
    base = SPLIT if lid else -10.0
    h = 10 - SPLIT if lid else 10 + SPLIT
    body = BRepPrimAPI_MakeBox(gp_Pnt(0, -12, base), 160, 24, h).Shape()
    volume = 160 * 24 * h
    error = 0.0
    if not lid:
        flat = key == "reference"
        cut, error = slot(flat)
        body = BRepAlgoAPI_Cut(body, cut).Shape()
        volume -= HEIGHT * quad(lambda x: float(shape(x, flat=flat)[0]), 0, 160, points=KNOTS)[0]
    for x, y, z, d, dia, depth, _ in holes(lid):
        v = {"-Z": (0, 0, -1), "+X": (1, 0, 0), "-X": (-1, 0, 0)}[d]
        axis = gp_Ax2(gp_Pnt(x, y, z), gp_Dir(*v))
        tool = BRepPrimAPI_MakeCylinder(axis, dia / 2, depth).Shape()
        body = BRepAlgoAPI_Cut(body, tool).Shape()
        volume -= np.pi * depth * (dia / 2) ** 2
    return body, volume, error


def run(folder):
    folder.mkdir(exist_ok=True, parents=True)
    parts = {name: build(name) for name in ("cover", "graded", "reference")}
    records = {}
    for key in (*parts, "graded-assembly", "reference-assembly"):
        group = [parts[key]] if key in parts else [parts[key.split("-")[0]], parts["cover"]]
        path = folder / (key + ".step")
        actual = export(path, [p[0] for p in group])
        target = sum(p[1] for p in group)
        error = max(p[2] for p in group)
        if abs(actual / target - 1) > 1.0e-6 or error > 0.0001:
            raise ArithmeticError((actual, target, error))
        records[key] = {
            "target_mm3": target,
            "imported_mm3": actual,
            "wall_error_mm": error,
            "sha": sha(path.read_bytes()),
        }
    save(folder / "solids.json", records)
    with (folder / "inspection.csv").open("x", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            [
                "x_mm",
                "graded_width_mm",
                "graded_y_left_mm",
                "graded_y_right_mm",
                "reference_width_mm",
                "depth_mm",
            ]
        )
        for x in np.arange(0, 160.01, 0.5):
            w = float(shape(x)[0])
            writer.writerow([x, f"{w:.8f}", f"{-w / 2:.8f}", f"{w / 2:.8f}", 7.112, 3.556])
    with (folder / "holes.csv").open("x", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            ["part", "x_mm", "y_mm", "z_mm", "direction", "diameter_mm", "depth_mm", "finish"]
        )
        for key in parts:
            writer.writerows((key, *row) for row in holes(key == "cover"))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--folder", type=Path, default=FOLDER)
    run(cli.parse_args().folder)
