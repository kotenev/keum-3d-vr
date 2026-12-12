"""Matched horizontal and vertical refinement with common-volume diagnostics."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from experiments.continuum import weather
from experiments.continuum.joint import bind
from . import ROOT, sha, save, read

LEVELS = [3, 4, 5, 6, 7, 8]
CASES = [(i, 1.) for i in LEVELS] + [(4, .5), (4, 2.)]


def partition(t, vapor, liquid, ice, p):
    # The all-vapour candidate satisfies enthalpy exactly. Only bisect wet cells.
    water = vapor + liquid + ice
    a = t - (weather.LV * (liquid + ice) + weather.LF * ice) / weather.CP
    trial = np.clip(a, 123., 332.)
    cold = np.clip((273.15 - trial)/20., 0, 1)
    es = ((1-cold)*weather.saturation_vapour_pressure(trial)
          + cold*weather.saturation_vapour_pressure(np.minimum(trial, 273.15), "ice"))
    active = (water > .622*es/(p-es)) | (a < 123.) | (a > 332.)
    state = a, water, np.zeros_like(t), np.zeros_like(t)
    if active.any():
        subset = [x[active] for x in (t, vapor, liquid, ice, np.broadcast_to(p, t.shape))]
        for x, y in zip(state, weather.partition(*subset)):
            x[active] = y
    return state


def coarse(a, level):
    # Exact block means, with no interpolation or extrapolation across the lids.
    return a.reshape(*a.shape[:-3], 8, level, 12, level, 12, level).mean(axis=(-5, -3, -1))


def design():
    return dict(levels=LEVELS, dt=1., duration=1200, side_m=12000, height_m=8000,
                grids="12L x 12L x 8L, uniform spacing 1000/L m, IR exchange 120 s",
                time_controls=[[4, .5], [4, 2.]], metrics=["liquid_kg_m2", "ice_kg_m2",
                    "rain_kg_m2", "precip_kg_m2", "olr", "peak_w"],
                field="Density weighted cloud water, ice and rain, 12x12x8, every 120 s",
                gate="Fixed ozone POLICY order and GCI checks on each scalar across all levels, "
                     "plus last relative L1 difference of each space-time mass field below 5 percent.",
                driver=sha(Path(__file__).read_bytes()), physics=sha(Path(weather.__file__).read_bytes()))


def stem(level, dt):
    return f"box_{level}_{int(1000*dt)}"


def run(task):
    folder, level, dt = task
    grid = dict(DZ=1000./level, VERTICAL=8*level)
    simulate = bind(weather.simulate, exchange=bind(weather.exchange, **grid),
                    partition=partition, **grid)
    result, frames = simulate(12*level, dt, 120, True)
    edges = np.linspace(0., 8000., 8*level+1)
    p = 101480*(1-.0065*edges/300.)**(weather.GRAV/(weather.RD*.0065))
    rho = -np.diff(p)/(weather.GRAV*grid["DZ"])
    mass = np.stack([coarse(frame[5:8]*rho[:, None, None], level) for frame in frames])
    for i, key in enumerate(("liquid_kg_m2", "ice_kg_m2", "rain_kg_m2")):
        np.testing.assert_allclose(mass[:, i].mean((1, 2, 3))*8000.,
                                   [r[key] for r in result["history"]], rtol=2e-7, atol=1e-10)
    path = folder / stem(level, dt)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".npz").open("xb") as f:
        np.savez_compressed(f, mass_kg_m3=mass)
    save(path.with_suffix(".json"), dict(result, level=level, design=design(),
                                        sha256=sha(path.with_suffix(".npz").read_bytes())))
    print(level, dt, result["history"][-1], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT / "mesh")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--levels", nargs="+", type=int)
    args = parser.parse_args()
    if not (ROOT / "mesh.json").exists():
        save(ROOT / "mesh.json", design())
    if design() != read("mesh.json"):
        raise ValueError("Stale cloud design")
    jobs = [(args.folder, i, dt) for i, dt in CASES if not args.levels or i in args.levels]
    with ProcessPoolExecutor(args.workers) as pool:
        list(pool.map(run, jobs))
