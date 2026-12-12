"""Isolate spatial discretization of mixed-phase physics from uncertainty in resolved winds."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import argparse
import numpy as np
from experiments.continuum import weather
from . import mesh, ROOT, sha, save, read


def design():
    return dict(levels=mesh.LEVELS, dt=1., duration=48, side_m=2400., height_m=1600.,
                grids="12L x 12L x 8L, mixed cloud at rest, open lower sediment boundary",
                metrics=["liquid", "ice", "rain", "fallout"], gate=mesh.design()["gate"],
                driver=sha(Path(__file__).read_bytes()), mesh=mesh.design()["driver"])


def simulate(level):
    n, nz = 12*level, 8*level
    dz = 1600./nz
    z = (np.arange(nz)[:, None, None]+.5)/nz
    a = 2*np.pi*(np.arange(n)+.5)/n
    pattern = np.cos(a)[:, None]*np.cos(a)
    t = 263.15+2.5*(1-2*z)+pattern
    p = 75000.*np.exp(-weather.GRAV*z*1600./(weather.RD*263.15))
    rho = p/(weather.RD*263.15)
    fraction = (273.15-t)/20.
    es = ((1-fraction)*weather.saturation_vapour_pressure(t)
          + fraction*weather.saturation_vapour_pressure(t, "ice"))
    q = .622*es/(p-es)
    mass = .0016*(1+.15*pattern)
    liquid = mass*(1-fraction)
    ice = mass*fraction
    rain = .0002*(1-z)*(1+.2*pattern)
    fallout = np.zeros_like(pattern)
    dt = design()["dt"]
    initial = float(((q+liquid+ice+rain)*rho).sum()*dz/n**2)
    heat0 = ((weather.CP*t + weather.LV*q - weather.LF*ice)*rho).sum()*dz/n**2
    frames = []
    ice_out = 0.
    for i in range(1, design()["duration"]+1):
        t, q, liquid, ice = weather.partition(t, q, liquid, ice, p)
        auto = np.maximum(0., liquid-.00035)*(-np.expm1(-dt/300.))
        liquid -= auto
        rain += auto
        for tracer, speed in ((ice, .35), (rain, 5.)):
            if speed*dt >= dz:
                raise ArithmeticError("Sedimentation CFL")
            fall = rho*tracer*speed*dt
            fallout += fall[0]
            if tracer is ice:
                ice_out += fall[0].mean()
            tracer[:-1] += (fall[1:]-fall[:-1])/(rho[:-1]*dz)
            tracer[-1] -= fall[-1]/(rho[-1]*dz)
        if i % 8 == 0:
            frames.append(mesh.coarse(np.stack((liquid, ice, rain))*rho, level))
    heat = ((weather.CP*t + weather.LV*q - weather.LF*ice)*rho).sum()*dz/n**2
    budget = float(((q+liquid+ice+rain)*rho).sum()*dz/n**2)+fallout.mean()
    drift = budget/initial-1
    heat_drift = (heat-weather.LF*ice_out)/heat0-1
    if max(abs(drift), abs(heat_drift)) > 1e-10 or min(q.min(), liquid.min(), ice.min(), rain.min()) < 0:
        raise ArithmeticError("Microphysical budget")
    values = [float((v*rho).sum()*dz/n**2) for v in (liquid, ice, rain)] + [float(fallout.mean())]
    row = dict(level=level, water_drift=drift, enthalpy_drift=heat_drift,
               kg_m2=dict(zip(design()["metrics"], values, strict=True)))
    return row, np.stack(frames)


def run(task):
    folder, level = task
    result, mass = simulate(level)
    file = folder / f"level_{level}.npz"
    with file.open("xb") as f:
        np.savez_compressed(f, mass_kg_m3=mass)
    save(file.with_suffix(".json"), dict(result, sha256=sha(file.read_bytes())))
    print(result, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT/"mixed")
    args = parser.parse_args()
    args.folder.mkdir(parents=True, exist_ok=True)
    if not (ROOT/"mixed.json").exists():
        save(ROOT/"mixed.json", design())
    if read("mixed.json") != design():
        raise ValueError("Stale microphysics design")
    with ProcessPoolExecutor(2) as pool:
        list(pool.map(run, [(args.folder, i) for i in mesh.LEVELS]))
