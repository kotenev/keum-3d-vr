"""Iterated photolysis at the chemistry midpoint, with strict failure on nonconvergence."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import argparse

import numpy as np
from research_tools import atmosphere_carbon_chamber as chamber
from .adaptive import DEFAULT, bind, fast_state, midpoint, model

TOL = 1e-8


def fixed_point(seed, update, history, tol=TOL, limit=8):
    """Residual per channel in infinity norm, absolute rate floor 1e-20/s."""
    current = seed
    residuals = []
    for _ in range(limit):
        fresh = update(current)
        if not current or fresh.keys() != current.keys():
            raise ValueError("Missing or unexpected photolysis channel")
        worst = 0.
        for k, v in fresh.items():
            a, b = np.asarray(current[k]), np.asarray(v)
            if (a.shape != b.shape or not np.isfinite(a).all() or not np.isfinite(b).all()
                    or np.min(a) < 0 or np.min(b) < 0):
                raise ValueError("Invalid photolysis rates")
            worst = max(worst, float(np.max(abs(a-b))/max(np.max(b), np.max(a), 1e-20)))
        residuals.append(worst)
        if worst <= tol:
            history.append(residuals)
            return current
        current = fresh
    raise ArithmeticError(f"Unresolved radiation feedback {residuals}")


def column(step):
    p = dict(midpoint.plan()["tasks"]["mid_n4"], coupling_step_s=step)
    history = []

    def advance(state, dt, rates, integrate, predict):
        def update(j):
            return rates(integrate(state, j, dt/2))
        return integrate(state, fixed_point(rates(state), update, history), dt)

    local = SimpleNamespace(AlignedExperiment=model.AlignedExperiment, canonical=model.canonical,
                            backend=SimpleNamespace(_radiation_state=fast_state))
    simulate = bind(midpoint.simulate, model=local, chemistry_step=advance)
    data = simulate(p)
    data.update(backend="implicit_midpoint_rates", residuals=history, tolerance=TOL)
    return data


def reactor(step):
    p = chamber.validate_parameters({"coupling_step_s": step})
    history, checks = [], []
    waves, weights = chamber.quadrature(p["spectral_max_segment_nm"])
    prepared = chamber.prepare_optics(p, waves)

    def advance(state, temp, rates, dt, **kw):
        mech = kw["mechanism"]
        edges, air, _ = chamber.initial_state(p, mech)

        def update(j):
            trial = chamber.chemistry.integrate_chemistry(state, temp, j, dt/2, **kw)
            new, detail, _ = chamber.radiation_state(p, edges, air, trial["concentrations_m3"],
                                                      mech, waves, weights, prepared)
            checks.append(detail)
            return new
        return chamber.chemistry.integrate_chemistry(
            state, temp, fixed_point(rates, update, history), dt, **kw)

    interface = SimpleNamespace(**{**vars(chamber.chemistry), "integrate_chemistry": advance})
    run = bind(chamber.run_chamber, chemistry=interface)(p)
    checks.extend(row["radiation"] for row in run["history"])
    dz = np.diff(run["grid"]["z_edges_m"])
    columns = {k: float(np.asarray(v) @ dz) for k, v in run["concentrations_m3"].items()}
    budgets = dict(
        maximum_element_column_relative_drift=max(map(abs, run["relative_element_column_drift"].values())),
        maximum_transport_relative_budget_residual=max(abs(d["relative_residual"])
            for row in run["transport_diagnostics"] for d in row.values()),
        maximum_radiation_closure_relative_residual=max(d["radiation_closure_relative_residual"] for d in checks),
        maximum_HCHO_photolysis_absorption_overshoot=max(d["HCHO_branch_budget_overshoot"] for d in checks))
    for k, bound in chamber.CRITERIA.items():
        model.require(budgets[k] <= bound, k)
    return dict(parameters=p, channels=run["evaluated_photolysis_channels"], species=run["species_count"],
                reactions=run["reaction_count"], mechanism=run["mechanism_sha256"],
                final_columns_m2=columns, budgets=budgets, residuals=history, tolerance=TOL,
                observational_validation=False, full_atmosphere_photochemistry_complete=False)


def run(args):
    folder, kind, step = args
    path = folder / f"{kind}_{step}.json"
    code = model.sha(Path(__file__).read_bytes())
    if not path.exists():
        fields = {"column": column, "reactor": reactor}[kind](step)
        model.require(code == model.sha(Path(__file__).read_bytes()), "Changed code")
        model.write_new(path, dict(code=code, sha256=model.canonical(fields), fields=fields))
    print(path, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=DEFAULT)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    with ProcessPoolExecutor(args.workers) as pool:
        list(pool.map(run, [(args.folder, k, t) for k, steps in
                      [("column", (2.5, 5, 10, 20)), ("reactor", (2.5, 5, 10, 20))] for t in steps]))
