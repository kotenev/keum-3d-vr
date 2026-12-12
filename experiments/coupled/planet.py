"""Rotating hydrostatic test sphere. Shared transport, cloud, thermal and plasma time loop."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np
from experiments.continuum import globe, weather
from . import upper, tiles, column, ROOT, sha, save
from .tiles import AIR, T0, REF, Z, DZ, RHO, MASS, PRESSURE, WATER

CASES = {"inverse": ("inverse", 4, 20., True), "outside": ("outside", 4, 20., True),
         "inside": ("inside", 4, 20., True), "isolated": ("inverse", 4, 20., False),
         "half": ("inverse", 4, 10., True), "fine": ("inverse", 6, 20., True)}
DURATION = 60


def sunlight(grid, time, kind):
    cos = np.cos(grid.lat)*np.cos(grid.lon+2*np.pi*time/globe.DAY)
    if kind == "outside":
        mu, distance = cos, np.ones_like(cos)
    else:
        q = grid.q if kind == "inverse" else .57*17/29
        distance = np.sqrt(1+q*q-2*q*cos)
        mu = (cos-q if kind == "inverse" else 1-q*cos)/distance
    mu = np.clip(mu, 0., 1.)
    factor = np.where(mu > 0, distance**-2, 0.)
    factor /= 4*grid.mean(mu*factor)
    return mu, factor


def project(grid, u, v):
    v[:, -1] = 0.
    weights = MASS[:, None, None]/MASS.sum()
    a, b = [np.sum(wind*weights, axis=0, keepdims=True) for wind in (u, v)]
    x, y = grid.project(a.copy(), b.copy())
    return u+(x-a), v+(y-b)


def dynamics(grid, u, v, t, state, water, dt):
    mass = MASS[:, None, None]
    div = grid.divergence(u*grid.east, v*grid.north)
    w = -np.cumsum(div*mass, axis=0)
    leak = float(abs(w[-1]).max())
    w[-1] = 0.
    cfl = dt*((np.maximum(u, 0)+np.maximum(-np.roll(u, 1, -1), 0))*grid.east/grid.area
              + (np.maximum(v, 0)*grid.north+np.maximum(-np.roll(v*grid.north, 1, -2), 0))/grid.area
              + (np.maximum(w, 0)+np.maximum(-np.roll(w, 1, 0), 0))/mass)
    if not (leak < 1e-10 and cfl.max() < .8):
        raise ArithmeticError(("Lid or CFL", leak, cfl.max()))

    def tendency(q):
        return grid.transport(q, u*mass, v*mass, w)/mass

    def advect(q):
        return q+dt*tendency(q)

    us = .5*(u+np.roll(u, 1, -1))
    vs = .5*(v+np.roll(v, 1, -2))
    rotation = grid.f+us*np.tan(grid.lat)/globe.R
    du = tendency(us)+rotation*vs
    dv = tendency(vs)-rotation*us
    vapour = state["H2O"]*WATER/RHO[:, None, None]
    virtual = t*(1+.61*vapour-water.sum(0))
    thick = globe.G*DZ[:, None, None]*(virtual/T0[:, None, None]-1.)
    gx, gy = grid.gradient(np.cumsum(thick, axis=0)-.5*thick)
    u1 = u+dt*(.5*(du+np.roll(du, -1, -1))-gx-u/(5*globe.DAY))
    v1 = v+dt*(.5*(dv+np.roll(dv, -1, -2))-gy-v/(5*globe.DAY))
    u1, v1 = project(grid, u1, v1)
    air = AIR[:, None, None]
    new = {k: advect(x/air)*air for k, x in state.items()}
    water = np.stack([advect(x) for x in water])
    exner = (PRESSURE[:, None, None]/1e5)**(globe.RD/globe.CP)
    t = advect(t/exner)*exner
    if min(water.min(), min(x.min() for x in new.values())) < 0:
        raise ArithmeticError("Negative tracer")
    return u1, v1, t, new, water, w, float(cfl.max()), leak


def inventory(grid, state, ions, water, precip):
    atoms = {}
    for key, x in state.items():
        for element, count in column.kinetics.MECH.source["species"][key]["elements"].items():
            atoms[element] = atoms.get(element, 0.) + count*(DZ @ grid.mean(x))
    for key, x in ions.items():
        for element, count in upper.SPECIES[key]["elements"].items():
            atoms[element] = atoms.get(element, 0.) + count*(upper.DZ @ grid.mean(x))
    molecules = (MASS @ grid.mean(water.sum(0)) + grid.mean(precip))/WATER
    atoms["H"] += 2*molecules
    atoms["O"] += molecules
    return atoms


def initialize(grid):
    n = grid.n
    shape = (len(DZ), n, 2*n)
    def tile(x):
        return np.broadcast_to(x[:, None, None], (len(x), n, 2*n)).copy()
    state = {k: tile(x) for k, x in REF.items()}
    plasma = {k: tile(x) for k, x in upper.initial().items()}
    signal = np.cos(grid.lat)*np.cos(grid.lon)
    t = tile(T0)+np.exp(-Z[:-1, None, None]/6000.)*(6*signal+3.)
    # Smooth imposed humid anomaly, with dry control regions. No preloaded rain.
    qsat = weather.saturation_vapour_pressure(t[:8])
    rh = .82+.46*signal
    state["H2O"][:8] = (.622*rh*qsat/(PRESSURE[:8, None, None]-qsat)
                         *RHO[:8, None, None]/WATER)
    water = np.zeros((3, *shape))
    u = np.broadcast_to(9*np.cos(grid.lat), shape).copy()
    v = np.broadcast_to(2*np.sin(grid.lon)*np.cos(grid.lat), shape).copy()
    v *= np.exp(-Z[:-1, None, None]/7000.)
    u, v = project(grid, u, v)
    return state, plasma, t, t[0].copy()+2., water, u, v


def simulate(kind, n, dt, connected, pool):
    grid = globe.Shell(n)
    state, ions, t, ground, water, u, v = initialize(grid)
    precip = np.zeros_like(ground)
    original = inventory(grid, state, ions, water, precip)
    history, snapshots = [], []
    locations = list(np.ndindex(ground.shape))
    for step in range(round(DURATION/dt)):
        mid = (step+.5)*dt
        mu, factor = sunlight(grid, mid, kind)
        u, v, t, state, water, w, cfl, leak = dynamics(grid, u, v, t, state, water, dt)
        tasks = [({k: x[:, i, j].copy() for k, x in state.items()},
                  {k: x[:, i, j].copy() for k, x in ions.items()}, t[:, i, j], ground[i, j],
                  water[:, :, i, j], mu[i, j], factor[i, j], dt, connected) for i, j in locations]
        fields = {}
        for (i, j), result in zip(locations, pool.map(tiles.physics, tasks), strict=True):
            lower, higher, t[:, i, j], ground[i, j], water[:, :, i, j], info = result
            for mapping, values in ((state, lower), (ions, higher)):
                for key, value in values.items():
                    mapping[key][:, i, j] = value
            precip[i, j] += info["precip"]
            for key, value in info.items():
                if key != "residuals":
                    fields.setdefault(key, np.zeros_like(ground))[i, j] = value
        now = inventory(grid, state, ions, water, precip)
        drift = {k: float(now[k]/original[k]-1) for k in original}
        residual = float(abs(fields["residual_J_m2"]).max())
        if not (max(map(abs, drift.values())) < 1.e-8 and residual < .001
                and fields["charge"].max() < 1.e-8 and np.all(np.isfinite(t))):
            raise ArithmeticError((drift, residual))
        summary = {k: float(grid.mean(x)) for k, x in fields.items()}
        summary.update(time_s=(step+1)*dt, drift=drift, max_heat_error=residual,
                       max_charge=float(fields["charge"].max()), night=float(grid.mean(mu == 0)),
                       mean_incident=float(grid.mean(mu*factor)*1361), rainout=float(grid.mean(precip)),
                       water_paths=[float(MASS @ grid.mean(x)) for x in water],
                       max_cfl=cfl, lid=leak, peak_wind=float(np.hypot(u, v).max()))
        history.append(summary)
        snapshots.append(dict(T=t.copy(), u=u.copy(), v=v.copy(), upward_kg_m2_s=w,
                              water=water.copy(), rainout=precip.copy(), mu=mu, **fields,
                              **{"n_"+k: x.copy() for k, x in state.items()},
                              **{"upper_"+k: x.copy() for k, x in ions.items()}))
        print(kind, n, dt, connected, summary["time_s"], summary["ozone_m2"], flush=True)
    data = {k: np.stack([s[k] for s in snapshots]) for k in snapshots[0]}
    data.update(edges_m=Z, upper_edges_m=upper.EDGES, lat=grid.lat[:, 0], lon=grid.lon[0])
    return dict(kind=kind, n=n, dt=dt, connected=connected, history=history), data


def run(folder, key, pool):
    record, data = simulate(*CASES[key], pool)
    folder.mkdir(exist_ok=True, parents=True)
    path = folder / (key+".npz")
    with path.open("xb") as f:
        np.savez_compressed(f, **data)
    record.update(sha256=sha(path.read_bytes()), code=sha(Path(__file__).read_bytes()))
    save(folder / (key+".json"), record)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", choices=CASES, nargs="+", default=list(CASES))
    parser.add_argument("--folder", type=Path, default=ROOT/"planet")
    parser.add_argument("--jobs", type=int, default=5)
    args = parser.parse_args()
    with ProcessPoolExecutor(args.jobs) as pool:
        for key in args.cases:
            run(args.folder, key, pool)
