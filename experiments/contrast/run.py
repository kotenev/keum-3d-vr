"""Fourth-year continuation with crossed illumination and a half-strength limiter."""

import argparse
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np

from experiments.closure.balance import check
from experiments.continuum.globe import Shell
from experiments.persistent import read, save, sha
from experiments.seasonal.direct import pack, restore
from experiments.seasonal.mesh import KINDS
from experiments.stability import transport, year
from experiments.trajectory.run import archive

from . import ROOT

FOLDER = ROOT / "runs"
DAYS = 91
ENDS = [7, 14, 28, 42, 56, 70, 84, 91]
CASES = ("full", "cross", "half")


class Half(transport.Limited):
    def divergence(self, e, n):
        out = super().divergence(e, n)
        if e.ndim == 4 and e.shape[0] == 22:
            donor = Shell.divergence(self, e[5], n[5])
            out[5] = 0.5 * (out[5] + donor)
        return out


def initial(state, case):
    if state not in KINDS or case not in CASES:
        raise ValueError("Invalid run")
    d = transport.FOLDER / state
    file = d / "1095.npz"
    if sha(file.read_bytes()) != read("1095.json", d)["sha"]:
        raise ValueError("Source checksum")
    light = KINDS[1 - KINDS.index(state)] if case == "cross" else state
    p = year.Branch(state, "uptake")
    with np.load(file) as s:
        p.bound[:] = s["bound"]
        restore(p, s)
    if p.time != 1095 * 86400 or p.wind_dt != 75 or p.day != 0:
        raise ValueError("Bad epoch")
    p.kind = light
    p.grid = (Half if case == "half" else transport.Limited)(p)
    return p


def level(p):
    return p.gas[:, 2:10, 5].copy()


def day(p):
    fields, rows, terms = [], [], []
    loss = 0.0
    for i in range(96):
        row, inc, sink = p.advance(900)
        loss += sink
        rows.append(row)
        terms.append(inc)
        if i % 4 == 3:
            fields.append(level(p))
    h = np.array(rows)
    check(h)
    summary = np.stack([h[-1], np.average(h, axis=0, weights=np.full(96, 900.0)), h.min(0), h.max(0)])
    return summary, np.sum(terms, axis=0), loss, p.weights @ p.ozone(), np.array(fields)


def run(task):
    state, case = task
    p = initial(state, case)
    folder = FOLDER / case / state
    folder.mkdir(exist_ok=True, parents=True)
    start = 0
    for end in ENDS:
        file = folder / f"{end}.npz"
        manifest = f"{end}.json"
        if (folder / manifest).exists():
            if sha(file.read_bytes()) != read(manifest, folder)["sha"]:
                raise ValueError(file)
            with np.load(file) as f:
                p.bound[:] = f["bound"]
                restore(p, f)
            if p.time != (1095 + end) * 86400:
                raise ValueError("Invalid restart")
        else:
            now = time.monotonic()
            previous = p.grid.calls
            h, terms, loss, profile, fields = map(np.array, zip(*(day(p) for _ in range(end - start))))
            if p.grid.calls - previous != (end - start) * 96 * 12:
                raise ValueError("Limiter cadence")
            digest = archive(
                folder,
                str(end),
                summary=h,
                terms=terms,
                loss=loss,
                profile=profile,
                hourly=fields,
                bound=p.bound,
                **pack(p),
            )
            save(
                folder / manifest,
                {
                    "sha": digest,
                    "start": start,
                    "end": end,
                    "state": state,
                    "light": p.kind,
                    "case": case,
                },
            )
            print(case, state, end, round(time.monotonic() - now, 2), h[-1, 0, 0], flush=True)
        start = end


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--jobs", type=int, default=6)
    with ProcessPoolExecutor(cli.parse_args().jobs) as pool:
        list(pool.map(run, [(k, c) for c in CASES for k in KINDS]))
