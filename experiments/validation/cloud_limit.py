"""Refine the cloud substep and transfer a common interval to the 16 x 32 grid."""

from concurrent.futures import ProcessPoolExecutor

import numpy as np

from experiments.persistent import read, save

from . import ROOT
from .audit import pair
from .cloud_clock import calculate
from .grid import COLUMNS, KINDS

CASES = ((16, 450, 112.5), (4, 225, 28.125), (4, 225, 14.0625))
FOLDER = ROOT / "cloud_limit"


def run(task):
    n, dt, interval, kind = task
    h = calculate(*task)
    save(
        FOLDER / f"{n}-{dt}-{interval}-{kind}.json",
        {"n": n, "dt": dt, "interval": interval, "kind": kind, "labels": COLUMNS, "rows": h},
    )
    print(task, h[-1][0], h[-1][7], flush=True)


def report():
    result = []
    for n, dt, interval in CASES:
        y = []
        for kind in KINDS:
            r = read(f"{n}-{dt}-{interval}-{kind}.json", FOLDER)
            h = np.array(r.pop("rows"))
            if (
                r != {"n": n, "dt": dt, "interval": interval, "kind": kind, "labels": COLUMNS}
                or h.shape != (86400 // dt, len(COLUMNS))
                or not np.isfinite(h).all()
                or (abs(h[:, 17:20]).max(0) >= [1e-8, 1e-6, 1e-8]).any()
            ):
                raise ValueError((n, dt, interval, kind))
            y.append(h[-1])
        a, b = y
        result.append(
            {
                "n": n,
                "dt": dt,
                "interval": interval,
                "delta_DU": a[0] - b[0],
                "precip": a[7],
                "cloud": a[2] + a[3],
            }
        )
    baseline = [pair((16, dt, 20, 75.0, 86400))[0] for dt in (450, 225)]
    return {
        "cases": result,
        "old_gap": abs(baseline[0]["precip"] - baseline[1]["precip"]),
        "matched_gap": abs(result[0]["precip"] - baseline[1]["precip"]),
    }


if __name__ == "__main__":
    with ProcessPoolExecutor(2) as pool:
        list(pool.map(run, [(*c, k) for c in CASES for k in KINDS]))
    save(ROOT / "cloud_limit.json", report())
