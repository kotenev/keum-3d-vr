"""Reproduce the earliest sign change from the original initialization."""
import argparse
from pathlib import Path
import numpy as np
from experiments.seasonal.model import CloudModel
from experiments.seasonal.direct import pack, resume, FIELDS
from experiments.trajectory.run import archive
from experiments.persistent import read, save
from .switch import KINDS, PREVIOUS
from . import ROOT


def reproduce(kind, folder):
    folders = [PREVIOUS/"cloud"/k for k in KINDS]
    a, b = [np.array(resume(d, read("config.json", d))[2]) for d in folders]
    delta = (a-b)[:, 0, 0]
    day = int(np.flatnonzero(delta[1:]*delta[:-1] < 0)[0])+2
    reference = a if kind == "inverse" else b
    p = CloudModel(kind, workers=2)
    folder.mkdir(parents=True, exist_ok=False)
    hashes = {}
    for d in range(1, day+2):
        history = []
        for _ in range(96):
            row, _ = p.step(900)
            history.append(row+[p.t.min(), p.t.max()])
        rows = np.asarray(history)
        daily = np.stack((rows[-1], np.average(rows, axis=0, weights=np.full(96,900.)), rows.min(0), rows.max(0)))
        np.testing.assert_array_equal(daily, reference[d-1])
        if d >= day-2:
            hashes[str(d)] = archive(folder, str(d), **pack(p))
        if d % 10 == 0 or d >= day-2:
            print(kind, d, row[0], flush=True)
    save(folder/"run.json", dict(first_flip=day, replayed=day+1, fields=FIELDS, files=hashes))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("kind", choices=KINDS)
    cli.add_argument("--root", type=Path, default=ROOT/"reversal")
    opt = cli.parse_args()
    reproduce(opt.kind, opt.root/opt.kind)
