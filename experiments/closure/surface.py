"""Continue both geometries with an explicit, atom-accounted ozone surface flux."""

import argparse
from concurrent.futures import ProcessPoolExecutor

import numpy as np

from experiments.diurnal.run import DAY, DU
from experiments.horizons import seasons
from experiments.persistent import read, save, sha
from experiments.seasonal.direct import pack, restore
from experiments.seasonal.mesh import KINDS
from experiments.trajectory.run import archive
from experiments.validation import ROOT as PREVIOUS
from experiments.validation.budget import Probe

from . import ROOT

DAYS = 91
CASES = {"control": (0.0, 0.0), "uptake": (0.003, 0.0002)}
FOLDER = ROOT / "surface"


class Uptake(Probe):
    def __init__(self, kind, case, workers=2):
        self.bound = np.zeros(32)
        super().__init__(kind, workers=workers)
        land = seasons.inputs(4)[0].ravel()
        a, b = CASES[case]
        self.velocity = a * land + b * (1 - land)

    def inventory(self):
        inv = super().inventory()
        inv[3] += self.weights @ self.bound
        return inv

    def deposit(self, dt):
        # One molecule of O2 returns to air, one O atom goes into a surface ledger.
        amount = self.gas[:, 0, 5] * (-np.expm1(-self.velocity * dt / self.dz[0]))
        self.gas[:, 0, 5] -= amount
        self.gas[:, 0, 3] += amount
        self.bound += amount * self.dz[0]
        return self.weights @ amount * self.dz[0] / DU

    def advance(self, dt):
        a = self.deposit(dt / 2)
        start = self.weights @ self.ozone()
        row, _ = self.step(dt)
        mid = self.weights @ self.before_chemistry
        after = self.weights @ self.ozone()
        b = self.deposit(dt / 2)
        row[0] = self.weights @ (self.gas[:, :, 5] @ self.dz / DU)
        return row + [self.t.min(), self.t.max()], np.stack([mid - start, after - mid]), a + b


def initial(kind, case, model=Uptake):
    d = PREVIOUS / "day730" / kind
    info = read("latest.json", d)
    path = d / info["state"]
    if info["days"] != 730 or sha(path.read_bytes()) != info["sha256"]:
        raise ValueError(d)
    p = model(kind, case)
    with np.load(path) as a:
        restore(p, a)
    return p


def run(task, model=Uptake):
    kind, case, days, dt, folder = task
    if days < 1 or dt <= 0 or DAY % dt:
        raise ValueError("Invalid clock")
    p = initial(kind, case, model)
    path = folder / case / kind
    path.mkdir(parents=True, exist_ok=False)
    hashes = {}
    for j in range(days):
        rows, budgets, deposits = [], [], []
        for _ in range(int(DAY / dt)):
            row, terms, loss = p.advance(dt)
            rows.append(row)
            budgets.append(terms)
            deposits.append(loss)
        daily = np.array(rows)
        if np.max(abs(p.inventory() / p.start - 1)) >= 1e-8:
            raise ArithmeticError("Surface atom ledger")
        daysum = np.stack(
            (
                daily[-1],
                np.average(daily, axis=0, weights=np.full(len(rows), float(dt))),
                daily.min(0),
                daily.max(0),
            )
        )
        fields = pack(p) if j + 1 in (1, 7, 30, 60, days) else {}
        hashes[str(j + 1)] = archive(
            path,
            str(j + 1),
            summary=daysum,
            terms=np.sum(budgets, axis=0),
            loss=sum(deposits),
            bound=p.bound,
            profile=p.weights @ p.ozone(),
            **fields,
        )
        if (j + 1) % 5 == 0 or j + 1 in (1, days):
            print(kind, case, j + 1, row[0], p.weights @ p.bound / DU, flush=True)
    save(
        path / "run.json",
        {
            "kind": kind,
            "case": case,
            "days": days,
            "dt": dt,
            "speeds": list(CASES[case]),
            "files": hashes,
        },
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--jobs", type=int, default=4)
    cfg = cli.parse_args()
    with ProcessPoolExecutor(cfg.jobs) as pool:
        list(pool.map(run, [(k, c, DAYS, 900, FOLDER) for c in ("uptake", "control") for k in KINDS]))
