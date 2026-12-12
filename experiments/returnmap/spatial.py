"""Measure native cloud discrepancies before averaging any coordinates away."""

from itertools import pairwise
from math import lcm

import numpy as np

from experiments.discrimination.solar import as_csv
from experiments.equilibrium.refinement import area
from experiments.persistent import save

from . import ASSETS, ROOT, fields, mature

CSV = ASSETS / "returnmap-clouds.csv"


def intersect(a, b, na, nb):
    # All grids have the same edges of the original 20 layers. Each original
    # cell is subdivided uniformly, even where its thickness differs from its neighbours.
    n = lcm(na, nb)
    z = lcm(a.shape[-1], b.shape[-1])
    w = area(n)

    def refine(v, n0):
        ratio = z // v.shape[-1]
        r = n // n0
        # Work with integrated mass (kg/m²) or coverage weighted by dz / 15 km.
        x = v.reshape(4, n0, 2 * n0, -1).repeat(r, 1).repeat(r, 2).repeat(ratio, 3).reshape(4, -1, z)
        x[:3] /= ratio
        x[3] /= 3 * z // 10
        x[3, :, 3 * z // 10 :] = 0
        return x

    v = refine(a, na)
    u = refine(b, nb)
    d = v - u
    phases = abs(d).sum(2) @ w
    water = d[0] + d[1]
    absolute = abs(water).sum(1) @ w
    column = abs(water.sum(1)) @ w
    pooled = abs(w @ water.sum(1))
    finer = (u[0] + u[1]).sum(1) @ w
    # Average within the *original* 4x8x20 boxes before taking absolute values.
    parent = (water * w[:, None]).reshape(4, n // 4, 8, n // 4, 20, z // 20).sum((1, 3, 5))
    coarse = abs(parent).sum()
    if not (
        pooled <= column + 1.0e-12
        and max(coarse, column) <= absolute + 1.0e-12
        and absolute <= sum(phases[:2]) + 1.0e-12
    ):
        raise ArithmeticError("Area or phase cancellation")
    return [*phases, absolute, column, pooled, coarse, finer]


def report():
    rows = []
    for run in ("pulse", "mature"):
        for k in fields.mesh.KINDS:
            data = {
                c: (fields.load(c, k) if run == "pulse" else mature.load(c, k)[0]) for c in fields.CASES
            }
            for start, end in [
                *pairwise(fields.CASES),
                *((c, fields.CASES[-1]) for c in fields.CASES[:-2]),
            ]:
                values = np.array(
                    [
                        intersect(a, b, start[0], end[0])
                        for a, b in zip(data[start], data[end], strict=True)
                    ]
                )
                for count in (4, 8, 12):
                    v = values[:count].mean(0)
                    if v[8] <= 0:
                        raise ValueError("No reference condensate")
                    rows.append(
                        {
                            "kind": k,
                            "initial": run,
                            "hours": count // 4,
                            "n": start[0],
                            "fine_n": end[0],
                            "liquid": v[0],
                            "ice": v[1],
                            "rain": v[2],
                            "cover": v[3],
                            "condensate": v[4],
                            "column": v[5],
                            "global_mean": v[6],
                            "parent": v[7],
                            "reference": v[8],
                            "relative": v[4] / v[8],
                            "peak": values[:count, 4].max(),
                        }
                    )
    return rows, as_csv(rows)


if __name__ == "__main__":
    rows, data = report()
    with CSV.open("x") as f:
        f.write(data)
    save(ROOT / "spatial.json", rows)
    for r in rows:
        if r["hours"] == 3 and r["kind"] == "inverse":
            print(
                r["initial"],
                r["n"],
                r["fine_n"],
                *[round(r[k], 6) for k in ("condensate", "column", "parent", "relative", "cover")],
            )
