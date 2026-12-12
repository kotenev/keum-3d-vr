"""One-day radiative sensitivity at fixed mesh and full chemistry cadence."""

from concurrent.futures import ProcessPoolExecutor
from functools import partial
from unittest.mock import patch

import numpy as np

from experiments.closure.balance import check
from experiments.diurnal import radiation
from experiments.persistent import save
from experiments.trajectory.run import archive

from . import ROOT, mesh

FOLDER = ROOT / "radiation"


def name(case, kind):
    return "-".join(map(str, (*case, kind)))


def run(task):
    case, kind = task
    label = name(case, kind)
    if (FOLDER / (label + ".json")).exists():
        return
    stride, ir, order = case
    p = mesh.Model(kind, 4, 20)
    p.stride = stride
    p.order = ir
    rows, maps = [], []
    # Staggered.step looks up the quadrature by module name. Each case runs
    # in an isolated process and the context restores the function on exit.
    with patch.object(radiation, "sun", partial(radiation.sun, order=order)):
        for _ in range(96):
            row, m = p.advance(900)
            rows.append(row)
            maps.append(np.stack([m[0], m[5] + m[6], m[8], p.long_toa, m[1], p.ground]))
    h = np.array(rows)
    check(h)
    digest = archive(FOLDER, label, rows=h, maps=np.array(maps), weights=p.weights)
    save(FOLDER / (label + ".json"), {"sha": digest})
    print(label, h[-1, 0], h[:, 9].mean(), flush=True)


if __name__ == "__main__":
    FOLDER.mkdir(exist_ok=True, parents=True)
    with ProcessPoolExecutor(2) as pool:
        list(pool.map(run, [(c, k) for c in mesh.SPECTRA for k in mesh.KINDS]))
