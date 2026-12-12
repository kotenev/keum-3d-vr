"""Repeat the joint grid ladder, retaining every native cell and condensed phase."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from time import monotonic
from unittest.mock import patch

import numpy as np

from experiments.bench import clouds
from experiments.closure.balance import check
from experiments.equilibrium import mesh, refinement
from experiments.persistent import read, save, sha
from experiments.trajectory.run import archive

from . import ROOT

CASES = (*mesh.PATHS["joint"], mesh.FINE)
FOLDER = ROOT / "joint"
HOURS = 3


def reference(case, kind):
    with patch.object(mesh, "FOLDER", clouds.FOLDER):
        return refinement.load(case, kind, HOURS)


def check_fields(v, rows, case, kind):
    n, z, dt = case
    ref = reference(case, kind)
    check(rows)
    np.testing.assert_array_equal(rows, ref["h"])
    if (
        v.shape != (HOURS * 4, 4, 2 * n * n, z)
        or v.min() < 0
        or v[:, 3].max() > 1
        or not np.isfinite(v).all()
    ):
        raise ValueError("Invalid native fields")
    np.testing.assert_allclose(
        v[:, :3].sum(3) @ ref["w"], rows[900 // dt - 1 :: 900 // dt, 2:5], atol=2.0e-12, rtol=1.0e-12
    )
    np.testing.assert_allclose(v[:, :2].sum(3).sum(1), ref["m"][:, 1], atol=2.0e-12, rtol=1.0e-12)


def load(case, kind):
    name = mesh.key(case, kind, HOURS)
    path = FOLDER / (name + ".npz")
    if sha(path.read_bytes()) != read(name + ".json", FOLDER)["sha"]:
        raise ValueError(path)
    with np.load(path) as a:
        v, rows = a["phases"], a["rows"]
    check_fields(v, rows, case, kind)
    return v


def run(task):
    case, kind = task
    name = mesh.key(case, kind, HOURS)
    if (FOLDER / (name + ".json")).exists():
        load(case, kind)
        return
    n, z, dt = case
    t = monotonic()
    p = mesh.Model(kind, n, z)
    rows = []
    values = []
    with patch.object(clouds.cloud, "equilibrium", clouds.partition):
        for i in range(HOURS * 3600 // dt):
            row, _ = p.advance(dt)
            rows.append(row)
            if (i + 1) * dt % 900 == 0:
                values.append(np.concatenate([p.water, p.cover[None, :, :]]))
    v, h = np.array(values), np.array(rows)
    check_fields(v, h, case, kind)
    digest = archive(FOLDER, name, phases=v, rows=h)
    save(FOLDER / (name + ".json"), {"sha": digest})
    print(name, round(monotonic() - t, 2), flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--jobs", type=int, default=3)
    args = cli.parse_args()
    FOLDER.mkdir(exist_ok=True, parents=True)
    with ProcessPoolExecutor(args.jobs) as pool:
        list(pool.map(run, [(c, k) for c in reversed(CASES) for k in mesh.KINDS]))
