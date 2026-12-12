"""Land-ocean seasonal maps, periodic initialization and a finite forcing pulse."""
from pathlib import Path
import subprocess
import tempfile
import argparse
import numpy as np
from scipy.io import netcdf_file
from scipy.sparse import coo_matrix, diags
from scipy.sparse.linalg import splu
from . import ROOT, sha, save
from .audit import overlap
from .climate import AIR, HASH, A, B, EXCHANGE, CD, KINDS, YEAR, insolation

LAND = ROOT/"land.nc"
LAND_URL = "https://downloads.psl.noaa.gov/Datasets/ncep.reanalysis/surface/land.nc"
LAND_HASH = "ae490b5215ecaf1f2b56b7d9c8a700e8bb21aea32ef1073c304ad8a45efb58f9"


def load(path, key, digest):
    if sha(path.read_bytes()) != digest:
        raise ValueError(path)
    with tempfile.TemporaryDirectory() as tmp:
        classic = Path(tmp)/"data.nc"
        subprocess.run(["nccopy", "-k", "classic", path, classic], check=True)
        with netcdf_file(classic, mmap=False) as data:
            np.testing.assert_array_equal(data.variables["lat"][:], np.arange(90., -91., -2.5))
            np.testing.assert_array_equal(data.variables["lon"][:], np.arange(0., 360., 2.5))
            return data.variables[key][:, ::-1].astype(float)


def inputs(n):
    src = np.sin(np.deg2rad(np.r_[-90., np.arange(-88.75, 90., 2.5), 90.]))
    lat = np.sin(np.linspace(-np.pi/2, np.pi/2, n+1))
    # Both longitude grids start at the western edge of NOAA cell zero (-1.25 degrees).
    y = overlap(lat, src)
    x = overlap(np.linspace(0., 1., 2*n+1), np.linspace(0., 1., 145))
    mask = load(LAND, "land", LAND_HASH)[0]
    if not np.all((mask == 0) | (mask == 1)):
        raise ValueError("Invalid land mask")
    return y @ mask @ x.T, y @ load(AIR, "air", HASH) @ x.T


def operator(n, diffusivity=.55):
    phi = np.linspace(-np.pi/2, np.pi/2, n+1)
    area = np.repeat(np.diff(np.sin(phi))*np.pi/n, 2*n)
    ids = np.arange(2*n*n).reshape(n, 2*n)
    east = 1/np.cos(.5*(phi[1:]+phi[:-1]))
    north = np.cos(phi[1:])
    north[-1] = 0.
    lap = 0
    for axis, weight in ((0, north), (1, east)):
        i, j = ids.ravel(), np.roll(ids, -1, axis).ravel()
        w = diffusivity*np.repeat(weight, 2*n)
        lap += coo_matrix((np.r_[w, w, -w, -w], (np.r_[i, j, i, j], np.r_[i, j, j, i]))).tocsc()
    return area, lap


def simulate(n, steps=48, duration=300, theta=.55):
    if steps % 12 or duration < 101:
        raise ValueError("Full seasons and recovery required")
    land, obs = inputs(n)
    area, lap = operator(n)
    weights = area/area.sum()
    frac = land.ravel()
    heat = 1.5e7*frac+8.e7*(1-frac)
    dt = YEAR/steps
    k = EXCHANGE/(1+theta*dt*EXCHANGE/CD)
    exchange = k*(1-frac)
    solver = splu(lap+diags(area*(heat/(theta*dt)+B+exchange), format="csc"))
    x = np.sin((np.arange(n)+.5)*np.pi/n-np.pi/2)
    bare = .29+.08*(1.5*np.repeat(x, 2*n)**2-.5)
    light = np.stack([insolation(x, steps, kind) for kind in KINDS], axis=2)
    light = np.repeat(light, 2*n, axis=1)
    light *= 340.25/np.einsum("sik,i->sk", light, weights)[:, None, :]
    base, h, ocean, w = [a[:, None] for a in (bare, heat/(theta*dt), exchange, area)]
    t = np.full((len(area), len(KINDS)), 14.)
    prev = deep = t
    cycle = np.empty_like(light)
    worst = 0.

    def year(forcing):
        nonlocal t, prev, deep, worst
        old, bottom = t, deep
        total = np.zeros_like(t)
        for i, sun in enumerate(light):
            ice = .5-.5*np.tanh((t+theta*(t-prev)+10.)/3.)
            heating = sun*(1-base-(.60-base)*ice)-A+forcing
            mid = solver.solve(w*(heating+h*t+ocean*deep))
            cycle[i] = mid
            prev, t = t, t+(mid-t)/theta
            deep = deep+dt*k/CD*(mid-deep)
            total += heating-B*mid
        net = weights @ total/steps
        storage = weights @ (heat[:, None]*(t-old)+CD*(1-frac[:, None])*(deep-bottom))/YEAR
        residual = np.max(abs(storage-net))
        if not (residual < 1.e-8 and np.max(abs(t)) < 100):
            raise ArithmeticError("Climate closure")
        worst = max(worst, residual)
        return net

    for j in range(250):
        start, bottom, prior = t, deep, prev
        net = year(0.)
        drift = max(np.max(abs(t-start)), np.max(abs(prev-prior)), np.max(abs(deep-bottom)))
        if drift < 1.e-8 and np.max(abs(net)) < 1.e-7:
            break
        # Solve the forced deep recurrence for its periodic starting value.
        deep = bottom+(deep-bottom)/(-np.expm1(steps*np.log1p(-dt*k/CD)))
    else:
        raise ArithmeticError("Periodic iteration did not converge")
    edges = np.r_[0., np.cumsum([31,28.2422,31,30,31,30,31,31,30,31,30,31])]
    ts = np.linspace(0, edges[-1], steps+1)
    dt_month = np.maximum(0., np.minimum(edges[1:, None], ts[1:])-np.maximum(edges[:-1, None], ts[:-1]))
    monthly = np.einsum("ms,sik->mik", dt_month/dt_month.sum(1, keepdims=True), cycle)
    delta = monthly-obs.reshape(12, -1, 1)
    rmse = np.sqrt(weights @ (delta**2).mean(0))
    baseline = weights @ monthly.mean(0)
    mean = weights @ cycle.mean(0)
    maps = monthly.reshape(12, n, 2*n, -1)
    series = []
    for i in range(duration):
        net = year(4. if i < 100 else 0.)
        series.append([weights @ cycle.mean(0)-mean, net])
    series = np.array(series)
    return dict(n=n, steps=steps, iterations=j+1, drift=drift, worst_W_m2=worst,
                surface_C=baseline.tolist(), rmse_K=rmse.tolist(),
                warming100_K=series[99, 0].tolist(), remaining_K=series[-1, 0].tolist()), dict(
                land=land, observed=obs, monthly=maps, series=series)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT)
    parser.add_argument("--levels", type=int, nargs="+", default=[12,24,36,48,72])
    parser.add_argument("--steps", type=int, default=48)
    parser.add_argument("--theta", type=float, choices=[.5,.55], default=.55)
    args = parser.parse_args()
    folder = args.folder
    folder.mkdir(exist_ok=True, parents=True)
    for n in args.levels:
        summary, data = simulate(n, steps=args.steps, theta=args.theta)
        print(summary, flush=True)
        with (folder/f"season_{n}.npz").open("xb") as f:
            np.savez_compressed(f, **data)
        save(folder/f"season_{n}.json", dict(summary, land=LAND_URL, sha256=LAND_HASH, kinds=KINDS))
