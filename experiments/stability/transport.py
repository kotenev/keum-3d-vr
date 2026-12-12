"""Conservative, vertically limited transport of ozone on the original mass grid."""

from concurrent.futures import ProcessPoolExecutor

import numpy as np

from experiments.continuum.globe import Shell
from experiments.persistent import read, save, sha
from experiments.seasonal.direct import pack, restore
from experiments.seasonal.mesh import KINDS
from experiments.trajectory.run import archive

from . import ROOT, year

FOLDER = ROOT / "transport"


def difference(flux):
    return flux - np.roll(flux, 1, axis=0)


def correction(q, mass, w, horizontal, dt):
    """Return additional ozone mass flux through upper faces (positive up).

    The donor update includes horizontal transport. Accept only the part of
    the linear reconstruction consistent with its local vertical bounds.
    """
    if np.any(w[-1]):
        raise ValueError("Nonzero lid")
    donor = w * np.where(w > 0, q, np.roll(q, -1, axis=0))
    base = q - dt * (horizontal + difference(donor)) / mass
    if base.min() < 0:
        raise ArithmeticError("Negative donor state")
    slope = np.zeros_like(q)
    grad = 2 * np.diff(q, axis=0) / (mass[1:] + mass[:-1])
    a, b = grad[:-1], grad[1:]
    slope[1:-1] = 0.5 * (np.sign(a) + np.sign(b)) * np.minimum(abs(a), abs(b))
    swept = abs(w) * dt
    flux = (
        np.where(
            w > 0,
            w * (mass - swept) * slope,
            -w * (np.roll(mass, -1, 0) - swept) * np.roll(slope, -1, 0),
        )
        * 0.5
    )
    # Compute allowable forward and backward corrections per cell, then use
    # the smaller budget on either side of each shared face.
    low = np.minimum(q, base)
    high = np.maximum(q, base)
    low[1:] = np.minimum(low[1:], q[:-1])
    low[:-1] = np.minimum(low[:-1], q[1:])
    high[1:] = np.maximum(high[1:], q[:-1])
    high[:-1] = np.maximum(high[:-1], q[1:])
    pos = np.maximum(flux, 0)
    neg = np.maximum(-flux, 0)

    def limiter(space, total):
        return np.minimum(
            1, np.divide(space * mass / dt, total, out=np.ones_like(total), where=total > 0)
        )

    gain = limiter(high - base, neg + np.roll(pos, 1, 0))
    loss = limiter(base - low, pos + np.roll(neg, 1, 0))
    return pos * np.minimum(loss, np.roll(gain, -1, 0)) - neg * np.minimum(gain, np.roll(loss, -1, 0))


class Limited(Shell):
    """Add the divergence correction only for the 22-species flux call."""

    def __init__(self, p):
        super().__init__(p.grid.n)
        self.model = p
        self.calls = 0

    def divergence(self, e, n):
        out = super().divergence(e, n)
        if e.ndim == 4 and e.shape[0] == 22:
            p = self.model
            q = p.gas[:, :, 5].T.reshape(p.u.shape) / p.air[:, None, None]
            mass = p.mass[:, None, None]
            w = -np.cumsum(super().divergence(p.u * self.east, p.v * self.north) * mass, axis=0)
            w[-1] = 0.0
            out[5] += difference(correction(q, mass, w, out[5], 75.0))
            self.calls += 1
        return out


ENDS = (828, 842, 858, 880, 900, 930, 960, 986)
FINAL = (1010, 1035, 1065, 1095)


def run(kind):
    p = year.source(kind)
    p.grid = Limited(p)
    if p.wind_dt != 75:
        raise ValueError("Incompatible substep")
    d = FOLDER / kind
    d.mkdir(parents=True, exist_ok=False)
    first = 822
    integrate(p, d, first, ENDS)


def extend(kind):
    p = year.source(kind)
    p.grid = Limited(p)
    d = FOLDER / kind
    path = d / "986.npz"
    if sha(path.read_bytes()) != read("986.json", d)["sha"]:
        raise ValueError("Invalid restart")
    with np.load(path) as a:
        p.bound[:] = a["bound"]
        restore(p, a)
    if p.time != 986 * 86400:
        raise ValueError("Clock mismatch")
    integrate(p, d, 987, FINAL)


def integrate(p, d, first, ends):
    start = first - 1
    for end in ends:
        summaries, terms, loss, profiles = map(
            np.array, zip(*(year.day(p) for _ in range(first, end + 1)))
        )
        if p.grid.calls != (end - start) * 96 * 12:
            raise ArithmeticError("Unexpected transport cadence")
        digest = archive(
            d,
            str(end),
            summary=summaries,
            terms=terms,
            loss=loss,
            profile=profiles,
            bound=p.bound,
            **pack(p),
        )
        save(d / (str(end) + ".json"), {"sha": digest, "first": first, "last": end})
        print(p.kind, end, summaries[-1, 0, 0], flush=True)
        first = end + 1


if __name__ == "__main__":
    with ProcessPoolExecutor(2) as pool:
        list(pool.map(run, KINDS))
