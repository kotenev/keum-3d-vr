"""Continue both atmospheric branches without resetting their dynamical state."""

from concurrent.futures import ProcessPoolExecutor
from time import monotonic

import numpy as np

from experiments.equilibrium import annual
from experiments.persistent import save
from experiments.seasonal.direct import pack
from experiments.seasonal.mesh import KINDS
from experiments.stability import year
from experiments.trajectory.run import archive

from . import ROOT

START = 1460
ENDS = (*range(1470, 1825, 15), 1825)
FOLDER = ROOT / "fifth"


def initial(kind):
    p = annual.run.initial(kind, "full")
    annual.restart(p, annual.FOLDER / kind, str(START), START)
    return p


def integrate(kind):
    p = initial(kind)
    folder = FOLDER / kind
    folder.mkdir(exist_ok=True, parents=True)
    start = START
    for end in ENDS:
        if (folder / f"{end}.json").exists():
            annual.restart(p, folder, str(end), end)
        else:
            calls = p.grid.calls
            now = monotonic()
            h, terms, sink, profiles = map(np.array, zip(*(year.day(p) for _ in range(end - start))))
            if p.grid.calls - calls != 96 * 12 * (end - start):
                raise ValueError("Missing transport")
            digest = archive(
                folder,
                str(end),
                summary=h,
                terms=terms,
                loss=sink,
                profile=profiles,
                bound=p.bound,
                **pack(p),
            )
            save(folder / f"{end}.json", {"sha": digest, "first": start + 1, "last": end})
            print(kind, end, round((monotonic() - now) / (end - start), 3), h[-1, 0, 0], flush=True)
        start = end


if __name__ == "__main__":
    with ProcessPoolExecutor(2) as pool:
        list(pool.map(integrate, KINDS))
