"""Fix a physical distance for the partial-cloud optical closure under refinement."""

from concurrent.futures import ProcessPoolExecutor

import numpy as np

from experiments.continuum import infrared
from experiments.persistent import read, save
from experiments.persistent.model import NAMES
from experiments.seasonal import cloud
from experiments.seasonal.model import CloudModel

from . import ROOT
from .diagonal import CASES
from .grid import COLUMNS, KINDS, name
from .vertical import refine

FOLDER = ROOT / "overlap"
LENGTH = 2500.0


def sunlight(liquid, ice, rain, mu, radius, f, scale):
    # Evaluate the effective depth over LENGTH for the local cloud density,
    # then assign only the cell's share. Full cover and rain are unchanged.
    tau = 1.5 * (0.15 * liquid / (1000 * radius * 1.0e-6) + 0.25 * ice / (917 * 47.5e-6))
    beam = 2 * mu[:, None]
    denom = beam * f + (1 - f) * tau * scale
    return np.divide(beam * f * tau, denom, out=np.zeros_like(tau), where=denom > 0) + 0.15 * rain / (
        1000 * 0.5e-3
    )


def thermal(liquid, ice, radius, f, scale):
    return cloud.absorption(liquid * scale, ice * scale, radius, f) / scale[:, None]


def longwave(p, radius, f, scale):
    # Same gas optics, block size, boundary and angular quadrature as seasonal.cloud.
    n = np.count_nonzero(p.pressure >= infrared.load("gas")["press_ref"][-1])
    out = []
    for lo in range(0, len(p.t), 64):
        block = slice(lo, lo + 64)

        def flat(a, block=block):
            return a[block, :n].T.ravel()

        t = p.t[block, :n].T
        nc = t.shape[1]
        dry = np.repeat(p.air[:n], nc) - flat(p.gas[..., 12])
        mix = {
            k.lower(): flat(p.gas[..., NAMES.index(k)]) / dry
            for k in ("H2O", "O3", "N2O", "CO2", "N2", "O2", "NO2")
        }
        mix.update(ch4=1.9e-6, co=1.0e-7)
        tau, frac = infrared.gas_optics(
            np.repeat(p.pressure[:n], nc), t.ravel(), dry * np.repeat(p.dz[:n], nc) * 1.0e-4, mix
        )
        tau += thermal(*(flat(a) for a in (*p.water[:2], radius, f)), np.repeat(scale[:n], nc))
        up, down, _ = infrared.solve(
            tau.reshape(n, nc, -1),
            frac.reshape(n, nc, -1),
            t,
            p.ground[block],
            emissivity=1.0,
            order=p.order,
        )
        out.append((down - up).sum(-1).T)
    return np.pad(np.vstack(out), ((0, 0), (0, len(p.dz) - n)), mode="edge")


class ConsistentCloud(CloudModel):
    def transfer(self, mu, cloudy):
        if not cloudy:
            return super().transfer(mu, cloudy)
        radius, f = cloud.sizes(self)
        scale = np.where(self.z[1:] <= 15000.0, LENGTH / self.dz, 1.0)
        return sunlight(*self.water, mu, radius, f, scale), longwave(self, radius, f, scale)


def run(task):
    n, dt, z, wind, seconds, kind = task
    p = ConsistentCloud(kind, n=n, case="humid", workers=2, face_height=True)
    if z != 20:
        refine(p, z)
    p.wind_dt = wind
    h = []
    for _ in range(seconds // dt):
        row, _ = p.step(dt)
        h.append(row + [p.t.min(), p.t.max(), p.splits])
    save(FOLDER / f"{name(*task[:-1])}-{kind}.json", {"labels": COLUMNS, "case": list(task), "rows": h})
    print(task, h[-1][0], h[-1][7], flush=True)


def report(cases=CASES):
    from .audit import load

    result = []
    for case in cases:
        y = []
        for kind in KINDS:
            r = read(f"{name(*case)}-{kind}.json", FOLDER)
            h = np.array(r.pop("rows"))
            if (
                r != {"labels": COLUMNS, "case": [*case, kind]}
                or h.shape != (case[-1] // case[1], len(COLUMNS))
                or not np.isfinite(h).all()
                or (abs(h[:, 17:20]).max(0) >= [1e-8, 1e-6, 1e-8]).any()
            ):
                raise ValueError((case, kind))
            if case[2] == 20:
                np.testing.assert_array_equal(h, load(case, kind)[0])
            y.append(h)
        a, b = y
        result.append(
            {
                "n": case[0],
                "layers": case[2],
                "dt": case[1],
                "delta_DU": a[-1, 0] - b[-1, 0],
                "precip": a[-1, 7],
                "cloud": a[-1, 2:4].sum(),
                "toa": a[:, 9].mean(),
            }
        )
    return result


if __name__ == "__main__":
    with ProcessPoolExecutor(2) as pool:
        list(pool.map(run, [(*c, k) for c in reversed(CASES) for k in KINDS]))
    save(ROOT / "overlap.json", report())
