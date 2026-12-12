"""One-way shortwave heating sensitivity with iterated temperature and photolysis."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import numpy as np
from labs.concave.advanced import chemistry, coupled, dynamics, photodata, radiation
from experiments.ozone import feedback, instant
from experiments.ozone.adaptive import model
from experiments.profiles.collect import ROOT
from .dense import flux

PRIOR = ROOT/"models/initial.json"
CONTROL = {"fixed": (0., 5.), "all_heat": (1., 5.), "half_heat": (.5, 5.),
           "half_heat_fine": (.5, 2.5), "half_heat_coarse": (.5, 10.), "half_heat_single": (.5, 20.)}


def project(edges, state, source):
    src = np.asarray(source["edges"])
    density = np.asarray(source["columns_m2"])/np.diff(src)
    width = np.diff(edges)
    overlap = np.maximum(0., np.minimum(edges[1:, None], src[None, 1:])-
                         np.maximum(edges[:-1, None], src[None, :-1]))
    # Preserve the background in uncovered fractions of each destination cell.
    old = state["O3"]
    ozone = (overlap@density+(width-overlap.sum(1))*old)/width
    oxygen = state["O2"]-1.5*(ozone-old)
    if not (np.all(oxygen > 0) and np.all(ozone >= 0)):
        raise ValueError("Invalid oxygen exchange")
    return dict(state, O3=ozone, O2=oxygen)


def simulate(source, fraction, dt):
    c, z, w, temp, air, state = instant.initial(2)
    if source is not None:
        state = project(z, state, source)
    initial = state
    original = temp.copy()
    mechanism = chemistry.load_mechanism()
    solar = np.asarray(photodata.solar_spectrum(w)["solar_irradiance_W_m2_nm"])
    weight = coupled.spectral_weights(w)*radiation.PLANCK*radiation.LIGHT_SPEED/(w*1e-9)
    cv = 2.5*air*photodata.K_BOLTZMANN
    dz = np.diff(z)
    residuals, history = [], []
    energy = 0.

    def photo(x, t):
        lines = chemistry.emission_from_concentrations(x, t, mechanism=mechanism)
        emission = coupled.emission_spectrum(lines, w, len(t))[0]
        actinic = flux(c, z, w, t, air, x, solar, emission)
        j, _ = photodata.photolysis_rates(w, t, actinic, temperature_policy="clip",
                                         discontinuity_policy="one_sided", return_diagnostics=True)
        beta, _ = photodata.absorption_coefficients(w, t, x, temperature_policy="clip",
                                                   return_diagnostics=True)
        j["heating_K_s"] = fraction*((beta*actinic)@weight)/cv
        return j

    def advance(x, j, t, seconds):
        rates = {k: v for k, v in j.items() if k != "heating_K_s"}
        return chemistry.integrate_chemistry(x, t, rates, seconds, mechanism=mechanism,
                    temperature_policy="clip", rtol=c.chemistry_rtol)["concentrations_m3"]

    def diffuse(x):
        return dynamics.diffuse_column(x, z, air, c.eddy_diffusivity_m2_s, dt/2)["concentrations_m3"]

    def update(j):
        half = temp+j["heating_K_s"]*(dt/2)
        return photo(advance(start, j, half, dt/2), half)

    for i in range(round(20/dt)+1):
        history.append([i*dt, float(state["O3"]@dz)])
        if i*dt >= 20:
            break
        start = diffuse(state)
        j = feedback.fixed_point(photo(start, temp), update, residuals)
        heating = dt*j["heating_K_s"]
        state = diffuse(advance(start, j, temp+heating/2, dt))
        temp = temp+heating
        energy += float((cv*heating)@dz)
    a = coupled._element_columns(initial, z, mechanism)
    b = coupled._element_columns(state, z, mechanism)
    drift = max(abs(float((b[k]-v)/v)) for k, v in a.items() if v and k != "charge")
    balance = abs(float((cv*(temp-original))@dz)-energy)
    if drift > 1e-8 or not balance < 1e-6*max(1.,energy):
        raise ArithmeticError((drift, balance))
    return dict(edges=z.tolist(), initial=initial["O3"].tolist(), final=state["O3"].tolist(),
                history=history, residuals=residuals, max_element_drift=drift, dt_s=dt,
                heating_fraction=fraction, delta_temperature_K=(temp-original).tolist(),
                deposited_J_m2=energy, sensible_residual_J_m2=balance)


def run(task):
    name, directory = task
    path = directory/(name+".json")
    if path.exists():
        raise FileExistsError(path)
    if name in CONTROL:
        prior = None
        fraction, dt = CONTROL[name]
    else:
        prior = json.loads(PRIOR.read_bytes())[name]
        fraction, dt = .5, 5.
    r = simulate(prior, fraction, dt)
    model.write_new(path, dict(name=name, fields=r, sha256=model.canonical(r),
                               prior_sha256=model.canonical(prior)))
    print(name, max(r["delta_temperature_K"]), max(map(len, r["residuals"])), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT/"thermal")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--profiles", action="store_true")
    args = parser.parse_args()
    cases = json.loads(PRIOR.read_bytes()) if args.profiles else CONTROL
    with ProcessPoolExecutor(args.workers) as pool:
        list(pool.map(run, [(n, args.folder) for n in cases]))
