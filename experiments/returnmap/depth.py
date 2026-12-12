"""Double vertical resolution at fixed horizontal mesh and time step."""

from concurrent.futures import ProcessPoolExecutor
from itertools import pairwise

import numpy as np

from experiments.discrimination.solar import as_csv
from experiments.equilibrium import mesh
from experiments.persistent import save

from . import ASSETS, ROOT, mature, spatial

CSV = ASSETS / "returnmap-depth.csv"
LEVELS = (60, 120, 240)
N = 16
STEP = 150


def report():
    rows = []
    for kind in mesh.KINDS:
        v = {z: mature.load((N, z, STEP), kind)[0] for z in LEVELS}
        for z, t in [*pairwise(LEVELS), (60, 240)]:
            data = np.array([spatial.intersect(a, b, N, N) for a, b in zip(v[z], v[t], strict=True)])
            for j in (4, 8, 12):
                m = data[:j].mean(0)
                rows.append(
                    {
                        "kind": kind,
                        "z": z,
                        "fine_z": t,
                        "hours": j // 4,
                        "liquid": m[0],
                        "ice": m[1],
                        "rain": m[2],
                        "cover": m[3],
                        "cloud": m[4],
                        "column": m[5],
                        "parent": m[7],
                        "relative": m[4] / m[8],
                    }
                )
    return rows, as_csv(rows)


if __name__ == "__main__":
    with ProcessPoolExecutor(4) as pool:
        list(pool.map(mature.run, [((N, z, STEP), k) for z in reversed(LEVELS) for k in mesh.KINDS]))
    data, csv = report()
    with CSV.open("x") as f:
        f.write(csv)
    save(ROOT / "depth.json", data)
