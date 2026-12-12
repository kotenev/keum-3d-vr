"""One-piece double mask support. mm, horizontal x, vertical z pointing up."""

import argparse
import math
import struct
from collections import Counter
from pathlib import Path

import numpy as np

from experiments.persistent import save, sha

from . import ROOT, tank

FOLDER = ROOT / "fixture"


def box(x, y, z, a, b, c):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt

    return BRepPrimAPI_MakeBox(gp_Pnt(x, y, z), a, b, c).Shape()


def geometry():
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse

    base = box(0, -20, -75, 150, 40, 8)
    for x, shift in ((0, 150 * math.tan(math.radians(tank.ANGLE))), (148, 0)):
        upright = box(x, -20, -67, 2, 40, 77)
        for h in tank.HEIGHTS:
            upright = BRepAlgoAPI_Cut(upright, box(x - 1, -3.5, shift - h - 1.2, 4, 7, 2.4)).Shape()
        base = BRepAlgoAPI_Fuse(base, upright).Shape()
    return base, 150 * 40 * 8 + 2 * 2 * (40 * 77 - 4 * 7 * 2.4)


def validate(path):
    raw = path.read_bytes()
    count = struct.unpack_from("<I", raw, 80)[0]
    if len(raw) != 84 + 50 * count:
        raise ValueError("Binary STL required")
    faces = Counter()
    volume = 0.0
    for i in range(count):
        data = struct.unpack_from("<9f", raw, 96 + i * 50)
        v = [data[j : j + 3] for j in (0, 3, 6)]
        a, b, c = np.array(v)
        if np.linalg.norm(np.cross(b - a, c - a)) <= 1.0e-10:
            raise ValueError("Degenerate triangle")
        volume += a @ np.cross(b, c) / 6
        for start, end in zip(v, v[1:] + v[:1], strict=True):
            faces[start, end] += 1
    if not all(n == 1 and faces[b, a] == 1 for (a, b), n in faces.items()):
        raise ValueError("Open or repeated edge")
    return count, volume


def run(folder):
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.StlAPI import StlAPI_Writer

    from experiments.dynamo.cad import export

    folder.mkdir(exist_ok=True, parents=True)
    obj, target = geometry()
    step = folder / "mask.step"
    volume = export(step, [obj])
    mesh = BRepMesh_IncrementalMesh(obj, 0.03, False, 0.25, False)
    mesh.Perform()
    writer = StlAPI_Writer()
    writer.ASCIIMode = False
    stl = folder / "mask.stl"
    if not writer.Write(obj, str(stl)):
        raise RuntimeError("STL export")
    triangles, total = validate(stl)
    np.testing.assert_allclose([volume, total], target, rtol=1.0e-7)
    save(
        folder / "audit.json",
        {
            "target_mm3": target,
            "step_mm3": volume,
            "stl_mm3": total,
            "triangles": triangles,
            "stl_sha": sha(stl.read_bytes()),
            "step_sha": sha(step.read_bytes()),
        },
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--folder", type=Path, default=FOLDER)
    run(cli.parse_args().folder)
