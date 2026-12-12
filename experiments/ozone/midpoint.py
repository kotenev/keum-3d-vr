"""Experimental composition predictor for the fixed 20 s clear-sky column only.

The half-step estimates photolysis, never replaces the initial chemistry state.
The original diffusion and stiff solver checks are retained. The transport
substeps are implicit Euler, so no order of the coupled method is assumed.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import platform

import numpy as np
import scipy

from labs.concave.advanced import chemistry, coupled, dynamics, photodata
from .campaign import BASE, model


def plan():
    original = model.read_plan(BASE)
    parameters = original["tasks"]["r1_height"]
    return dict(upstream_sha256=original["plan_sha256"], policy=original["policy"],
                runner_sha256=model.sha(Path(__file__).read_bytes()),
                tasks={f"mid_n{n}": dict(parameters, coupling_step_s=20/n)
                       for n in (1, 2, 4, 8, 16)},
                comparison="Same 140 cells, 20 s, composition at predicted chemistry midpoint",
                observational_validation=False)


def chemistry_step(state, dt, rates, integrate, predict=True):
    frozen = rates(state)
    if predict:
        trial = integrate(state, frozen, dt/2)
        frozen = rates(trial)
    return integrate(state, frozen, dt)


def simulate(parameters, predict=True):
    if parameters not in plan()["tasks"].values():
        raise ValueError("Only the registered static clear-sky case is supported")
    config = model.AlignedExperiment.from_dict(parameters)
    edges, waves = config.grids()
    ref = photodata.reference_atmosphere(edges, vertical_profile_policy=config.vertical_profile_policy)
    temp = np.asarray(ref["T_K"], float)
    air = np.asarray(ref["air_number_density_m3"], float)
    initial = {k: np.asarray(v, float).copy() for k, v in ref["concentrations_m3"].items()}
    mechanism = chemistry.load_mechanism()
    solar = np.asarray(photodata.solar_spectrum(waves)["solar_irradiance_W_m2_nm"], float)
    dt = config.coupling_step_s
    retries = []

    def rates(state):
        return model.backend._radiation_state(config, edges, waves, temp, air, state, solar,
                                              config.solar_elevation_deg, mechanism)[1]

    def integrate(state, photo, seconds):
        solved = chemistry.integrate_chemistry(state, temp, photo, seconds, mechanism=mechanism,
                    temperature_policy=config.temperature_policy, rtol=config.chemistry_rtol)
        retries.append(solved["diagnostics"]["retry_count"])
        return solved["concentrations_m3"]

    def diffuse(state):
        return dynamics.diffuse_column(state, edges, air, config.eddy_diffusivity_m2_s,
                                       dt/2)["concentrations_m3"]

    history = []
    state = initial
    for i in range(round(config.duration_s/dt)+1):
        history.append([i*dt, float(np.dot(state["O3"], np.diff(edges)))])
        print(dt, i*dt, history[-1][1], flush=True)
        if i*dt < config.duration_s:
            state = diffuse(chemistry_step(diffuse(state), dt, rates, integrate, predict))
    before = coupled._element_columns(initial, edges, mechanism)
    after = coupled._element_columns(state, edges, mechanism)
    drift = {k: float((after[k]-v)/max(abs(v), 1)) for k, v in before.items() if k != "charge"}
    return dict(parameters=parameters, runtime=dict(python=platform.python_version(),
                numpy=np.__version__, scipy=scipy.__version__), sources=coupled.source_binding()["sha256"],
                backend="predicted_midpoint" if predict else "frozen", edges=edges.tolist(),
                wavelengths_sha256=model.canonical(waves.tolist()), initial=initial["O3"].tolist(),
                final=state["O3"].tolist(), history=history, element_drift=drift,
                chemistry_retries=sum(retries))


def run(args):
    directory, name = args
    p = plan()
    model.require(p == json.loads((directory / "plan.json").read_bytes()), "Plan changed")
    path = directory / f"{name}.json"
    if not path.exists():
        data = simulate(p["tasks"][name])
        model.require(p == plan(), "Implementation changed during run")
        model.write_new(path, dict(plan=model.canonical(p), fields=data, sha256=model.canonical(data)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    p = plan()
    if not (args.directory / "plan.json").exists():
        model.write_new(args.directory / "plan.json", p)
    with ProcessPoolExecutor(args.workers) as pool:
        list(pool.map(run, [(args.directory, t) for t in reversed(p["tasks"])]))
