"""Paired horizontal, vertical and time refinements of the face-flux model."""

import argparse
from concurrent.futures import ProcessPoolExecutor

import numpy as np

from experiments.diurnal.run import DU, LABELS
from experiments.persistent import save
from experiments.seasonal.mesh import KINDS
from experiments.seasonal.model import CloudModel
from experiments.trajectory.run import archive

from . import ROOT

COLUMNS = LABELS + ["low_K", "high_K", "ion_splits"]
GRIDS = (4, 8, 12, 16)
STEPS = (900, 450, 225)


def name(n, dt, layers=20, wind=75.0, seconds=86400):
    return f"n{n}-s{dt}-z{layers}-w{wind:g}-t{seconds}"


def run(task):
    n, dt, layers, wind, seconds, kind = task
    key = name(*task[:-1])
    folder = ROOT / "grid" / key / kind
    if folder.exists():
        raise FileExistsError(folder)
    p = CloudModel(kind, n=n, face_height=True, workers=2, case="humid")
    if layers != 20:
        from .vertical import refine

        refine(p, layers)
    p.wind_dt = wind
    if seconds % dt or dt % wind:
        raise ValueError("Incommensurate clocks")
    rows, fields, profiles = [], [], []

    def sample():
        profiles.append(p.weights @ (p.gas[..., 5] * p.dz / DU))

    sample()
    for i in range(seconds // dt):
        row, m = p.step(dt)
        rows.append(row + [p.t.min(), p.t.max(), p.splits])
        if (i + 1) * dt % 900 == 0:
            sample()
            fields.append(np.vstack([m, p.water[:2].sum((0, 2))]))
        if (i + 1) * dt % 21600 == 0:
            print(key, kind, i + 1, row[0], row[7], flush=True)
    folder.mkdir(parents=True, exist_ok=False)
    checksum = archive(
        folder,
        "fields",
        history=np.asarray(rows),
        maps=np.asarray(fields),
        profiles=np.stack(profiles),
        weights=p.weights,
        edges=p.z,
    )
    save(
        folder / "run.json",
        {
            "n": n,
            "dt": dt,
            "layers": layers,
            "wind": wind,
            "seconds": seconds,
            "kind": kind,
            "labels": COLUMNS,
            "checksum": checksum,
        },
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--grids", nargs="+", type=int, default=list(reversed(GRIDS)))
    cli.add_argument("--steps", nargs="+", type=int, default=[225, 450])
    cli.add_argument("--layers", nargs="+", type=int, default=[20])
    cli.add_argument("--wind", type=float, default=75.0)
    cli.add_argument("--hours", type=int, default=24)
    cli.add_argument("--jobs", type=int, default=4)
    cfg = cli.parse_args()
    tasks = [
        (n, t, z, cfg.wind, 3600 * cfg.hours, k)
        for t in cfg.steps
        for n in cfg.grids
        for z in cfg.layers
        for k in KINDS
    ]
    with ProcessPoolExecutor(cfg.jobs) as pool:
        list(pool.map(run, tasks))
