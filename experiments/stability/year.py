"""Continue the deposited atmosphere through the third 365-day window."""

import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np

from experiments.closure import fast, surface
from experiments.closure.balance import check
from experiments.persistent import read, save, sha
from experiments.seasonal.direct import pack, restore
from experiments.seasonal.mesh import KINDS
from experiments.trajectory.run import archive

from . import ROOT

FOLDER = ROOT / "year"
TARGETS = (858, 986, 1095)
ENDS = sorted(set(range(837, 1095, 16)) | set(TARGETS))


class Branch(surface.Uptake):
    def transfer(self, mu, cloudy):
        self.before_chemistry = self.ozone()
        return fast.transfer(self, mu, cloudy)


def source(kind, case="uptake"):
    d = surface.FOLDER / case / kind
    path = d / "91.npz"
    if sha(path.read_bytes()) != read("run.json", d)["files"]["91"]:
        raise ValueError("Invalid source")
    p = Branch(kind, case)
    with np.load(path) as a:
        p.bound[:] = a["bound"]
        restore(p, a)
    if p.time != 821 * 86400:
        raise ValueError("Bad epoch")
    return p


def day(p):
    rows, terms, loss = [], [], 0.0
    for _ in range(96):
        row, inc, sink = p.advance(900)
        rows.append(row)
        terms.append(inc)
        loss += sink
    h = np.array(rows)
    check(h)
    summary = np.stack([h[-1], np.average(h, axis=0, weights=np.full(96, 900.0)), h.min(0), h.max(0)])
    return summary, np.sum(terms, axis=0), loss, p.weights @ p.ozone()


def run(kind):
    p = source(kind)
    d = FOLDER / kind
    d.mkdir(exist_ok=True, parents=True)
    for end in ENDS:
        name = str(end)
        path = d / (name + ".npz")
        if (d / (name + ".json")).exists():
            if sha(path.read_bytes()) != read(name + ".json", d)["sha"]:
                raise ValueError("Damaged checkpoint")
            with np.load(path) as f:
                p.bound[:] = f["bound"]
                restore(p, f)
            if p.time != end * 86400:
                raise ValueError("Restart clock")
            continue
        start = time.monotonic()
        first = int(p.time / 86400) + 1
        data = [day(p) for _ in range(first, end + 1)]
        summaries, terms, loss, profiles = map(np.array, zip(*data))
        digest = archive(
            d,
            name,
            summary=summaries,
            terms=terms,
            loss=loss,
            profile=profiles,
            bound=p.bound,
            **pack(p),
        )
        save(d / (name + ".json"), {"sha": digest, "first": first, "last": end})
        print(kind, end, round(time.monotonic() - start, 1), summaries[-1, 0, 0], flush=True)


if __name__ == "__main__":
    with ProcessPoolExecutor(2) as pool:
        list(pool.map(run, KINDS))
