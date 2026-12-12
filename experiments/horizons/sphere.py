"""Horizontal ion drift around each coupled chemistry and vertical diffusion step."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np
from experiments.continuum.globe import Shell, R, DAY
from experiments.coupled import planet, upper, replay_pairs
from . import ROOT, sha, save

LEVELS = (4, 6, 8, 10, 12)
KINDS = ("inverse", "outside")


def fluxes(grid, seconds, zonal, tilted):
    """Oriented face integrals from a common streamfunction, zero polar flux."""
    phi = np.linspace(-np.pi/2, np.pi/2, grid.n+1)[:, None]
    phase = grid.lon+grid.d/2+seconds*2*np.pi/DAY
    shape = np.cos(phi)*np.cos(phase)
    shape[[0, -1]] = 0.
    psi = R*(tilted*shape-zonal*np.sin(phi))
    return -np.diff(psi, axis=-2), psi[..., 1:, :]-np.roll(psi[..., 1:, :], 1, -1)


def face(x, flow, axis):
    ahead = np.roll(x, -1, axis)
    a, b = ahead-x, x-np.roll(x, 1, axis)
    if axis == -2:
        a[..., -1, :] = b[..., 0, :] = 0.
    slope = .25*(np.sign(a)+np.sign(b))*np.minimum(abs(a), abs(b))
    return flow*np.where(flow > 0, x+slope, ahead-np.roll(slope, -1, axis))


def advance(grid, x, flows, dt, diffusion):
    east, north = flows
    dx = diffusion*grid.east/grid.dx
    dy = diffusion*grid.north/grid.dy
    out = (np.maximum(east, 0)+np.maximum(-np.roll(east, 1, -1), 0)
           + np.maximum(north, 0)+np.maximum(-np.roll(north, 1, -2), 0))
    cfl = dt*((1.5*out+2*dx+dy+np.roll(dy, 1, -2))/grid.area).max()
    if not (dt > 0 and diffusion >= 0 and cfl < .9):
        raise ArithmeticError(("plasma CFL", cfl))

    def euler(q):
        gx, gy = grid.gradient(q)
        fx = face(q, east, -1)-diffusion*grid.east*gx
        fy = face(q, north, -2)-diffusion*grid.north*gy
        return q-dt*grid.divergence(fx, fy)

    y = .5*(x+euler(euler(x)))
    base = grid.mean(x)
    drift = np.max(abs(grid.mean(y)-base)/np.maximum(base, 1e-100))
    if not (np.isfinite(y).all() and y.min() >= 0 and drift < 1e-12):
        raise ArithmeticError(("horizontal ion budget", drift, y.min()))
    return y, dict(cfl=float(cfl), drift=float(drift))


class Horizontal:
    """Preserve the archived planet driver and its explicit column ordering."""
    def __init__(self, pool, n):
        self.pool = pool
        self.grid = Shell(n)
        self.time = 0.
        self.audit = []

    def transport(self, rows, seconds, dt):
        n = self.grid.n
        keys = upper.ion.IONS
        x = np.stack([[row[1][k] for row in rows] for k in keys])
        x = x.transpose(0, 2, 1).reshape(len(keys), -1, n, 2*n)
        scale = (upper.REF["z_m"]/500000.)[:, None, None]
        flows = fluxes(self.grid, seconds, 100*scale, 50*scale)
        y, diag = advance(self.grid, x, flows, dt, 1.e4)
        self.audit.append(diag)
        for row, (i, j) in zip(rows, np.ndindex(n, 2*n), strict=True):
            ions = row[1]
            for k, value in zip(keys, y[:, :, i, j], strict=True):
                ions[k] = value.copy()
            ions["e"] = sum(ions[k] for k in keys)

    def map(self, fn, tasks):
        dt = tasks[0][-2]
        self.transport(tasks, self.time+.25*dt, dt/2)
        results = list(self.pool.map(fn, tasks))
        self.transport(results, self.time+.75*dt, dt/2)
        for row in results:
            row[-1]["electrons_m2"] = upper.DZ @ row[1]["e"]
        self.time += dt
        return results


def run(folder, pool, kind, n, dt):
    folder.mkdir(exist_ok=True, parents=True)
    name = f"{kind}_{n}_{dt}"
    driver = Horizontal(pool, n)
    record, fields = planet.simulate(kind, n, float(dt), True, driver)
    path = folder / (name+".npz")
    with path.open("xb") as f:
        np.savez_compressed(f, **fields)
    record.update(horizontal=driver.audit, sha256=sha(path.read_bytes()),
                  code=sha(Path(planet.__file__).read_bytes()), transport=sha(Path(__file__).read_bytes()))
    save(folder / (name+".json"), record)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT/"planet")
    parser.add_argument("--jobs", type=int, default=10)
    parser.add_argument("--levels", type=int, nargs="+", default=LEVELS)
    parser.add_argument("--dt", type=int, choices=[10, 20], default=20)
    parser.add_argument("--kinds", nargs="+", choices=KINDS, default=KINDS)
    args = parser.parse_args()
    with ProcessPoolExecutor(args.jobs, initializer=replay_pairs.initialize) as pool:
        for level in args.levels:
            for case in args.kinds:
                run(args.folder, pool, case, level, args.dt)
