"""Common-area space-time contrasts for the mixed cloud model."""

from concurrent.futures import ProcessPoolExecutor
from itertools import pairwise

import numpy as np

from experiments.closure.balance import check, distance
from experiments.closure.balance import load as reference
from experiments.seasonal.mesh import KINDS
from experiments.trajectory.run import archive
from experiments.validation.audit import pool
from experiments.validation.vertical import refine

from . import ROOT, mixing

FOLDER = ROOT / "joint"
PATHS = {
    "joint": [(4, 20, 900), (8, 40, 450), (16, 80, 225)],
    "horizontal": [(n, 40, 450) for n in (4, 8, 16)],
    "vertical": [(8, z, 450) for z in (20, 40, 80)],
    "time": [(8, 40, dt) for dt in (900, 450, 225)],
}
CASES = sorted(set().union(*PATHS.values()))


def key(case, kind):
    return "-".join(map(str, (*case, kind)))


def run(task):
    (n, z, dt), kind = task
    p = mixing.Mixed(kind, n=n, workers=2, case="humid", face_height=True)
    if z != 20:
        refine(p, z)
    p.wind_dt = dt / 12
    rows, maps = [], []
    for i in range(10800 // dt):
        row, m = p.step(dt)
        rows.append(row + [p.t.min(), p.t.max(), p.weights @ p.long_toa])
        if (i + 1) * dt % 900 == 0:
            maps.append(np.stack([m[0], m[5] + m[6], m[8], p.long_toa]))
    name = key((n, z, dt), kind)
    archive(FOLDER, name, rows=rows, maps=maps, weights=p.weights)
    print(name, rows[-1][7], np.mean(np.asarray(rows)[:, 9]), flush=True)


def load(case, k):
    n, z, dt = case
    with np.load(FOLDER / (key(case, k) + ".npz")) as f:
        h, m, w = [f[v] for v in ("rows", "maps", "weights")]
    if h.shape != (10800 // dt, 24) or m.shape != (12, 4, 2 * n * n) or not np.isfinite(m).all():
        raise ValueError(case)
    check(h)
    np.testing.assert_allclose(
        w, np.repeat(np.diff(np.sin(np.linspace(-np.pi / 2, np.pi / 2, n + 1))) / (4 * n), 2 * n)
    )
    r = h[900 // dt - 1 :: 900 // dt]
    np.testing.assert_allclose(
        m @ w, np.stack((r[:, 0], r[:, 2:4].sum(1), r[:, 9], r[:, -1]), 1), rtol=1e-12, atol=1e-11
    )
    row = {
        "kind": k,
        "n": n,
        "z": z,
        "dt": dt,
        "hours": 3,
        "ozone": h[-1, 0],
        "precip": h[-1, 7],
        "cloud": h[-1, 2:4].sum(),
        "toa": h[:, 9].mean(),
        "lw": h[:, -1].mean(),
        "sw": (h[:, 9] - h[:, -1]).mean(),
        "heat": abs(h[:, 18]).max(),
        "water": abs(h[:, 17]).max(),
        "atoms": abs(h[:, 19]).max(),
    }
    maps, weights = pool(m, w, n)
    return row, maps, weights


def report():
    results = {}
    for k in KINDS:
        grid = {case: load(case, k) for case in CASES}
        results[k] = {
            name: [distance(grid[a], grid[b]) for a, b in pairwise(cases)]
            for name, cases in PATHS.items()
        }
        old = [reference((*c, 3), k) for c in PATHS["joint"]]
        results[k]["original"] = [distance(a, b) for a, b in pairwise(old)]
        results[k]["runs"] = [v[0] for v in grid.values()]
    return results


if __name__ == "__main__":
    FOLDER.mkdir(exist_ok=False)
    with ProcessPoolExecutor(2) as pool:
        list(pool.map(run, [(c, k) for c in CASES for k in KINDS]))
