"""Refine a 5-year solution without a second artificial humidity impulse."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from time import monotonic
from unittest.mock import patch

import numpy as np

from experiments.bench import clouds, fifth
from experiments.closure.balance import check
from experiments.equilibrium import annual, mesh
from experiments.persistent import read, save, sha
from experiments.trajectory.run import archive

from . import ROOT, fields

FOLDER = ROOT / "mature"
CASES = fields.CASES
DAY = 1825


def parent(kind):
    q = fifth.initial(kind)
    annual.restart(q, fifth.FOLDER / kind, str(DAY), DAY)
    return q


def initial(kind, n, z):
    q = parent(kind)
    p = mesh.Model(kind, n, z)
    scale = n // 4
    ids = np.arange(32).reshape(4, 8).repeat(scale, 0).repeat(scale, 1).ravel()
    mult = z // 20
    for name in ("ground", "heat", "store", "albedo", "bound", "number", "velocity"):
        getattr(p, name)[:] = getattr(q, name)[ids]
    p.t[:] = p.ref + np.repeat((q.t - q.ref)[ids], mult, axis=1)
    p.gas[:] = np.repeat((q.gas / q.air[:, None])[ids], mult, axis=1) * p.air[:, None]
    p.water[:] = np.repeat((q.water / q.mass)[:, ids], mult, axis=2) * p.mass
    p.plasma.y[:] = q.plasma.y[ids]
    # Interpolate velocity normal to faces, preserving coarse boundary values.
    # Area-weighted barotropic projection removes residual mass divergence.
    for name, axis in (("u", 2), ("v", 1)):
        a = getattr(q, name)
        west = np.roll(a, 1, axis)
        fraction = ((np.arange(a.shape[axis] * scale) % scale) + 1) / scale
        shape = [1, 1, 1]
        shape[axis] = -1
        f = fraction.reshape(shape)
        b = np.repeat(west, scale, axis) * (1 - f) + np.repeat(a, scale, axis) * f
        getattr(p, name)[:] = b.repeat(scale, axis=3 - axis).repeat(mult, axis=0)
    if n != 4:
        mass = p.mass[:, None, None]
        a, b = [(v * mass).sum(0, keepdims=True) / mass.sum() for v in (p.u, p.v)]
        u, v = p.grid.project(a.copy(), b.copy())
        p.u += u - a
        p.v += v - b
    for key in ("time", "day", "evap", "precip", "chemical_water", "start", "start_water"):
        setattr(p, key, getattr(q, key))
    np.testing.assert_allclose(p.inventory(), q.inventory(), rtol=3.0e-12)
    np.testing.assert_allclose(p.total_water(), q.total_water(), rtol=2.0e-13)
    np.testing.assert_allclose(p.energy(), q.energy(), rtol=2.0e-13)
    np.testing.assert_allclose(
        p.weights @ (p.gas[:, :, 5] * p.dz).reshape(len(ids), 20, mult).sum(2) / mesh.DU,
        q.weights @ q.ozone(),
        rtol=2.0e-12,
    )
    return p


def validate(case, v, h, m):
    n, z, dt = case
    check(h)
    w = fields.refinement.area(n)
    if (
        v.shape != (12, 4, 2 * n * n, z)
        or h.shape != (10800 // dt, 25)
        or m.shape != (12, 3, 2 * n * n)
        or not np.isfinite(v).all()
        or not np.isfinite(m).all()
        or v.min() < 0
        or v[:, 3].max() > 1
    ):
        raise ValueError("Invalid maps")
    cuts = h[900 // dt - 1 :: 900 // dt]
    np.testing.assert_allclose(v[:, :3].sum(3) @ w, cuts[:, 2:5], atol=2.0e-12, rtol=1.0e-12)
    np.testing.assert_allclose(m @ w, cuts[:, [0, 9, 8]], rtol=1.0e-12, atol=1.0e-10)


def load(case, kind):
    name = mesh.key(case, kind, 3)
    path = FOLDER / (name + ".npz")
    if sha(path.read_bytes()) != read(name + ".json", FOLDER)["sha"]:
        raise ValueError(path)
    with np.load(path) as a:
        v, h, m = a["phases"], a["rows"], a["maps"]
    validate(case, v, h, m)
    return v, h, m


def run(task):
    case, kind = task
    name = mesh.key(case, kind, 3)
    if (FOLDER / (name + ".json")).exists():
        load(case, kind)
        return
    n, z, dt = case
    now = monotonic()
    p = initial(kind, n, z)
    before = p.bound.copy()
    rows, maps, values = [], [], []
    with patch.object(clouds.cloud, "equilibrium", clouds.partition):
        for i in range(10800 // dt):
            row, m = p.advance(dt)
            rows.append(row)
            if (i + 1) * dt % 900 == 0:
                values.append(np.concatenate([p.water, p.cover[None, :, :]]))
                maps.append(np.stack([m[0], m[8], p.ground]))
    v, h, m = np.array(values), np.array(rows), np.array(maps)
    validate(case, v, h, m)
    np.testing.assert_allclose(p.weights @ (p.bound - before) / mesh.DU, h[:, 24].sum(), rtol=1.0e-9)
    if p.time != DAY * 86400 + 10800 or p.grid.calls != 144:
        raise ValueError("Wrong time")
    digest = archive(FOLDER, name, phases=v, rows=h, maps=m)
    save(FOLDER / (name + ".json"), {"sha": digest})
    print(name, round(monotonic() - now, 2), flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--jobs", type=int, default=3)
    args = cli.parse_args()
    FOLDER.mkdir(exist_ok=True, parents=True)
    with ProcessPoolExecutor(args.jobs) as pool:
        list(pool.map(run, [(c, k) for c in reversed(CASES) for k in mesh.KINDS]))
