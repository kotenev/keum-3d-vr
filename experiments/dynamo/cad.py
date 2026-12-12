"""Revolved plate blanks, native mm, shared origin on the flat lower RF surface."""
import argparse
import csv
from pathlib import Path
import numpy as np
from scipy.integrate import quad
from OCP.collections import HArray1_gp_Pnt
from OCP.GeomAPI import GeomAPI_Interpolate
from OCP.gp import gp_Pnt, gp_Ax1, gp_Dir
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire
from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer, STEPControl_Reader
from OCP.IFSelect import IFSelect_RetDone
from experiments.horizons.optics import gap
from . import ROOT, save, sha


def height(r, mode):
    if mode == "lower":
        return -10.
    if mode == "flat":
        return 3.2
    return 1000*gap(r/600.)


def solid(mode):
    top = 0. if mode == "lower" else 14.
    points = HArray1_gp_Pnt(1, 121)
    for i, r in enumerate(range(480, 601), 1):
        points.SetValue(i, gp_Pnt(r, 0., height(r, mode)))
    wire = BRepBuilderAPI_MakeWire()
    if mode == "graded":
        interpolator = GeomAPI_Interpolate(points, False, 1.e-9)
        interpolator.Perform()
        curve = interpolator.Curve()
        w = np.linspace(curve.FirstParameter(), curve.LastParameter(), 4801)
        err = max(abs(p.Z()-height(p.X(), mode)) for p in map(curve.Value, w))
        wire.Add(BRepBuilderAPI_MakeEdge(curve).Edge())
    else:
        err = 0.
        wire.Add(BRepBuilderAPI_MakeEdge(points.Value(1), points.Value(121)).Edge())
    vertices = [points.Value(121), gp_Pnt(600, 0., top), gp_Pnt(480, 0., top), points.Value(1)]
    for a, b in zip(vertices, vertices[1:]):
        wire.Add(BRepBuilderAPI_MakeEdge(a, b).Edge())
    face = BRepBuilderAPI_MakeFace(wire.Wire()).Face()
    axis = gp_Ax1(gp_Pnt(0., 0., 0.), gp_Dir(0., 0., 1.))
    body = BRepPrimAPI_MakeRevol(face, axis).Shape()
    volume = quad(lambda r: 2*np.pi*r*(top-height(r, mode)), 480, 600)[0]
    return body, volume, err


def export(path, bodies):
    if path.exists():
        raise FileExistsError(path)
    writer = STEPControl_Writer()
    for part in bodies:
        if writer.Transfer(part, STEPControl_AsIs) != IFSelect_RetDone:
            raise RuntimeError("STEP transfer")
    if writer.Write(str(path)) != IFSelect_RetDone:
        raise RuntimeError("STEP writer")
    reader = STEPControl_Reader()
    if reader.ReadFile(str(path)) != IFSelect_RetDone or reader.TransferRoots() != len(bodies):
        raise ValueError("Invalid STEP record")
    shape = reader.OneShape()
    if not BRepCheck_Analyzer(shape).IsValid():
        raise ArithmeticError("Invalid topology")
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props, 1.e-10)
    return props.Mass()


def run(folder):
    folder.mkdir(exist_ok=True, parents=True)
    parts = {k: solid(k) for k in ("lower", "graded", "flat")}
    records = {}
    for key in (*parts, "assembly"):
        group = [parts[k] for k in (("lower", "graded") if key == "assembly" else (key,))]
        path = folder/(key+".step")
        actual = export(path, [obj for obj, _, _ in group])
        expected = sum(v for _, v, _ in group)
        err = max(e for _, _, e in group)
        if abs(actual/expected-1.) > 1.e-6 or err > .0001:
            raise ArithmeticError((key, expected, actual, err))
        records[key] = dict(volume_mm3=actual, target_mm3=expected, max_sample_error_mm=err,
                            sha256=sha(path.read_bytes()))
    with (folder/"inspection.csv").open("x", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["radius_mm", "target_gap_mm", "flat_gap_mm"])
        for r in np.arange(480., 600.01, .5):
            writer.writerow([r, f"{height(r, 'graded'):.9f}", 3.2])
    save(folder/"solids.json", records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT/"bench")
    run(parser.parse_args().folder)
