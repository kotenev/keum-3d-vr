"""Estimate Cauchy differences of paired fields on a fixed common space-time grid."""

from itertools import pairwise, product
from pathlib import Path

import numpy as np

from experiments.discrimination.solar import as_csv
from experiments.persistent import read, save, sha
from experiments.seasonal import ROOT as PREVIOUS

from . import ROOT, diagonal
from .grid import COLUMNS, GRIDS, KINDS, STEPS, name

CSV = Path("mkdocs/assets/validation-2026-12-12.csv")
DAY = 86400
CASES = [(n, t, z, 75.0, DAY) for n, t, z in product(GRIDS, STEPS, (20, 40, 80)) if n <= 8 or z == 20]


def pool(values, w, n):
    def reduce(x):
        return x.reshape(*x.shape[:-1], 4, n // 4, 8, n // 4).sum((-3, -1)).reshape(*x.shape[:-1], 32)

    return reduce(values * w) / reduce(w), reduce(w)


def load(case, kind):
    n, dt, z, wind, seconds = case
    folder = ROOT / "grid" / name(*case) / kind
    cfg = read("run.json", folder)
    path = folder / "fields.npz"
    if cfg != {
        "n": n,
        "dt": dt,
        "layers": z,
        "wind": wind,
        "seconds": seconds,
        "kind": kind,
        "labels": COLUMNS,
        "checksum": sha(path.read_bytes()),
    }:
        raise ValueError(folder)
    with np.load(path) as a:
        h, m, p, w, edges = [a[k] for k in ("history", "maps", "profiles", "weights", "edges")]
    if (
        h.shape != (seconds // dt, len(COLUMNS))
        or m.shape != (seconds // 900, 10, 2 * n * n)
        or w.shape != (2 * n * n,)
        or edges.shape != (z + 1,)
        or p.shape != (len(m) + 1, z)
        or not all(np.isfinite(v).all() for v in (h, m, p, w, edges))
        or p.min() < 0
        or w.min() <= 0
        or h[:, 11].max() >= 0.9
        or h[:, 21].min() < 160
        or h[:, 22].max() > 355
        or (abs(h[:, 17:20]).max(0) >= [1e-8, 1e-6, 1e-8]).any()
    ):
        raise ArithmeticError(folder)
    base = np.r_[np.arange(0.0, 41000.0, 2500.0), 50000.0, 60000.0, 80000.0, 100000.0]
    np.testing.assert_allclose(edges, np.interp(np.linspace(0, 20, z + 1), np.arange(21), base))
    expected = 0.5 * np.diff(np.sin(np.linspace(-np.pi / 2, np.pi / 2, n + 1))) / (2 * n)
    np.testing.assert_allclose(w, np.repeat(expected, 2 * n), rtol=1e-13)
    # Verify both independent reductions at every common clock tick.
    clock = h[900 // dt - 1 :: 900 // dt]
    np.testing.assert_allclose(m[:, 0] @ w, clock[:, 0], rtol=1e-12)
    np.testing.assert_allclose(m[:, 9] @ w, clock[:, 2:4].sum(1), atol=1e-12)
    np.testing.assert_allclose(p[1:].sum(1), clock[:, 0], rtol=1e-12)
    if dt == 900 and z == 20 and seconds == DAY:
        previous = read(f"{n}-{kind}.json", PREVIOUS / "faces")
        np.testing.assert_array_equal(h, previous["rows"])
    maps, weights = pool(m, w, n)
    return h, maps, p.reshape(len(p), 20, z // 20).sum(2), weights


def pair(case):
    (a, x, p, w), (b, y, q, v) = [load(case, k) for k in KINDS]
    np.testing.assert_array_equal(w, v)
    np.testing.assert_array_equal(p[0], q[0])
    delta = (a - b)[:, 0]
    h = np.concatenate((a, b))
    n, t, z, wind, seconds = case
    row = {
        "n": n,
        "dt": t,
        "layers": z,
        "wind": wind,
        "hours": seconds // 3600,
        "initial_DU": p[0].sum(),
        "inverse_DU": a[-1, 0],
        "outside_DU": b[-1, 0],
        "end_DU": delta[-1],
        "mean_DU": delta.mean(),
        "precip": a[-1, 7],
        "cloud": a[-1, 2:4].sum(),
        "toa": a[:, 9].mean(),
        "cfl": h[:, 11].max(),
        "low": h[:, 21].min(),
        "high": h[:, 22].max(),
        "splits": int(h[:, -1].sum()),
        "water": abs(h[:, 17]).max(),
        "heat": abs(h[:, 18]).max(),
        "atoms": abs(h[:, 19]).max(),
    }
    return row, (x[:, 0] - y[:, 0], x[:, 9], p[1:] - q[1:], w)


def distance(left, right):
    a, (x, c, p, w) = left
    b, (y, d, q, v) = right
    np.testing.assert_allclose(w, v)
    if a["hours"] != b["hours"]:
        raise ValueError("Incompatible windows")
    return {
        "column_DU": abs(a["end_DU"] - b["end_DU"]),
        "area_time_DU": (abs(x - y) @ w).mean(),
        "layers_time_DU": abs(p - q).sum(1).mean(),
        "clouds_time": (abs(c - d) @ w).mean(),
        "precip": abs(a["precip"] - b["precip"]),
        "absolute_DU": abs(a["inverse_DU"] - b["inverse_DU"]),
        "toa": abs(a["toa"] - b["toa"]),
    }


def report():
    runs = {c: pair(c) for c in CASES + diagonal.CASES}
    rows = [r for r, _ in runs.values()]
    np.testing.assert_allclose([r["initial_DU"] for r in rows], rows[0]["initial_DU"], rtol=1e-13)
    metrics = {}

    def compare(key, cases):
        metrics[key] = [distance(runs[a], runs[b]) for a, b in pairwise(cases)]

    compare("joint", diagonal.CASES)

    def full(n, t, z):
        return n, t, z, 75.0, DAY

    for t in STEPS:
        compare(f"horizontal-{t}", [full(n, t, 20) for n in GRIDS])
        for n in (4, 8):
            compare(f"vertical-{n}-{t}", [full(n, t, z) for z in (20, 40, 80)])
    for n, z in sorted({(x[0], x[2]) for x in CASES}):
        compare(f"time-{n}-{z}", [full(n, t, z) for t in STEPS])
    # Difference of differences. Report the mixed increment separately from
    # one-axis differences so cancellation cannot masquerade as convergence.
    mixed = {}
    for z in (20, 40, 80):
        for t in (900, 450):

            def delta(n, step, z=z):
                return runs[full(n, step, z)][0]["end_DU"]

            mixed[f"{z}-{t}"] = (delta(8, t // 2) - delta(8, t)) - (delta(4, t // 2) - delta(4, t))
    return {"rows": rows, "metrics": metrics, "mixed_DU": mixed}, as_csv(rows)


if __name__ == "__main__":
    result, text = report()
    save(ROOT / "resolution.json", result)
    with CSV.open("x") as f:
        f.write(text)
