"""Exact cosine-mode controls for the existing finite-volume transport step.

Eight component experiments separate spatial discretization from the first-order
time integration of two Backward Euler half-steps. No atmospheric state, solver
source or historical convergence criterion is changed. Verification never calls
the transport solver; it re-reads recorded fields and analytic references.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import platform

import numpy as np
import scipy

from labs.concave.advanced import coupled, dynamics


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "keum.atmosphere-transport-controls.v1"
SOURCE = "https://pages.nist.gov/fipy/en/stable/numerical/discret.html"
CONSTANTS = {"length_m": 1., "diffusivity_m2_s": .1, "background_m3": 1e20,
             "mean_mixing_ratio": 1e-6, "perturbation_amplitude": 2e-7,
             "duration_s": .4, "boundary": "closed"}


def encoded(value):
    return (json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def write_new(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(encoded(value))


def tasks():
    return {**{f"space_n{n}": {"axis": "spatial", "cells": n, "macro_step_s": .0125}
               for n in (16, 32, 64, 128)},
            **{f"time_dt{str(dt).replace('.', 'p')}": {"axis": "temporal", "cells": 256, "macro_step_s": dt}
               for dt in (.1, .05, .025, .0125)}}


def references(task):
    n, dt = task["cells"], task["macro_step_s"]
    length, diffusivity, duration = (CONSTANTS[k] for k in ("length_m", "diffusivity_m2_s", "duration_s"))
    steps = round(duration / dt)
    if steps * dt != duration:
        raise ValueError("An integer number of macro-steps is required")
    # Exact cell averages, not centre-point samples of the initial cosine.
    x = math.pi / (2 * n)
    sinc = math.sin(x) / x
    mode = [sinc * math.cos(math.pi * (i + .5) / n) for i in range(n)]
    eigenvalue = 4 * (n / length)**2 * math.sin(x)**2
    continuum_eigenvalue = (math.pi / length)**2
    fully_discrete = math.exp(-2 * steps * math.log1p(dt * diffusivity * eigenvalue / 2))
    temporal_reference = math.exp(-diffusivity * eigenvalue * duration)
    spatial_reference = math.exp(-2 * steps * math.log1p(dt * diffusivity * continuum_eigenvalue / 2))
    return {"cell_average_mode": mode, "eigenvalue_m2": eigenvalue,
            "continuum_eigenvalue_m2": continuum_eigenvalue, "macro_steps": steps,
            "fully_discrete_amplification": fully_discrete,
            "temporal_reference_amplification": temporal_reference,
            "spatial_reference_amplification": spatial_reference}


def concentrations(mode, amplification):
    return [CONSTANTS["background_m3"] * (CONSTANTS["mean_mixing_ratio"]
            + CONSTANTS["perturbation_amplitude"] * amplification * value) for value in mode]


def rms(values):
    return math.sqrt(math.fsum(v * v for v in values) / len(values))


def analyze_record(task, result):
    ref = references(task)
    initial = concentrations(ref["cell_average_mode"], 1.)
    final = result["final_concentrations_m3"]
    if (result["task"] != task or result["constants"] != CONSTANTS
            or result["initial_concentrations_m3"] != initial
            or len(final) != task["cells"]
            or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0 for v in final)
            or result["transport_calls"] != 2 * ref["macro_steps"]):
        raise ValueError("Stored transport experiment identity or fields differ")
    normalization = CONSTANTS["background_m3"] * CONSTANTS["perturbation_amplitude"] * rms(ref["cell_average_mode"])
    exact_discrete = concentrations(ref["cell_average_mode"], ref["fully_discrete_amplification"])
    axis_ref = concentrations(ref["cell_average_mode"], ref[task["axis"] + "_reference_amplification"])
    amplitude = math.fsum((value / CONSTANTS["background_m3"] - CONSTANTS["mean_mixing_ratio"]) * basis
                         for value, basis in zip(final, ref["cell_average_mode"]))
    amplitude /= CONSTANTS["perturbation_amplitude"] * math.fsum(v * v for v in ref["cell_average_mode"])
    return {"cells": task["cells"], "macro_step_s": task["macro_step_s"],
            "transport_calls": result["transport_calls"],
            "measured_mode_amplification": amplitude, "analytic_references": ref,
            "relative_rms_vs_fully_discrete_reference": rms([a - b for a, b in zip(final, exact_discrete)]) / normalization,
            "relative_rms_axis_error": rms([a - b for a, b in zip(final, axis_ref)]) / normalization,
            "relative_column_drift": (math.fsum(final) - math.fsum(initial)) / math.fsum(initial),
            "minimum_concentration_m3": min(final)}


def summarize(plan, results):
    summaries = {name: analyze_record(task, results[name]) for name, task in plan["tasks"].items()}
    orders = {}
    for axis in ("spatial", "temporal"):
        series = [summaries[name]["relative_rms_axis_error"] for name, task in tasks().items() if task["axis"] == axis]
        orders[axis] = [math.log2(a / b) for a, b in zip(series, series[1:])]
    out = {"schema": SCHEMA, "plan_sha256": plan["plan_sha256"], "component_experiments": len(results),
           "coupled_atmosphere_experiments": 0, "summaries": summaries, "observed_orders": orders,
           "transport_calls": sum(row["transport_calls"] for row in summaries.values()),
           "maximum_relative_rms_vs_fully_discrete_reference": max(row["relative_rms_vs_fully_discrete_reference"] for row in summaries.values()),
           "maximum_absolute_relative_column_drift": max(abs(row["relative_column_drift"]) for row in summaries.values()),
           "new_scientific_acceptance_threshold": None,
           "full_atmosphere_convergence_established": False, "observational_validation": False,
           "limitations": plan["limitations"]}
    out["report_sha256"] = sha(encoded(out))
    return out


def source_files():
    return {Path(__file__).relative_to(ROOT).as_posix(): sha(Path(__file__).read_bytes()),
            Path(dynamics.__file__).relative_to(ROOT).as_posix(): sha(Path(dynamics.__file__).read_bytes())}


def execute(directory):
    directory = Path(directory)
    if directory.exists() and any(directory.iterdir()):
        raise ValueError("Preserve evidence: use an empty output directory")
    plan = {"schema": SCHEMA, "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "source_files_sha256": source_files(), "physical_source_binding": coupled.source_binding(),
            "runtime": {"python": platform.python_version(), "numpy": np.__version__, "scipy": scipy.__version__},
            "tasks": tasks(), "constants": CONSTANTS, "method_reference": SOURCE,
            "analytic_solution": "q=q_mean+A*cos(pi*z/L)*exp(-K*(pi/L)^2*t); initial and reference fields are exact cell averages.",
            "temporal_isolation": "Fixed N=256; compare recorded fields with exact continuous-time discrete-space cosine mode exp(-K*lambda_h*t).",
            "spatial_isolation": "Fixed macro dt=0.0125; compare recorded fields with two-half-step BE applied to the continuum eigenvalue, removing the shared time integration error.",
            "new_acceptance_threshold": None,
            "limitations": ["Uniform grid, constant background and diffusivity, closed boundaries and a single smooth cosine mode only.",
                            "Spatial isolation uses an analytically time-discretized continuum reference; it does not claim simultaneous time-space accuracy.",
                            "Two Backward Euler half-steps retain first-order temporal error; a Strang label does not change the subsolver order.",
                            "No chemistry, photolysis, heterogeneous atmosphere, observations or full coupled convergence is checked."]}
    plan["plan_sha256"] = sha(encoded(plan))
    write_new(directory / "plan.json", plan)
    results = {}
    for name, task in plan["tasks"].items():
        ref = references(task)
        n = task["cells"]
        initial = concentrations(ref["cell_average_mode"], 1.)
        state = {"X": initial}
        edges = np.linspace(0, CONSTANTS["length_m"], n + 1)
        for _ in range(2 * ref["macro_steps"]):
            value = dynamics.diffuse_column(state, edges, CONSTANTS["background_m3"],
                                            CONSTANTS["diffusivity_m2_s"], task["macro_step_s"] / 2)
            state = value["concentrations_m3"]
        result = {"schema": SCHEMA, "task": task, "constants": CONSTANTS,
                  "initial_concentrations_m3": initial, "final_concentrations_m3": state["X"].tolist(),
                  "transport_calls": 2 * ref["macro_steps"]}
        if source_files() != plan["source_files_sha256"] or coupled.source_binding() != plan["physical_source_binding"]:
            raise ValueError("Sources changed during component calculation")
        write_new(directory / (name + ".json"), result)
        results[name] = result
    report = summarize(plan, results)
    write_new(directory / "report.json", report)
    write_new(directory / "manifest.json", {"files_sha256": {path.name: sha(path.read_bytes())
              for path in directory.iterdir() if path.is_file()}})
    return report


def verify(directory):
    directory = Path(directory)
    from .independent_time_height_audit import strict_json, safe_path
    read = lambda name: strict_json(safe_path(directory, name).read_bytes())
    manifest = read("manifest.json")
    expected_names = {"plan.json", "report.json", *(name + ".json" for name in tasks())}
    if set(manifest["files_sha256"]) != expected_names:
        raise ValueError("Component evidence inventory differs")
    for name, digest in manifest["files_sha256"].items():
        if sha(safe_path(directory, name).read_bytes()) != digest:
            raise ValueError("Component evidence bytes changed")
    plan = read("plan.json")
    if (plan["schema"] != SCHEMA or plan["source_files_sha256"] != source_files()
            or plan["physical_source_binding"] != coupled.source_binding()
            or plan["plan_sha256"] != sha(encoded({k: v for k, v in plan.items() if k != "plan_sha256"}))
            or plan["tasks"] != tasks() or plan["constants"] != CONSTANTS
            or plan["new_acceptance_threshold"] is not None):
        raise ValueError("Frozen component plan or sources differ")
    report = summarize(plan, {name: read(name + ".json") for name in tasks()})
    if report != read("report.json"):
        raise ValueError("Component report differs from archived fields")
    return {"schema": SCHEMA, "verification_passed": True, "new_solver_calls": 0,
            "plan_sha256": plan["plan_sha256"], "report_sha256": report["report_sha256"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("run", "verify"))
    parser.add_argument("--directory", required=True, type=Path)
    args = parser.parse_args(argv)
    print(json.dumps(execute(args.directory) if args.command == "run" else verify(args.directory), indent=2))


if __name__ == "__main__":
    main()
