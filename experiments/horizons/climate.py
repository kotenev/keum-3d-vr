"""Seasonal, two-reservoir zonal energy balance and an external reanalysis comparison."""
import argparse
from pathlib import Path
import tempfile
import subprocess
import numpy as np
from scipy.io import netcdf_file
from scipy.linalg.lapack import dpttrf, dpttrs
from research_tools.atmosphere_convergence import analyze_sequence
from experiments.continuum.medium import FIT
from . import ROOT, sha, save
import json

AIR = ROOT/"air.sig995.mon.ltm.1991-2020.nc"
URL = "https://downloads.psl.noaa.gov/Datasets/ncep.reanalysis.derived/surface/"+AIR.name
HASH = "31e6f601fd8e1ecc0bd63e9907ae9e0f931fe675c397ab608abe191b15576619"
Q = json.loads(FIT.read_bytes())["kq"][1]
YEAR = 365.2422*86400
CA, CD = 4.e7, 2.e9
A, B, EXCHANGE = 210., 2., .8
KINDS = ("outside", "inverse", "inside")
GRIDS = (18, 36, 72, 144)
STEPS = (24, 48, 96, 192)


def reference():
    if sha(AIR.read_bytes()) != HASH:
        raise ValueError("Check NOAA input")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"classic.nc"
        subprocess.run(["nccopy", "-k", "classic", AIR, path], check=True)
        with netcdf_file(path, mmap=False) as data:
            t = data.variables["air"]
            if t.units != b"degC" or t.shape != (12, 73, 144) or t.dimensions != ("time", "lat", "lon"):
                raise ValueError("Unexpected temperature")
            if not (data.variables["valid_yr_count"][:].min() == 30 and np.max(abs(t[:])) < 100):
                raise ValueError("Missing data")
            return data.variables["lat"][:].astype(float)[::-1], t[:].mean(-1, dtype=float)[:, ::-1]


def insolation(x, steps, kind, nodes=48):
    """Integrate over the sunlit part of the hour-angle interval (circular orbit)."""
    if kind not in KINDS:
        raise ValueError(kind)
    q = {"inverse": Q, "outside": 0., "inside": .57*17/29}[kind]
    phase = 2*np.pi*((np.arange(steps)+.5)/steps-79.5/365.2422)
    s = np.sin(np.deg2rad(23.4393))*np.sin(phase[:, None])
    a, b = s*x, np.sqrt((1-s*s)*(1-x*x))
    arc = np.full_like(a, np.pi) if kind == "inside" else np.arccos(np.clip((q-a)/b, -1, 1))
    v, w = np.polynomial.legendre.leggauss(nodes)
    sun = np.zeros_like(arc)
    for h, wt in zip(v, w):
        mu = a+b*np.cos(.5*(1+h)*arc)
        num = 1-q*mu if kind == "inside" else np.maximum(mu-q, 0)
        sun += wt*num/(1+q*q-2*q*mu)**1.5
    sun *= arc/(2*np.pi)
    return 340.25*sun/sun.mean(axis=1, keepdims=True)


def simulate(n, steps, years, diffusivity=.55, initial=14., albedo=.29, forcing=0.):
    """Implicit midpoint diffusion, radiation and ocean exchange. Extrapolate ice to midpoint."""
    edges = np.linspace(-1., 1., n+1)
    x = .5*(edges[1:]+edges[:-1])
    solar = np.stack([insolation(x, steps, k) for k in KINDS], axis=2)
    dt = YEAR/steps
    d = diffusivity*(1-edges**2)*(n/2)**2
    exchange = EXCHANGE/(1+.5*dt*EXCHANGE/CD)
    diag, off, info = dpttrf(2*CA/dt+B+exchange+d[1:]+d[:-1], -d[1:-1])
    if info:
        raise ArithmeticError(info)
    t = np.full((n, len(KINDS)), float(initial))
    deep = prev = t
    bare = albedo+.08*(1.5*x[:, None]**2-.5)
    trajectory = []
    worst = 0.
    for year in range(years):
        start, bottom = t, deep
        annual = np.zeros((steps, n, len(KINDS)))
        budget = np.zeros_like(t)
        cover = np.zeros_like(t)
        for i, light in enumerate(solar):
            ice = .5-.5*np.tanh((1.5*t-.5*prev+10.)/3.)
            heating = light*(1-bare-(.60-bare)*ice)-A+forcing
            mid, info = dpttrs(diag, off, heating+(2*CA/dt)*t+exchange*deep)
            if info:
                raise ArithmeticError(info)
            prev, t = t, 2*mid-t
            deep = deep+dt*exchange/CD*(mid-deep)
            annual[i] = mid
            budget += heating-B*mid
            cover += ice
        net = budget.mean(0)/steps
        storage = (CA*(t-start)+CD*(deep-bottom)).mean(0)/YEAR
        residual = np.max(abs(storage-net))
        if not (residual < 1.e-8 and np.max(abs(t)) < 100 and np.max(abs(deep)) < 100):
            raise ArithmeticError(("energy budget", residual))
        worst = max(worst, residual)
        drift = np.maximum(abs(t-start), abs(deep-bottom)).max(0)
        trajectory.append(np.stack((annual.mean((0, 1)), deep.mean(0), net, cover.mean(0)/steps, drift)))
    return x, annual, np.array(trajectory), float(worst)


def monthly(annual, x, lat):
    # Fractional overlap of uniform time steps and calendar months.
    days = np.r_[0., np.cumsum([31,28.2422,31,30,31,30,31,31,30,31,30,31])]
    ts = np.linspace(0, days[-1], len(annual)+1)
    w = np.maximum(0., np.minimum(days[1:, None], ts[1:])-np.maximum(days[:-1, None], ts[:-1]))
    months = (w/w.sum(1, keepdims=True)) @ annual
    return np.stack([np.interp(np.sin(np.deg2rad(lat)), x, m) for m in months])


def run(output, years=2400):
    grids = GRIDS if years == 600 else GRIDS+(288, 576)
    lat, observed = reference()
    weights = np.diff(np.sin(np.deg2rad(np.r_[-90., (lat[1:]+lat[:-1])/2, 90.])))
    configs = {f"n{n}_s{s}": (n, s, {}) for n, s in
               [(n, 96) for n in grids]+[(144, s) for s in STEPS]}
    for key, args in dict(cold=dict(initial=-45.), hot=dict(initial=35.), low_D=dict(diffusivity=.4),
                          high_D=dict(diffusivity=.7), dark=dict(albedo=.27), bright=dict(albedo=.31),
                          extra=dict(forcing=4.)).items():
        configs[key] = (72, 48, args)
    configs["baseline"] = (72, 48, {})
    fields = dict(lat=lat, observed=observed)
    rows = {}
    for key, (n, s, args) in configs.items():
        x, last, traj, worst = simulate(n, s, years, **args)
        fields[key+"_years"] = traj
        fields[key+"_cycle"] = last
        group = {}
        for j, kind in enumerate(KINDS):
            t, deep, net, ice, drift = traj[-1, :, j]
            pred = monthly(last[:, :, j], x, lat)
            delta = pred-observed
            rmse = np.sqrt(np.average((delta**2).mean(0), weights=weights))
            group[kind] = dict(surface_C=t, ocean_C=deep, net_W_m2=net, ice=ice,
                               max_drift_K_year=drift, rmse_K=rmse,
                               periodic=bool(drift < 1.e-4 and abs(net) < .001))
        rows[key] = dict(n=n, steps=s, options=args, worst_closure_W_m2=worst, results=group)
        print(key, [(k, round(v["surface_C"], 4), round(v["rmse_K"], 4)) for k, v in group.items()], flush=True)
    diagnostics = {}
    for kind in KINDS:
        for metric in ("surface_C", "rmse_K", "ice"):
            for name, levels, keys in (("space", GRIDS, [f"n{n}_s96" for n in GRIDS]),
                                       ("time", STEPS, [f"n144_s{s}" for s in STEPS])):
                vals = [float(rows[k]["results"][kind][metric]) for k in keys]
                diagnostics[f"{kind}_{metric}_{name}"] = analyze_sequence(levels, vals)
            if years != 600:
                vals = [float(rows[f"n{n}_s96"]["results"][kind][metric]) for n in grids]
                diagnostics[f"{kind}_{metric}_extended"] = analyze_sequence(grids, vals)
                diagnostics[f"{kind}_{metric}_fine"] = analyze_sequence(grids[-4:], vals[-4:])
    output.mkdir(exist_ok=True, parents=True)
    with (output/"climate.npz").open("xb") as f:
        np.savez_compressed(f, **fields)
    save(output/"climate.json", dict(years=years, source=URL, sha256=HASH, rows=rows,
         fields=["surface_C", "ocean_C", "net_W_m2", "ice", "max_drift_K_year"],
         kinds=KINDS, diagnostics=diagnostics))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT)
    parser.add_argument("--years", type=int, choices=[600, 2400], default=2400)
    args = parser.parse_args()
    run(args.folder, args.years)
