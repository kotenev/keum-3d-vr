"""Continue the fully limited branch for the remainder of its fourth year."""

from concurrent.futures import ProcessPoolExecutor
from time import monotonic

import numpy as np

from experiments.contrast import run
from experiments.persistent import read, save, sha
from experiments.seasonal.direct import pack, restore
from experiments.stability import year
from experiments.trajectory.run import archive

from . import ROOT

START = 1186
ENDS = (*range(1190, 1460, 15), 1460)
FOLDER = ROOT / "annual"


def restart(p, folder, name, day):
    path = folder / (name + ".npz")
    if sha(path.read_bytes()) != read(name + ".json", folder)["sha"]:
        raise ValueError(path)
    with np.load(path) as a:
        p.bound[:] = a["bound"]
        restore(p, a)
    if p.time != 86400 * day:
        raise ValueError(day)


def initial(kind):
    p = run.initial(kind, "full")
    restart(p, run.FOLDER / "full" / kind, "91", START)
    return p


def integrate(kind):
    p = initial(kind)
    folder = FOLDER / kind
    folder.mkdir(exist_ok=True, parents=True)
    start = START
    for end in ENDS:
        if (folder / f"{end}.json").exists():
            restart(p, folder, str(end), end)
        else:
            calls = p.grid.calls
            now = monotonic()
            h, terms, loss, profiles = map(np.array, zip(*(year.day(p) for _ in range(end - start))))
            if p.grid.calls - calls != 96 * 12 * (end - start):
                raise ValueError("Missing transport")
            digest = archive(
                folder,
                str(end),
                summary=h,
                terms=terms,
                loss=loss,
                profile=profiles,
                bound=p.bound,
                **pack(p),
            )
            save(folder / f"{end}.json", {"sha": digest, "first": start + 1, "last": end})
            print(kind, end, round((monotonic() - now) / (end - start), 3), h[-1, 0, 0], flush=True)
        start = end


if __name__ == "__main__":
    with ProcessPoolExecutor(2) as pool:
        list(pool.map(integrate, run.KINDS))
