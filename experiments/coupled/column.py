"""One implicit radiation-chemistry midpoint per step with explicit energy accounting."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import numpy as np
from scipy.constants import Avogadro, Boltzmann
from labs.concave.advanced import dynamics
from experiments.continuum import linked, joint, audit
from experiments.concavity import energy
from . import light, kinetics, ROOT, save, sha, read

LEVELS = [2, 3, 4, 5, 6]
SURFACE = energy.GROUND_CAPACITY
REFERENCE = json.loads(energy.TABLE.read_bytes())["internal_J_mol"]
REFERENCE["O2star"] = REFERENCE["O2"] + 450000.


def design():
    sources = [Path(m.__file__) for m in (light, kinetics, joint, linked, light.infrared, light.projection)]
    sources += [Path(__file__), Path(__file__).with_name("adding.cpp"), energy.TABLE]
    return dict(levels=LEVELS, primary=[3, 4, 5, 6], additional="All levels and reserved L=7",
                grid="AFGL plus cloud interfaces, L subdivisions in z and wavelength, L steps over 20s, "
                     "L+2 Gauss points per hemisphere in both solar and thermal transfer",
                cloud="Frozen step24, prescribed 300s average secondary ion glow",
                gate="Unchanged POLICY for loss and final column. Separately report ground heating and OLR.",
                code={p.name: sha(p.read_bytes()) for p in sources})


def chemical_change(a, b):
    return sum((b[k]-a[k])*(u/Avogadro) for k, u in REFERENCE.items())


def atmosphere(z):
    ref = joint.photodata.reference_atmosphere(z, vertical_profile_policy="conservative")
    return (np.asarray(ref["T_K"]), np.asarray(ref["air_number_density_m3"]),
            {k: np.asarray(v) for k, v in ref["concentrations_m3"].items()})


def diffuse(x, z, air, seconds):
    return dynamics.diffuse_column(x, z, air, 10., seconds)["concentrations_m3"]


def step(config, spec, order, workers, z, t, air, state, ground, liquid, ice, mu, glow, dt):
    dz = np.diff(z)
    capacity = 2.5*air*Boltzmann*dz
    start = diffuse(state, z, air, dt/2)
    trial, tm, gm = start, t, ground
    residuals = []
    last = None
    for _ in range(10):
        rates, sw, emission = spec.short(config, z, tm, air, trial, liquid, ice, mu, glow, order, workers)
        lw = light.longwave(z, tm, air, trial, liquid, ice, gm, order)
        escape = trial["O2star"]*.02*dz*(450000./Avogadro)
        heat = np.diff(sw+lw)-escape
        surface = sw[0]+lw[0]-10*(gm-tm[0])
        heat[0] += 10*(gm-tm[0])
        half = kinetics.advance(start, tm, rates, dt/2)
        fresh = t + (heat*dt/2 - chemical_change(start, half)*dz)/capacity
        surface_half = ground + surface*dt/2/SURFACE
        delta_t = max(abs(fresh-tm).max(), abs(surface_half-gm))
        if last is not None:
            delta_j = max(abs(rates[k]-last[k]).max()/max(rates[k].max(), last[k].max(), 1.e-20)
                          for k in rates)
            residuals.append([float(delta_j), float(delta_t)])
            if delta_j <= 1.e-8 and delta_t <= 1.e-7:
                break
        trial, tm, gm, last = half, fresh, surface_half, rates
    else:
        raise ArithmeticError(residuals)
    reacted = kinetics.advance(start, tm, rates, dt)
    final = diffuse(reacted, z, air, dt/2)
    new_t = t + (heat*dt - chemical_change(start, reacted)*dz)/capacity
    new_g = ground + surface*dt/SURFACE
    external = (sw[-1]+lw[-1]-escape.sum())*dt
    stored = capacity@(new_t-t) + SURFACE*(new_g-ground) + chemical_change(state, final)@dz
    if not (abs(stored-external) < 1.e-3 and new_g > 0 and np.all(new_t > 0)):
        raise ArithmeticError(("Heat balance", stored-external))
    row = dict(external_J_m2=external, stored_J_m2=stored, residual_J_m2=stored-external,
               olr=-lw[-1], net_sw_top=sw[-1], sw_ground=sw[0], ground_K=new_g,
               emission_W_m2=emission, ozone_m2=final["O3"]@dz, residuals=residuals,
               j_ground=rates["J_O3_O2_O1D"][0])
    return final, new_t, new_g, row


def run(task):
    folder, level, workers = task
    plan = read("column.json")
    if plan != design() or level not in LEVELS + [7]:
        raise ValueError("Unexpected plan")
    config, base, seed, *_ = joint.instant.initial(2)
    z = joint.split(np.unique(np.r_[base, np.arange(0., 8001., 400.)]), level)
    waves = joint.split(seed, level)
    t, air, x = atmosphere(z)
    ground = t[0]
    initial, t0 = x, t.copy()
    liquid, ice = linked.paths(z)
    glow = {k: v/600. for k, v in audit.read("plasma/secondary.json")["photons_m2"].items()}
    spec = light.Spectrum(waves)
    history = []
    for i in range(level):
        x, t, ground, row = step(config, spec, level+2, workers, z, t, air, x, ground,
                                 liquid, ice, np.sin(np.deg2rad(35)), glow, 20./level)
        history.append(dict(row, time_s=(i+1)*20./level))
        print(level, i+1, row["ozone_m2"], row["residual_J_m2"], flush=True)
    elements = [joint.coupled._element_columns(v, z, kinetics.MECH) for v in (initial, x)]
    drift = max(abs(elements[1][k]/v-1) for k,v in elements[0].items() if v)
    summary = dict(level=level, edges=z.tolist(), initial=initial["O3"].tolist(), final=x["O3"].tolist(),
                   delta_temperature_K=(t-t0).tolist(), delta_ground_K=ground-t0[0],
                   max_element_drift=drift, dt=20./level, history=history, angles=2*(level+2),
                   waves=len(waves), native=spec.count, design=joint.model.canonical(plan))
    if drift > 1e-8 or plan != design():
        raise ArithmeticError("Inventory or design changed")
    save(folder/f"level_{level}.json", summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT/"column")
    parser.add_argument("--levels", type=int, nargs="+", default=LEVELS)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    if not (ROOT/"column.json").exists():
        save(ROOT/"column.json", design())
    with ProcessPoolExecutor(args.jobs) as pool:
        list(pool.map(run, [(args.folder, i, args.workers) for i in args.levels]))
