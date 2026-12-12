"""Hold the cloud adjustment interval fixed as the coupling clock is refined."""

from concurrent.futures import ProcessPoolExecutor

import numpy as np

from experiments.persistent import save
from experiments.seasonal.cloud import phases
from experiments.seasonal.model import CloudModel

from . import ROOT
from .grid import COLUMNS, KINDS, STEPS

FOLDER = ROOT / "clock"
INTERVALS = (112.5, 56.25)


class Subcycled(CloudModel):
    def phases(self, model, dt):
        if model is not self or dt % self.interval != 0:
            raise ValueError("Invalid cloud clock")
        rain = np.zeros_like(self.ground)
        for _ in range(int(dt / self.interval)):
            rain += phases(self, self.interval)
        return rain


def calculate(n, dt, interval, kind):
    p = Subcycled(kind, n=n, case="humid", workers=2, face_height=True)
    p.interval = interval
    rows = []
    for _ in range(86400 // dt):
        row, _ = p.step(dt)
        rows.append(row + [p.t.min(), p.t.max(), p.splits])
    return rows


def run(task):
    dt, interval, kind = task
    rows = calculate(4, dt, interval, kind)
    save(
        FOLDER / f"{dt}-{interval}-{kind}.json",
        {"dt": dt, "interval": interval, "kind": kind, "labels": COLUMNS, "rows": rows},
    )
    print(task, rows[-1][0], rows[-1][7], flush=True)


def report():
    from experiments.persistent import read

    from .audit import load

    result = []
    for dt in STEPS:
        for interval in INTERVALS:
            pair = []
            for kind in KINDS:
                cfg = read(f"{dt}-{interval}-{kind}.json", FOLDER)
                rows = np.array(cfg.pop("rows"))
                if (
                    cfg != {"dt": dt, "interval": interval, "kind": kind, "labels": COLUMNS}
                    or rows.shape != (86400 // dt, len(COLUMNS))
                    or not np.isfinite(rows).all()
                    or (abs(rows[:, 17:20]).max(0) >= [1e-8, 1e-6, 1e-8]).any()
                ):
                    raise ValueError((dt, interval, kind))
                if dt == 2 * interval:
                    np.testing.assert_array_equal(rows, load((4, dt, 20, 75.0, 86400), kind)[0])
                pair.append(rows[-1])
            a, b = pair
            result.append(
                {
                    "dt": dt,
                    "interval": interval,
                    "delta_DU": a[0] - b[0],
                    "precip": a[7],
                    "cloud": a[2] + a[3],
                }
            )
    return result


if __name__ == "__main__":
    with ProcessPoolExecutor(2) as pool:
        list(pool.map(run, [(dt, c, k) for c in INTERVALS for dt in STEPS for k in KINDS]))
    save(ROOT / "clock.json", report())
