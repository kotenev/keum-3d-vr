"""Refine a continuous three-day window with no daily reset to the 900 s solution."""
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from experiments.persistent import save
from experiments.seasonal.direct import DAY
from . import ROOT
from .flip import load_state, DAYS, STEPS
from .switch import KINDS, PREVIOUS
from .ozone import history

FOLDER = ROOT/"window"


def run(task):
    kind, dt = task
    p = load_state(kind, kind, DAYS[0])
    rows = []
    for _ in range(len(DAYS)*int(DAY/dt)):
        row, _ = p.step(dt)
        rows.append(row)
    with (FOLDER/f"{kind}-{dt}.npy").open("xb") as f:
        np.save(f, rows)
    print(kind, dt, rows[-1][0], flush=True)


def report():
    reference = {k: history(PREVIOUS/"cloud"/k) for k in KINDS}
    summary = {}
    for dt in STEPS:
        obs = []
        steps = int(DAY/dt)
        for k in KINDS:
            x = np.load(FOLDER/f"{k}-{dt}.npy")
            if (not np.isfinite(x).all() or len(x) != steps*len(DAYS) or x[:,0].min() < 0
                    or (abs(x[:,17:20]).max(0) >= [1.e-8,1.e-6,1.e-8]).any()):
                raise ArithmeticError((k, dt))
            if dt == 900:
                np.testing.assert_array_equal(x[steps-1::steps], reference[k][np.array(DAYS)-1,0,:x.shape[1]])
            with np.load(ROOT/f"flip/90-{dt}-{k}-{k}.npz") as f:
                np.testing.assert_array_equal(x[int(3600/dt)-1:steps:int(3600/dt)], f["hourly"])
            obs.append(x[:,0])
        delta = (obs[0]-obs[1]).reshape(len(DAYS),steps)
        summary[str(dt)] = dict(end=delta[:,-1].tolist(), mean=delta.mean(1).tolist(),
                                hourly=delta[:,steps//24-1::steps//24].tolist(),
                                fraction_positive=(delta > 0).mean(1).tolist())
    return summary


if __name__ == "__main__":
    FOLDER.mkdir(exist_ok=False)
    with ProcessPoolExecutor(4) as pool:
        list(pool.map(run, [(k, dt) for dt in reversed(STEPS) for k in KINDS]))
    save(ROOT/"window.json", report())
