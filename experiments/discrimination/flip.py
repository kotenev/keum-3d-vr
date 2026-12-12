"""One-day counterfactuals around the first observed daily sign reversal."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np
from experiments.persistent import save, sha, read
from experiments.seasonal.direct import restore, DAY
from experiments.seasonal.model import CloudModel
from . import ROOT
from .switch import KINDS, field, PREVIOUS
from .ozone import history, split, BANDS

DAYS = (90, 91, 92)
STEPS = (900, 450, 225)


def load_state(state, kind, day):
    folder = ROOT/"reversal"/state
    info = read("run.json", folder)
    path = folder/f"{day-1}.npz"
    if sha(path.read_bytes()) != info["files"][str(day-1)]:
        raise ValueError("Invalid reversal input")
    p = CloudModel(kind, workers=2)
    with np.load(path) as a:
        restore(p, a)
    if p.time != (day-1)*DAY:
        raise ValueError("Incorrect clock")
    return p


def run(task):
    root, day, dt, state, kind = task
    p = load_state(state, kind, day)
    profiles = [p.weights @ field(p)]
    hourly, errors = [], []
    for i in range(int(DAY/dt)):
        row, _ = p.step(dt)
        profiles.append(p.weights @ field(p))
        errors.append(row[17:20])
        if (i+1)*dt % 3600 == 0:
            hourly.append(row)
    path = root/f"{day}-{dt}-{state}-{kind}.npz"
    with path.open("xb") as f:
        np.savez_compressed(f, profiles=profiles, hourly=hourly, errors=errors, edges=p.z)
    print(path, sum(profiles[-1]), flush=True)


def report():
    reference = {k: history(PREVIOUS/"cloud"/k) for k in KINDS}
    series = {}
    for day in DAYS:
        for dt in STEPS:
            profiles = []
            for state in KINDS:
                for kind in KINDS:
                    with np.load(ROOT/f"flip/{day}-{dt}-{state}-{kind}.npz") as f:
                        x, hourly, errors, edges = [f[k] for k in ("profiles", "hourly", "errors", "edges")]
                    if (not all(np.isfinite(a).all() for a in (x, hourly, errors))
                            or x.shape != (int(DAY/dt)+1,20) or x.min() < 0
                            or (abs(errors).max(0) >= [1.e-8,1.e-6,1.e-8]).any()):
                        raise ArithmeticError((day, dt, state, kind))
                    np.testing.assert_allclose(x[0].sum(), reference[state][day-2,0,0], rtol=1.e-13)
                    np.testing.assert_allclose(x[int(3600/dt)::int(3600/dt)].sum(1), hourly[:, 0], rtol=1.e-13)
                    if state == kind and dt == 900:
                        np.testing.assert_array_equal(hourly[-1], reference[kind][day-1,0,:len(hourly[-1])])
                    profiles.append(x)
            profiles = np.stack(profiles)
            values = profiles.sum(-1)
            effects = split(*values)
            start = effects["total"][0]
            series[f"{day}-{dt}"] = dict(start=start, change=effects["total"][-1]-start,
                inherited_change=effects["state"][-1]-start,
                end={k: v[-1] for k,v in effects.items()},
                mean={k: v[1:].mean() for k,v in effects.items()},
                hourly={k: v[::int(3600/dt)].tolist() for k,v in effects.items()},
                layer_change=(profiles[0,-1]-profiles[3,-1]-profiles[0,0]+profiles[3,0]).tolist(),
                bands=[split(*profiles[:, -1, (edges[:-1]>=lo) & (edges[1:]<=hi)].sum(-1)) for lo,hi in BANDS])
    return series


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--jobs", type=int, default=4)
    opt = cli.parse_args()
    folder = ROOT/"flip"
    folder.mkdir(parents=True, exist_ok=False)
    with ProcessPoolExecutor(opt.jobs) as pool:
        list(pool.map(run, [(folder,d,t,s,k) for d in DAYS for t in STEPS for s in KINDS for k in KINDS]))
    save(ROOT/"flip.json", report())
