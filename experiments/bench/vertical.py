"""Full 3-D water phases on a common fine mesh, retaining vertical structure."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from itertools import pairwise
from unittest.mock import patch

import numpy as np

from experiments.closure.balance import check
from experiments.discrimination.solar import as_csv
from experiments.equilibrium import mesh, refinement
from experiments.persistent import read, save, sha
from experiments.trajectory.run import archive

from . import ROOT, clouds
from .sun import ASSETS

FOLDER = ROOT / "vertical"
LAYERS = (20, 40, 80, 120, 240)
CSV = ASSETS / "bench-vertical.csv"
FIELDS = ("liquid", "ice", "rain", "cover")
DT = 450


def run(task):
    k, z = task
    name = f"{k}-{z}"
    if (FOLDER / (name + ".json")).exists():
        return
    p = mesh.Model(k, 4, z)
    rows = []
    values = []
    with patch.object(clouds.cloud, "equilibrium", clouds.partition):
        for i in range(86400 // DT):
            row, m = p.advance(DT)
            rows.append(row)
            if i % 2 == 1:
                np.testing.assert_allclose(p.water.sum(2), m[5:8], atol=1.0e-12)
                values.append(np.concatenate([p.water, p.cover[None, :, :]]))
    check(np.array(rows))
    digest = archive(FOLDER, name, rows=np.array(rows), fields=np.array(values), weights=p.weights)
    save(FOLDER / (name + ".json"), {"sha": digest})
    print(name, row[0], flush=True)


def load(k, z):
    name = f"{k}-{z}"
    path = FOLDER / (name + ".npz")
    if sha(path.read_bytes()) != read(name + ".json", FOLDER)["sha"]:
        raise ValueError(name)
    with np.load(path) as a:
        h, v, w = [a[q] for q in ("rows", "fields", "weights")]
    check(h)
    np.testing.assert_allclose(w, refinement.area(4))
    if v.shape != (96, 4, 32, z) or not np.isfinite(v).all() or v.min() < 0 or v[:, 3].max() > 1:
        raise ValueError("Invalid 3D field")
    np.testing.assert_allclose(v[:, :3].sum(3) @ w, h[1::2, 2:5], atol=1.0e-12)
    factor = max(LAYERS) // z
    # Uniform water density per metre in each native cell. Use the same
    # height measure for cover, normalized over the 15 km column.
    res = np.repeat(v, factor, axis=3)
    res[:, :3] /= factor
    res[:, 3, 3 * max(LAYERS) // 10 :] = 0.0
    res[:, 3] /= 3 * max(LAYERS) // 10
    return res


def report():
    rows = []
    w = refinement.area(4)
    for k in mesh.KINDS:
        grid = {z: load(k, z) for z in LAYERS}
        for z1, z2 in [*pairwise(LAYERS), *((v, max(LAYERS)) for v in LAYERS[:-2])]:
            delta = grid[z1] - grid[z2]
            for hours in mesh.HOURS:
                d = delta[: 4 * hours]
                full = (abs(d).sum(3) @ w).mean(0)
                column = (abs(d.sum(3)) @ w).mean(0)
                if (column > full + 1.0e-13).any():
                    raise ArithmeticError("Projection failed")
                row = {"kind": k, "hours": hours, "start": z1, "end": z2}
                for j, name in enumerate(FIELDS):
                    row[name + "_3d"] = full[j]
                    row[name + "_column"] = column[j]
                row["condensate_3d"] = (abs(d[:, 0] + d[:, 1]).sum(2) @ w).mean()
                row["condensate_column"] = (abs((d[:, 0] + d[:, 1]).sum(2)) @ w).mean()
                rows.append(row)
    return rows, as_csv(rows)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--jobs", type=int, default=2)
    args = cli.parse_args()
    FOLDER.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(args.jobs) as pool:
        list(pool.map(run, [(k, z) for z in reversed(LAYERS) for k in mesh.KINDS]))
    result, csv = report()
    with CSV.open("x") as f:
        f.write(csv)
