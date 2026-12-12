"""Average isolated-block transmission over the exact cloud-fraction partitions."""

from concurrent.futures import ProcessPoolExecutor

import numpy as np

from experiments.continuum import infrared
from experiments.persistent.model import NAMES
from experiments.seasonal import cloud
from experiments.seasonal.mesh import KINDS
from experiments.trajectory.run import archive
from experiments.validation.cloud_clock import Subcycled
from experiments.validation.vertical import refine

from . import ROOT

FOLDER = ROOT / "cloud"
CASES = [(4, z, 900, 24) for z in (160, 80, 40, 20)] + [
    (4, z, t, 24) for t in (450, 225) for z in (40, 20)
]
CASES += [(8, 40, 450, 3), (16, 80, 225, 3), (4, 20, 900, 3)]


def equivalent(tau, fraction, block, beam=None):
    """All child layers share a uniform subcolumn coordinate within a block.

    tau has shape (column, layer, spectral point). The effective depth is
    distributed over child layers in proportion to their mean optical depth.
    """
    nc, nz, ng = tau.shape
    if (
        block < 1
        or nz % block
        or fraction.shape != (nc, nz)
        or not np.isfinite(tau).all()
        or not np.isfinite(fraction).all()
        or tau.min() < 0
        or fraction.min() < 0
        or fraction.max() > 1
        or np.any((fraction == 0) & (tau.max(2) > 0))
    ):
        raise ValueError("Invalid cloud block")
    f = fraction.reshape(nc, -1, block)
    raw = tau.reshape(*f.shape, ng)
    idx = np.argsort(f, axis=2)
    limits = np.take_along_axis(f, idx, axis=2)
    width = np.diff(limits, axis=2, prepend=0.0)
    clear = 1.0 - limits[:, :, -1, None]
    inside = np.divide(raw, f[..., None], where=f[..., None] > 0, out=np.zeros_like(raw))
    ordered = np.take_along_axis(inside, idx[..., None], axis=2)
    # At quantile u, layer i contributes iff u < f_i.
    path = np.cumsum(ordered[:, :, ::-1], axis=2)[:, :, ::-1]
    if beam is None:
        # Keep the log-sum finite even for an opaque, completely covered block.
        shortest = np.where(clear > 0, 0.0, path[:, :, -1])
        trans = clear + (width[..., None] * np.exp(-1.66 * (path - shortest[:, :, None]))).sum(2)
        if np.any(trans == 0):
            # Tied fractions may make the final bin have zero width. Only in
            # the underflow case shift by the shortest *occupied* path.
            base = np.where(clear > 0, 0.0, np.min(np.where(width[..., None] > 0, path, np.inf), axis=2))
            shifted = np.maximum(path - base[:, :, None], 0.0)
            stable = clear + (width[..., None] * np.exp(-1.66 * shifted)).sum(2)
            shortest, trans = np.where(trans == 0, base, shortest), np.where(trans == 0, stable, trans)
        depth = shortest - np.log(trans) / 1.66
    else:
        beam = np.asarray(beam).reshape(nc, 1, 1, 1)
        if not np.isfinite(beam).all() or np.any(beam <= 0):
            raise ValueError("Invalid incidence angle")
        trans = clear + (width[..., None] * beam / (beam + path)).sum(2)
        depth = beam[:, :, 0] * (1 - trans) / trans
    total = raw.sum(2)
    if depth.min() < -1e-10 or np.max(depth - total) > 1e-9:
        raise ArithmeticError("Invalid transmission average")
    ratio = np.divide(np.maximum(0.0, depth), total, out=np.zeros_like(depth), where=total > 0)
    return (raw * ratio[:, :, None]).reshape(tau.shape)


class Coherent(Subcycled):
    interval = 112.5

    def transfer(self, mu, cloudy):
        if not cloudy:
            raise ValueError("Cloudy trial required")
        radius, f = cloud.sizes(self)
        r = len(self.dz) // 20
        k = 6 * r
        liq, ice, rain = self.water
        raw = 1.5 * (0.15 * liq / (1000 * radius * 1e-6) + 0.25 * ice / (917 * 47.5e-6))
        # Advected condensate can cross the top of the phase-change region.
        # Treat cloud water without diagnosed cover as overcast there.
        f = np.where((f == 0) & (raw > 0), 1.0, f)
        sw = raw.copy()
        sw[:, :k] = equivalent(raw[:, :k, None], f[:, :k], r, 2 * mu)[:, :, 0]
        sw += 0.15 * rain / (1000 * 0.5e-3)
        n = np.count_nonzero(self.pressure >= infrared.load("gas")["press_ref"][-1])
        if n < k:
            raise ValueError("Clouds outside modeled region")
        out = []
        for lo in range(0, len(self.t), 64):
            block = slice(lo, lo + 64)

            def flat(a, block=block):
                return a[block, :n].T.ravel()

            t = self.t[block, :n].T
            nc = t.shape[1]
            dry = np.repeat(self.air[:n], nc) - flat(self.gas[..., 12])
            mix = {
                s.lower(): flat(self.gas[..., NAMES.index(s)]) / dry
                for s in ("H2O", "O3", "N2O", "CO2", "N2", "O2", "NO2")
            }
            mix.update(ch4=1.9e-6, co=1.0e-7)
            tau, frac = infrared.gas_optics(
                np.repeat(self.pressure[:n], nc),
                t.ravel(),
                dry * np.repeat(self.dz[:n], nc) * 1.0e-4,
                mix,
            )
            raw = cloud.absorption(*(x[block, :k].ravel() for x in (liq, ice, radius)), np.ones(nc * k))
            tau = tau.reshape(n, nc, -1)
            tau[:k] += equivalent(raw.reshape(nc, k, -1), f[block, :k], r).transpose(1, 0, 2)
            if np.any(self.water[:2, block, k:n]):
                above = cloud.absorption(*(x[block, k:n].ravel() for x in (liq, ice, radius, f)))
                tau[k:] += above.reshape(nc, n - k, -1).transpose(1, 0, 2)
            up, down, _ = infrared.solve(
                tau, frac.reshape(n, nc, -1), t, self.ground[block], emissivity=1.0, order=self.order
            )
            out.append((down - up).sum(-1).T)
        lw = np.pad(np.vstack(out), ((0, 0), (0, len(self.dz) - n)), mode="edge")
        self.long_toa = lw[:, -1]
        return sw, lw


def name(case, kind):
    return "-".join(map(str, (*case, kind)))


def run(task):
    case, kind = task
    n, z, dt, hours = case
    p = Coherent(kind, n=n, workers=2, case="humid", face_height=True)
    if z != 20:
        refine(p, z)
    if hours == 3:
        p.wind_dt = dt / 12
    rows, maps = [], []
    for i in range(3600 * hours // dt):
        row, m = p.step(dt)
        rows.append(row + [p.t.min(), p.t.max(), p.weights @ p.long_toa])
        if (i + 1) * dt % 900 == 0:
            maps.append(np.stack([m[0], m[5] + m[6], m[8], p.long_toa]))
    key = name(case, kind)
    archive(FOLDER, key, rows=rows, maps=maps, weights=p.weights)
    print(key, rows[-1][0], rows[-1][7], np.mean(np.asarray(rows)[:, 9]), flush=True)


if __name__ == "__main__":
    FOLDER.mkdir(exist_ok=False)
    with ProcessPoolExecutor(2) as pool:
        list(pool.map(run, [(case, k) for case in CASES for k in KINDS]))
