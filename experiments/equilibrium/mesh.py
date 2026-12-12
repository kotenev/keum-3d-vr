"""Refine the loaded atmosphere with ozone flux limiting, surface uptake and mixed clouds."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from time import monotonic

import numpy as np

from experiments.closure.balance import check
from experiments.closure.surface import DU, Uptake
from experiments.horizons import seasons
from experiments.persistent import save
from experiments.seasonal.mesh import KINDS
from experiments.stability import mixing, transport
from experiments.trajectory.run import archive
from experiments.validation.vertical import refine

from . import ROOT

FOLDER = ROOT / "mesh"
PATHS = {
    "joint": [(4, 20, 900), (8, 40, 450), (12, 60, 300), (16, 80, 225)],
    "time": [(8, 40, 900), (8, 40, 450), (8, 40, 225)],
    "horizontal": [(4, 40, 450), (8, 40, 450), (16, 40, 450)],
    "vertical": [(8, 20, 450), (8, 40, 450), (8, 80, 450)],
}
CASES = sorted(set().union(*PATHS.values()), key=lambda x: -(x[0] ** 2) * x[1] / x[2])
HOURS = (3, 6, 12, 24)
FINE = (24, 120, 150)
SPECTRA = [(12, 3, 6), (6, 3, 6), (3, 3, 6), (1, 3, 6), (12, 6, 12), (12, 12, 24), (1, 12, 24)]


class Model(mixing.Mixed):
    interval = 37.5
    deposit = Uptake.deposit

    def __init__(self, kind, n, z):
        self.bound = None
        super().__init__(kind, n=n, workers=2, case="humid", face_height=True)
        if z != 20:
            refine(self, z)
            # Cell edges for thirds of 2500 m round differently. Sedimentation
            # requires a single spacing below 15 km. Preserve column amounts.
            dz = self.dz[: 6 * (z // 20)]
            uniform = 2500.0 / (z // 20)
            np.testing.assert_allclose(dz, uniform, atol=5.0e-12, rtol=0.0)
            if not np.all(dz == uniform):
                ratio = dz / uniform
                self.air[: len(dz)] *= ratio
                self.gas[:, : len(dz)] *= ratio[:, None]
                self.pressure[: len(dz)] *= ratio
                dz[:] = uniform
                np.testing.assert_allclose(self.inventory(), self.start, rtol=1.0e-12)
                np.testing.assert_allclose(self.total_water(), self.start_water, rtol=1.0e-12)
        self.bound = np.zeros_like(self.ground)
        land = seasons.inputs(4)[0].repeat(n // 4, 0).repeat(n // 4, 1).ravel()
        self.velocity = 0.003 * land + 0.0002 * (1 - land)
        self.grid = transport.Limited(self)
        if self.wind_dt != 75:
            raise ValueError("Invalid transport interval")

    def inventory(self):
        inv = super().inventory()
        if self.bound is not None:
            inv[3] += self.weights @ self.bound
        return inv

    def advance(self, dt):
        if dt % 75 or 900 % dt:
            raise ValueError("Unaligned time step")
        a = self.deposit(dt / 2)
        row, maps = self.step(dt)
        b = self.deposit(dt / 2)
        maps[0] = self.gas[:, :, 5] @ self.dz / DU
        row[0] = maps[0] @ self.weights
        row[19] = max(row[19], np.max(abs(self.inventory() / self.start - 1)))
        return row + [self.t.min(), self.t.max(), self.weights @ self.long_toa, a + b], maps


def key(case, kind, hours):
    return "-".join(map(str, (*case, kind, hours)))


def run(task):
    case, kind = task
    n, z, dt = case
    duration = 3 if case == FINE else 24
    if (FOLDER / (key(case, kind, duration) + ".json")).exists():
        return
    p = Model(kind, n, z)
    rows, maps, profiles = [], [], []
    now = monotonic()
    for i in range(duration * 3600 // dt):
        row, m = p.advance(dt)
        rows.append(row)
        if (i + 1) * dt % 900 == 0:
            maps.append(np.stack([m[0], m[5] + m[6], m[8], p.long_toa, m[1], p.ground]))
            profiles.append((p.weights @ p.gas[:, :, 5] * p.dz / DU).reshape(20, -1).sum(1))
        if (i + 1) * dt % 3600:
            continue
        hours = (i + 1) * dt // 3600
        if hours not in HOURS:
            continue
        check(np.array(rows))
        if p.grid.calls != hours * 48:
            raise ValueError("Transport cadence")
        name = key(case, kind, hours)
        if not (FOLDER / (name + ".json")).exists():
            digest = archive(
                FOLDER,
                name,
                rows=np.array(rows),
                maps=np.array(maps),
                profiles=np.array(profiles),
                weights=p.weights,
                bound=p.bound,
            )
            save(FOLDER / (name + ".json"), {"sha": digest})
        print(name, round(monotonic() - now, 2), row[0], flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--jobs", type=int, default=3)
    cli.add_argument("--fine", action="store_true")
    args = cli.parse_args()
    FOLDER.mkdir(exist_ok=True, parents=True)
    with ProcessPoolExecutor(args.jobs) as pool:
        list(pool.map(run, [(c, k) for c in ([FINE] if args.fine else CASES) for k in KINDS]))
