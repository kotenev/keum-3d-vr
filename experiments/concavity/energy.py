"""Experimental fixed-volume column. Integrate thermal, radiative and chemical stores."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from scipy.constants import Avogadro, Boltzmann, sigma
from labs.concave.advanced import chemistry, dynamics, photodata
from experiments.ozone import instant
from experiments.ozone.adaptive import coupled, fast_state, model
from .thermo import TABLE, ROOT

CASES = {"coarse": (10., 1.5, 450.), "base": (5., 1.5, 450.), "fine": (2.5, 1.5, 450.),
         "thin": (5., .75, 450.), "thick": (5., 3., 450.), "precursor": (5., 1.5, 490.)}
GROUND_CAPACITY = 200000.


def longwave(temp, ground, tau, order=12):
    """Absorption only, vertical optical depths bottom first. Black lower boundary."""
    x, w = np.polynomial.legendre.leggauss(order)
    mu = .5*(x+1)
    weights = w*mu
    trans = np.exp(-tau[:, None]/mu)
    emit = sigma*temp[:, None]**4*(1-trans)
    up = np.empty((len(temp)+1, order))
    down = np.zeros_like(up)
    up[0] = sigma*ground**4
    for i in range(len(temp)):
        up[i+1] = trans[i]*up[i]+emit[i]
    for i in reversed(range(len(temp))):
        down[i] = trans[i]*down[i+1]+emit[i]
    return (down-up)@weights


def simulate(dt, optical_depth, precursor):
    c, z, w, temp, air, state = instant.initial(2)
    c = SimpleNamespace(**dict(vars(c), direct_geometry="plane_parallel"))
    reference = json.loads(TABLE.read_bytes())["internal_J_mol"]
    reference["O2star"] = reference["O2"]+1000*precursor
    if state.keys() != reference.keys():
        raise ValueError("Incomplete energy table")
    start, t0 = state, temp.copy()
    ground = ground0 = temp[0]
    dz = np.diff(z)
    capacity = 2.5*air*Boltzmann*dz
    mechanism = chemistry.load_mechanism()
    solar = np.asarray(photodata.solar_spectrum(w)["solar_irradiance_W_m2_nm"])
    weight = coupled.spectral_weights(w)
    history = []

    def store(a, b):
        return sum((b[k]-a[k])*(u/Avogadro) for k, u in reference.items())*dz

    def diffuse(x):
        return dynamics.diffuse_column(x, z, air, c.eddy_diffusivity_m2_s, dt/2)["concentrations_m3"]

    def advance(x, j, t, seconds):
        return chemistry.integrate_chemistry(x, t, j, seconds, mechanism=mechanism,
                    temperature_policy="clip", rtol=c.chemistry_rtol)["concentrations_m3"]

    def power(x, t, surface):
        rad, j, lines, _, diag = fast_state(c, z, w, t, air, x, solar, c.solar_elevation_deg, mechanism)
        if diag["emission_outside_grid"]:
            raise ValueError("Unaccounted resolved emission")
        sw = (rad["down_flux_W_m2_nm"]-rad["up_flux_W_m2_nm"])@weight
        emission = sum(line["power_W_m3"] for line in lines)*dz
        short = rad["absorbed_W_m2_nm"]@weight-emission
        if abs(short.sum()+sw[0]-sw[-1]) > 1e-6:
            raise ArithmeticError("Shortwave budget")
        water = x["H2O"]*dz
        tau = optical_depth*(.5*air*dz/(air@dz)+.5*water/water.sum())
        lw = longwave(t, surface, tau)
        heat = short+np.diff(lw)
        exchange = 10*(surface-t[0])
        heat[0] += exchange
        # The unresolved Barth band escapes here, with no secondary absorption.
        escape = x["O2star"]*.02*dz*(precursor*1000/Avogadro)
        return j, heat-escape, sw[0]+lw[0]-exchange, dict(
            net_short=sw[-1], net_long=lw[-1], unresolved=-escape.sum(),
            resolved_emission=emission.sum(), sensible_exchange=exchange)

    steps = round(20/dt)
    for i in range(steps):
        initial = diffuse(state)
        trial, tm, gm = initial, temp, ground
        residuals = []
        last = None
        for _ in range(10):
            j, q, b, flux = power(trial, tm, gm)
            half = advance(initial, j, tm, dt/2)
            fresh = temp+(q*dt/2-store(initial, half))/capacity
            surface = ground+b*dt/2/GROUND_CAPACITY
            err_t = max(abs(fresh-tm).max(), abs(surface-gm))
            if last is not None:
                err_j = max(abs(j[k]-last[k]).max()/max(j[k].max(), last[k].max(), 1e-20) for k in j)
                residuals.append([float(err_j), float(err_t)])
                if err_j <= 1e-8 and err_t <= 1e-7:
                    break
            trial, tm, gm, last = half, fresh, surface, j
        else:
            raise ArithmeticError(residuals)
        reacted = advance(initial, j, tm, dt)
        state = diffuse(reacted)
        temp = temp+(q*dt-store(initial, reacted))/capacity
        ground += b*dt/GROUND_CAPACITY
        if not (np.isfinite(temp).all() and min(temp) > 0 and ground > 0):
            raise ArithmeticError("Temperature")
        history.append(dict(time_s=(i+1)*dt, ozone_m2=state["O3"]@dz,
                            flux_W_m2=flux, residuals=residuals))
        print(dt, optical_depth, precursor, history[-1]["time_s"], residuals[-1], flush=True)

    a, b = [coupled._element_columns(x, z, mechanism) for x in (start, state)]
    drift = max(abs(float((b[k]-v)/v)) for k, v in a.items() if v and k != "charge")
    external = sum(dt*r["flux_W_m2"][k] for r in history for k in ("net_short", "net_long", "unresolved"))
    stores = dict(chemical=store(start, state).sum(), gas=capacity@(temp-t0),
                  ground=GROUND_CAPACITY*(ground-ground0))
    residual = sum(stores.values())-external
    if not (abs(residual) < .001 and drift < 1e-8):
        raise ArithmeticError((residual, drift))
    return dict(dt_s=dt, tau=optical_depth, precursor_kJ_mol=precursor, history=history,
                delta_temperature_K=(temp-t0).tolist(), delta_ground_K=ground-ground0,
                edges=z.tolist(), initial=start["O3"].tolist(), final=state["O3"].tolist(),
                stores_J_m2=stores, external_J_m2=external, residual_J_m2=residual,
                max_element_drift=drift, n_streams=c.n_streams, wavelength_count=len(w))


def run(task):
    directory, name = task
    fields = simulate(*CASES[name])
    model.write_new(directory/f"{name}.json", dict(fields=fields, sha256=model.canonical(fields),
                    table=model.sha(TABLE.read_bytes()), code=model.sha(Path(__file__).read_bytes())))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT/"energy")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--cases", nargs="+", choices=CASES, default=list(CASES))
    args = parser.parse_args()
    with ProcessPoolExecutor(args.workers) as pool:
        list(pool.map(run, [(args.folder, k) for k in args.cases]))
