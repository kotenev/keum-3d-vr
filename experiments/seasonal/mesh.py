"""Common-coastline paired cloud and grid refinements with full diurnal dynamics."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np
from experiments.diurnal.run import LABELS, DAY
from experiments.trajectory.run import archive
from experiments.persistent import save
from .model import CloudModel
from .cloud import sizes

KINDS = ("inverse", "outside")
CASES = {f"{case}{n}": dict(case=case, n=n) for case in ("humid", "full") for n in (4, 8, 12, 16)}
CASES.update(fine=dict(n=4, dt=450), finer=dict(n=4, dt=225), dense=dict(n=4, number_scale=2.),
             sparse=dict(n=4, number_scale=.5), uniform=dict(n=4, width=0.),
             transparent=dict(n=4, case="humid_clear"), broad=dict(n=4, width=.4))
EXTRA = ["liquid_weighted_radius_um", "random_overlap_fraction", "ion_splits"]


def run(task):
    root, name, kind, workers = task
    cfg = dict(case="humid", dt=900, width=.2, number_scale=1.)
    cfg.update(CASES[name])
    dt = cfg.pop("dt")
    p = CloudModel(kind, workers=workers, **cfg)
    folder = root/name/kind
    if folder.exists():
        raise FileExistsError(folder)
    history, maps = [], []
    for _ in range(int(DAY/dt)):
        row, m = p.step(dt)
        radius, _ = sizes(p)
        w = p.water[0]*p.weights[:, None]
        r = (w*radius).sum()/w.sum() if w.sum() else 0.
        # Exclude precipitating ice in otherwise clear layers from cloud amount.
        cover = 1.-(1.-p.cover).prod(1)
        history.append(row+[r, p.weights @ cover, p.splits])
        maps.append(np.vstack([m, cover]))
    folder.mkdir(parents=True, exist_ok=False)
    digest = archive(folder, "fields", history=np.asarray(history), maps=np.asarray(maps), weights=p.weights,
                     gas=p.gas, water=p.water, store=p.store, temperature=p.t, plasma=p.plasma.y)
    save(folder/"run.json", dict(**cfg, kind=kind, workers=workers, dt=dt, labels=LABELS+EXTRA,
                                initial_water=p.start_water, chemical_water=p.chemical_water, file=digest))
    print(name, kind, np.asarray(history)[-1, [0, 2, 3, 7, 10, -3, -2]], flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("--jobs", type=int, default=3)
    cli.add_argument("--workers", type=int, default=2)
    cli.add_argument("--runs", nargs="+", choices=list(CASES), default=list(CASES))
    opt = cli.parse_args()
    with ProcessPoolExecutor(opt.jobs) as pool:
        list(pool.map(run, [(opt.root, name, kind, opt.workers) for name in opt.runs for kind in KINDS]))
