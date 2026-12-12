"""Audit saved ozone fields, analyze refinement along separate axes and a diagonal."""
import argparse
from decimal import localcontext
import json
import math
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares

from research_tools import atmosphere_convergence as convergence
from research_tools import independent_ozone_knot_audit as independent
from research_tools import atmosphere_ozonesonde_coordinates as coords
from research_tools.independent_ozone_continuous_profile import linear_combination_norm
from . import campaign, midpoint, refine, sensitivity, radiative
from .campaign import BASE, OUTPUT, model

require = model.require


def columns(data):
    with localcontext() as ctx:
        ctx.prec = 80
        start, end = [independent.column(data["edges"], data[key]) for key in ("initial", "final")]
        history = data["history"]
        for value, row in ((start, history[0]), (end, history[-1])):
            require(math.isclose(float(value), row[1], rel_tol=2e-14), "Column/history mismatch")
        return {"column": end, "loss": start-end}


def read_run(path, plan, name, physical, predictor):
    entry = json.loads(path.read_bytes())
    data = entry["fields"]
    require(entry["plan"] == model.canonical(plan) and entry["sha256"] == model.canonical(data),
            "Profile or plan changed")
    params = plan["tasks"][name]
    require(data["parameters"] == params and data["sources"] == physical["physical_sources"]["sha256"],
            "Physics or parameters differ")
    if predictor:
        require(data["backend"] == "predicted_midpoint", "Wrong predictor")
    else:
        require(data["backend"]["source_sha256"] ==
                physical["sources_sha256"]["research_tools/atmosphere_knot_aligned.py"], "Wrong solver")
    config = model.AlignedExperiment.from_dict(params)
    edges, waves = config.grids()
    require(edges.tolist() == data["edges"] and model.canonical(waves.tolist()) == data["wavelengths_sha256"],
            "Spatial or spectral mesh differs")
    initial = model.photodata.reference_atmosphere(edges, vertical_profile_policy="conservative")
    require(np.allclose(initial["concentrations_m3"]["O3"], data["initial"], rtol=2e-14, atol=0),
            "Wrong initial profile")
    n = round(config.duration_s / config.coupling_step_s)
    require(len(data["history"]) == n+1 and all(math.isclose(t, i*config.coupling_step_s, abs_tol=1e-12)
            and math.isfinite(c) and c >= 0 for i, (t, c) in enumerate(data["history"])), "Bad time history")
    require(set(data["element_drift"]) == {"C", "N", "O", "H"} and
            max(map(abs, data["element_drift"].values())) <= 1e-8, "Element budget failed")
    columns(data)
    return data


def load(directory):
    upstream = model.read_plan(BASE)
    runs, hashes = {}, {}
    for folder, module in (("", campaign), ("midpoint", midpoint), ("refine", refine),
                           ("sensitivity", sensitivity), ("radiative", radiative)):
        p = module.plan()
        require(p == json.loads((directory / folder / "plan.json").read_bytes()), "Unexpected plan")
        for name in p["tasks"]:
            path = directory / folder / f"{name}.json"
            runs[name] = read_run(path, p, name, upstream, module in (midpoint, sensitivity, radiative))
            hashes[name] = model.sha(path.read_bytes())
    # Validate the original full exports, not just their rounded summary columns.
    parity = {}
    for name in upstream["tasks"]:
        data = campaign.extract(model.load(BASE, name))
        hashes[name] = model.sha((BASE/"receipts"/f"{name}.json").read_bytes())
        runs[name] = data
        if name in ("r1_height", "r2_height"):
            other = runs[f"z{name[1]}_n8"]
            require(other["parameters"] == data["parameters"], "Replication conditions differ")
            parity[name] = abs(float(columns(data)["column"] - columns(other)["column"]))
            require(parity[name] <= 1e-10 * float(columns(data)["column"]), "Replication differs")
    return runs, hashes, parity


def sequence(levels, values):
    with localcontext() as ctx:
        ctx.prec = 65
        check = independent.diagnose(levels, values, convergence.POLICY)
    primary = convergence.analyze_sequence(levels, list(map(float, values)))
    require(primary["reason"] == check["reason"] and
            primary["conditional_convergence_gate_passed"] == check["gate_passed"], "Gate disagreement")
    if check["observed_orders"]:
        require(np.allclose(check["observed_orders"], [t["observed_order"] for t in primary["triplets"]],
                            rtol=2e-6, atol=0), "Orders disagree")
    return dict(levels=levels, values_m2=list(map(float, values)), orders=check["observed_orders"],
                spread=check["order_spread_relative"], floor_m2=check["difference_noise_floor_m2"],
                differences_m2=check["decimal_spatial_differences_m2"], reason=check["reason"],
                passed=check["gate_passed"], gci_relative=check["conditional_gci_relative"]
                if check["gate_passed"] else None)


def fit_limit(steps, loss):
    """Fit L(dt)=a+b*dt**p to all four fine samples. Diagnostics only."""
    dt = 20/np.array(steps, float)
    values = np.array(loss, float)
    scale = abs(values[-1]-values[0])
    require(scale > 0, "Degenerate series")
    y = (values-values[-1])/scale
    fit = least_squares(lambda x: x[0]+x[1]*(dt/dt[0])**x[2]-y, [0.1, -1, 1.5],
                        bounds=([-np.inf, -np.inf, .001], [np.inf, np.inf, 10.]), gtol=1e-13)
    require(fit.success, "Fit failed")
    return {"limit_loss_m2": float(values[-1]+scale*fit.x[0]), "order": float(fit.x[2]),
            "max_residual_m2": float(scale*max(abs(fit.fun)))}


def profile_change(first, second):
    """Integrate change since t=0 before comparing grids; avoid initial L1 dominance."""
    profiles = [{"edges": r["edges"], "values": r[key]} for r in (first, second)
                for key in ("initial", "final")]
    delta = linear_combination_norm(profiles, [1, -1, -1, 1])
    fine = linear_combination_norm(profiles[2:], [1, -1])
    signed = float(columns(first)["loss"]-columns(second)["loss"])
    require(math.isclose(signed, delta["signed_integral_m2"], rel_tol=1e-12, abs_tol=1e-7),
            "Signed profile integral disagrees")
    return dict(relative_evolution_L1=delta["L1_m2"]/fine["L1_m2"],
                unsigned_difference_m2=delta["L1_m2"], signed_difference_m2=signed,
                net_over_absolute=abs(signed)/delta["L1_m2"] if delta["L1_m2"] else None)


def radiative_diagnostics(runs, loss):
    cases = ["mid_n4", "streams4", "streams8", "streams16", "spectrum", "spectrum005", "spectrum0025", "cross"]
    measures = {}
    for case in cases:
        cfg = model.AlignedExperiment.from_dict(runs[case]["parameters"])
        measures[case] = dict(streams=cfg.n_streams, tolerance=cfg.source_relative_tolerance,
                              nodes=len(cfg.grids()[1]), loss_m2=loss[case])
    mixed = (loss["cross"]-loss["streams4"])-(loss["spectrum"]-loss["mid_n4"])
    return dict(cases=measures, mixed_relative_to_base=mixed/loss["mid_n4"],
                angular_sequence=sequence([2, 4, 8, 16], [independent.number(loss[n]) for n in cases[:4]]),
                spectral_order_claimed=False)


def compare_sondes(runs):
    pilot = coords.pilot
    results = {}
    receipt = json.loads((coords.PARENT/"report.json").read_bytes())
    for name in pilot.FILES:
        raw = (coords.PARENT/"raw"/name).read_bytes()
        profile = pilot.parse_l100(raw)
        saved = next(p for p in receipt["profiles"] if p["filename"] == name)
        require(pilot.sha(raw) == saved["profile"]["raw_sha256"], "Sonde bytes differ")
        variants = {}
        for case in ("z1_n8", "mid_n8", "fine_n8", "r4_time-control"):
            r = runs[case]
            result = coords.compare_profile(profile, r["edges"], r["final"])
            b = result["bins"]
            observed = np.array([v["observed_geometric_column_reconstruction_m2"] for v in b])
            sigma = np.array([v["reported_uncertainty_percent"] for v in b], float) * observed/100
            require(np.isfinite(sigma).all() and np.min(sigma) >= 0, "Missing uncertainty")
            residual = np.array([v["geometric_column_m2"] for v in b]) - observed
            variants[case] = dict(bins=len(b), partial_bias=float(residual.sum()/observed.sum()),
                relative_l1=float(abs(residual).sum()/observed.sum()),
                outside_reported_uncertainty=int((abs(residual) > sigma).sum()),
                coherent_shift_fraction=float(sigma.sum()/observed.sum()),
                uncorrelated_rss_fraction=float(np.linalg.norm(sigma)/observed.sum()),
                bias_contributions={str(k): float(sum(x for v, x in zip(b, residual)
                    if k <= v["geometric_center_m"]/1000 < k+10)/observed.sum()) for k in (0, 10, 20, 30)})
        results[name] = variants
    return results


def report(directory):
    runs, hashes, parity = load(directory)
    metrics = {name: columns(r) for name, r in runs.items()}
    series, fits = {}, {}

    def add(key, levels, names):
        series[key] = {field: sequence(levels, [metrics[n][field] for n in names])
                       for field in ("column", "loss")}

    for prefix in ("z1", "z2", "mid", "fine"):
        steps = [1, 2, 4, 8] if prefix == "fine" else [1, 2, 4, 8, 16]
        names = [f"{prefix}_n{i}" for i in steps]
        add(prefix+"_time", steps, names)
        if len(steps) > 4:
            add(prefix+"_time_last4", steps[-4:], names[-4:])
        fits[prefix] = fit_limit(steps[-4:], [metrics[n]["loss"] for n in names[-4:]])
    levels = [1, 2, 3, 4]
    add("z1_time_extended", [4, 8, 16, 32], ["z1_n4", "z1_n8", "z1_n16", "z1_n32"])
    add("diagonal", levels, ["z1_n2", "z2_n4", "z3_n6", "r4_height"])
    add("height_2.5s", levels, [f"r{i}_height" for i in levels])
    add("height_1.25s", levels, ["z1_n16", "z2_n16", "r3_time-control", "r4_time-control"])
    loss = {key: float(item["loss"]) for key, item in metrics.items()}
    # A two-axis mixed difference measures failure of additive error separation.
    mixed = {}
    for a, b in ((1, 2), (3, 4)):
        def change(i):
            return (loss[f"z{i}_n16"]-loss[f"z{i}_n8"] if i <= 2 else
                    loss[f"r{i}_time-control"]-loss[f"r{i}_height"])
        mixed[f"{a}-{b}"] = dict(mixed_m2=change(a)-change(b),
                                 relative_to_time_shift=abs((change(a)-change(b))/change(b)))
    profiles = {}
    for key, names in {
            "height_2.5s": [f"r{i}_height" for i in levels],
            "height_1.25s": ["z1_n16", "z2_n16", "r3_time-control", "r4_time-control"],
            "mid_time": [f"mid_n{i}" for i in (1, 2, 4, 8, 16)],
            "fine_time": [f"fine_n{i}" for i in (1, 2, 4, 8)]}.items():
        profiles[key] = [dict(pair=[a, b], **profile_change(runs[a], runs[b]))
                         for a, b in zip(names, names[1:])]
    return dict(evolution_profiles=profiles, radiative=radiative_diagnostics(runs, loss), schema="keum.ozone.joint.v1", inputs_sha256=hashes,
        analysis_sha256=model.sha(Path(__file__).read_bytes()), policy=convergence.POLICY,
        replicated_column_absolute_difference_m2=parity, series=series, diagnostic_fits=fits,
        mixed_differences=mixed, loss_m2=loss, sensitivity_relative_to_mid_n4={
            k: (loss[k]-loss["mid_n4"])/loss["mid_n4"] for k in
            ("tight", "closed_layers", "streams4", "streams8", "streams16", "spectrum",
             "spectrum005", "spectrum0025", "cross", "fine_n4", "mid_n8")},
        max_element_drift=max(abs(d) for r in runs.values() for d in r["element_drift"].values()),
        sondes=compare_sondes(runs), observational_validation=False, rigorous_error_bound=False,
        historical_results_replaced=False, multidimensional_convergence_established=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["write", "verify"])
    parser.add_argument("--directory", type=Path, default=OUTPUT)
    args = parser.parse_args()
    target = args.directory / "report.json"
    result = report(args.directory)
    if args.action == "write":
        model.write_new(target, result)
    else:
        require(result == json.loads(target.read_bytes()), "Report differs")
    for key, seq in result["series"].items():
        print(key, seq["column"]["passed"], seq["column"]["orders"], seq["loss"]["passed"])
