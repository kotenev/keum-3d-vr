"""Recompute the next complete model day independently from a saved live checkpoint."""
import argparse
from pathlib import Path
import numpy as np
from experiments.persistent import read, save, sha
from .direct import resume, pack, DAY
from . import ROOT


def repeat(folder, live=None):
    cfg = read("config.json", folder)
    if live and cfg != read("config.json", live):
        raise ValueError("Incompatible reference")
    p, count, h = resume(folder, cfg)
    dt = cfg["dt"]
    steps = int(DAY/dt)
    rows = []
    for _ in range(steps):
        row, _ = p.step(dt)
        rows.append(row+[p.t.min(), p.t.max()])
    values = np.asarray(rows)
    summary = np.stack((values[-1], np.average(values, axis=0, weights=np.full(steps, dt)),
                        values.min(0), values.max(0)))
    if live:
        _, _, ref = resume(live, cfg)
        if len(ref) <= len(h):
            raise ValueError("Reference day still in progress")
        np.testing.assert_array_equal(ref[len(h)], summary)
    return dict(first_step=count+1, last_step=count+steps, day=len(h)+1, daily=summary.tolist(),
                hashes={k: sha(np.ascontiguousarray(v).tobytes()) for k, v in pack(p).items()})


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("reference", type=Path)
    opt = cli.parse_args()
    save(ROOT/"replay.json", {k: repeat(ROOT/"cloud"/k, opt.reference/k) for k in ("inverse", "outside")})
