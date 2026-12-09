"""Preserved, source-bound diagnosis of conservative vertical initialization.

This is a new experiment. The historical four-level failure is an input and is
never replaced. Spatial GCI, coarse-grid sensitivity and temporal/ODE controls
are reported separately; none establishes observational validity.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
import gzip
import hashlib
import io
import json
import math
from pathlib import Path
import time
import zipfile

from labs.concave.advanced import artifacts, coupled
from labs.concave.advanced.settings import Experiment, json_ready
from . import atmosphere_convergence as convergence
from .atmosphere_spectral_diagnostics import strict_json

SCHEMA = "keum.atmosphere-vertical-followup.v1"
ROOT = Path(__file__).resolve().parents[1]
HISTORICAL = ROOT / "data/atmosphere_v22_2026-12-09/height-study"
LEVELS = (1, 2, 4, 8)
METRICS = tuple(convergence.METRIC_UNITS)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return sha(json.dumps(json_ready(value), sort_keys=True, separators=(",", ":"),
                          allow_nan=False).encode())


def encoded(value):
    return (json.dumps(json_ready(value), ensure_ascii=False, indent=2,
                       allow_nan=False) + "\n").encode()


def write_new(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(encoded(value))


def analysis_sources():
    paths = (Path(__file__), Path(convergence.__file__),
             ROOT / "research_tools/atmosphere_spectral_diagnostics.py")
    return {p.relative_to(ROOT).as_posix(): sha(p.read_bytes()) for p in paths}


def prepare(directory):
    """Freeze every requested run and diagnostic before execution."""
    base = strict_json((HISTORICAL / "parameters.json").read_bytes())
    tasks = {"legacy_r1": Experiment.from_dict(base).to_dict()}
    for level in LEVELS:
        tasks[f"conservative_r{level}"] = Experiment.from_dict({
            **base, "vertical_refinement": level,
            "vertical_profile_policy": "conservative"}).to_dict()
    for level in (4, 8):
        for dt in (20, 10, 5):
            tasks[f"tight_r{level}_dt{dt}"] = Experiment.from_dict({
                **tasks[f"conservative_r{level}"], "chemistry_rtol": 1e-7,
                "coupling_step_s": dt}).to_dict()
    plan = {
        "schema": SCHEMA, "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_binding": coupled.source_binding(), "analysis_sources": analysis_sources(),
        "historical_input_sha256": {name: sha((HISTORICAL / name).read_bytes())
            for name in ("parameters.json", "plan.json", "convergence.json",
                         "archive-manifest.json", "archive-parts.json")},
        "tasks": tasks, "task_sha256": {k: canonical(v) for k, v in tasks.items()},
        "policy": {
            "height_levels": list(LEVELS),
            "conditional_height_policy": dict(convergence.POLICY),
            "coarse_relative_sensitivity_tolerance": .05,
            "comparison": "abs(fine-coarse)/max(abs(fine),abs(coarse)); zero if both zero",
            "noise_comparison": "Absolute changes from ODE tolerance/time-step controls divided by the conservative r4/r8 difference; no new acceptance threshold",
            "legacy_parity_exclusions": ["/source_binding", "/diagnostics/elapsed_wall_s"],
            "observational_validation": False,
            "asymptotic_convergence_established": False,
        },
        "scope": "Same 20-second clear-atmosphere experiment, 1201 spectral nodes and two streams as the retained four-level failure; conservative initial densities/aerosol are an explicit new numerical policy.",
        "historical_results_replaced": False,
    }
    plan["plan_sha256"] = canonical(plan)
    write_new(directory / "plan.json", plan)
    return plan


def read_plan(directory):
    plan = strict_json((directory / "plan.json").read_bytes())
    if (plan.get("schema") != SCHEMA or plan.get("plan_sha256") != canonical(
            {k: v for k, v in plan.items() if k != "plan_sha256"})):
        raise ValueError("Plan identity or hash changed")
    if plan["analysis_sources"] != analysis_sources():
        raise ValueError("Frozen runner or analysis implementation changed")
    if plan["policy"]["conditional_height_policy"] != convergence.POLICY:
        raise ValueError("Original height-convergence criteria changed")
    if set(plan["tasks"]) != set(plan["task_sha256"]):
        raise ValueError("Plan task inventory changed")
    for name, value in plan["tasks"].items():
        if canonical(value) != plan["task_sha256"][name] or Experiment.from_dict(value).to_dict() != value:
            raise ValueError("Task parameters changed: " + name)
    for name, digest in plan["historical_input_sha256"].items():
        if sha((HISTORICAL / name).read_bytes()) != digest:
            raise ValueError("Historical input changed: " + name)
    return plan


def physical_digest(result):
    normalized = dict(result)
    normalized.pop("source_binding")
    normalized["diagnostics"] = dict(normalized["diagnostics"])
    normalized["diagnostics"].pop("elapsed_wall_s")
    return canonical(normalized)


def summarize(result):
    edges = result["grid"]["z_edges_m"]
    dz = [b - a for a, b in zip(edges, edges[1:])]
    initial = {gas: math.fsum(n * width for n, width in zip(density, dz))
               for gas, density in result["initial_concentrations_m3"].items()}
    return {
        "metrics": convergence._raw_metrics(result),
        "initial_species_columns_m2": initial,
        "initial_air_column_m2": math.fsum(n * width for n, width in zip(
            result["background"]["number_density_m3"], dz)),
        "initial_radiation": {key: result["history"][0][key]
            for key in ("surface_direct_W_m2", "surface_diffuse_W_m2")},
        "layers": len(dz), "wavelengths": len(result["grid"]["wavelengths_nm"]),
        "maximum_element_drift": max(abs(v) for v in
            result["diagnostics"]["relative_element_column_drift"].values()),
        "maximum_diffuse_balance_error": max(frame["diffuse_balance_relative_error"]
                                               for frame in result["history"]),
    }


def load_task(directory, plan, name):
    receipt = strict_json((directory / "receipts" / (name + ".json")).read_bytes())
    blob = (directory / "results" / (name + ".json.gz")).read_bytes()
    raw = gzip.decompress(blob)
    checks = {
        "task": name, "status": "completed", "plan_sha256": plan["plan_sha256"],
        "source_binding_sha256": plan["source_binding"]["sha256"],
        "compressed_sha256": sha(blob), "compressed_bytes": len(blob),
        "result_sha256": sha(raw), "result_bytes": len(raw),
    }
    if any(receipt.get(k) != v for k, v in checks.items()):
        raise ValueError("Receipt does not bind complete result bytes: " + name)
    result = strict_json(raw)
    artifacts.validate_experiment(result, expected_binding=plan["source_binding"],
                                  expected_parameters=plan["tasks"][name])
    if result["parameters"] != plan["tasks"][name] or summarize(result) != receipt["summary"]:
        raise ValueError("Result parameters or independently integrated summary changed: " + name)
    return result, receipt


def execute_task(directory_string, name):
    directory = Path(directory_string)
    plan = read_plan(directory)
    if coupled.source_binding() != plan["source_binding"]:
        raise ValueError("Current numerical sources differ from frozen plan")
    result_path = directory / "results" / (name + ".json.gz")
    receipt_path = directory / "receipts" / (name + ".json")
    if result_path.exists() or receipt_path.exists():
        _, receipt = load_task(directory, plan, name)
        return {"task": name, "status": "verified_existing", "seconds": receipt["elapsed_seconds"]}
    started = time.monotonic()
    try:
        result = coupled.run_experiment(plan["tasks"][name])
        artifacts.validate_experiment(result, expected_binding=plan["source_binding"],
                                      expected_parameters=plan["tasks"][name])
        if coupled.source_binding() != plan["source_binding"]:
            raise ValueError("Numerical sources changed during calculation")
        summary = summarize(result)
        raw = encoded(result)
        blob = gzip.compress(raw, compresslevel=6, mtime=0)
        result_path.parent.mkdir(parents=True, exist_ok=True)
        with result_path.open("xb") as stream:
            stream.write(blob)
        receipt = {
            "task": name, "status": "completed", "plan_sha256": plan["plan_sha256"],
            "source_binding_sha256": plan["source_binding"]["sha256"],
            "compressed_sha256": sha(blob), "compressed_bytes": len(blob),
            "result_sha256": sha(raw), "result_bytes": len(raw),
            "summary": summary, "elapsed_seconds": time.monotonic() - started,
        }
        write_new(receipt_path, receipt)
        return {"task": name, "status": "completed", "seconds": receipt["elapsed_seconds"]}
    except Exception as exc:
        write_new(directory / "failed-attempts" / f"{name}-{time.time_ns()}.json", {
            "task": name, "error_type": type(exc).__name__, "error": str(exc),
            "plan_sha256": plan["plan_sha256"], "elapsed_seconds": time.monotonic() - started})
        raise


def historical_baseline():
    manifest = strict_json((HISTORICAL / "archive-manifest.json").read_bytes())
    part_manifest = strict_json((HISTORICAL / "archive-parts.json").read_bytes())
    parts = part_manifest["parts"]
    content = []
    for part in parts:
        data = (HISTORICAL / part["path"]).read_bytes()
        if len(data) != part["bytes"] or sha(data) != part["sha256"]:
            raise ValueError("Historical archive part changed")
        content.append(data)
    blob = b"".join(content)
    if len(blob) != manifest["archive"]["bytes"] or sha(blob) != manifest["archive"]["sha256"]:
        raise ValueError("Historical complete archive changed")
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        raw = archive.read("baseline.json")
    member = manifest["members"]["baseline.json"]
    if len(raw) != member["bytes"] or sha(raw) != member["sha256"]:
        raise ValueError("Historical baseline bytes changed")
    checkpoint = strict_json(raw)
    return checkpoint["result"]


def relative_change(a, b):
    scale = max(abs(a), abs(b))
    return abs(a - b) / scale if scale else 0.0


def analyze(directory):
    plan = read_plan(directory)
    receipts = {}
    parity = None
    for name in plan["tasks"]:
        result, receipts[name] = load_task(directory, plan, name)
        if name == "legacy_r1":
            old = historical_baseline()
            parity = {"excluded_paths": plan["policy"]["legacy_parity_exclusions"],
                      "historical_sha256": physical_digest(old), "new_sha256": physical_digest(result)}
            parity["identical"] = parity["historical_sha256"] == parity["new_sha256"]
            del old
        del result
    by_name = {name: row["summary"] for name, row in receipts.items()}
    values = {metric: [by_name[f"conservative_r{level}"]["metrics"][metric]
                       for level in LEVELS] for metric in METRICS}
    height = {metric: convergence.analyze_sequence(list(LEVELS), series)
              for metric, series in values.items()}
    sensitivity = {metric: [relative_change(series[0], v) for v in series[1:]]
                   for metric, series in values.items()}
    controls = {}
    for metric, series in values.items():
        spatial_difference = abs(series[-1] - series[-2])
        rows = []
        for level in (4, 8):
            baseline = by_name[f"conservative_r{level}"]["metrics"][metric]
            tight = [by_name[f"tight_r{level}_dt{dt}"]["metrics"][metric] for dt in (20, 10, 5)]
            changes = {"chemistry_rtol_1e-5_to_1e-7": abs(tight[0] - baseline),
                       "coupling_dt20_to10_at_tight_rtol": abs(tight[1] - tight[0]),
                       "coupling_dt10_to5_at_tight_rtol": abs(tight[2] - tight[1]),
                       "coupling_dt20_to5_at_tight_rtol": abs(tight[2] - tight[0]),
                       "combined_baseline_to_dt5_tight_rtol": abs(tight[2] - baseline)}
            rows.append({"vertical_refinement": level, "values_dt20_dt10_dt5": tight,
                         "absolute_changes": changes,
                         "relative_to_r4_r8_spatial_difference": {
                             k: v / spatial_difference if spatial_difference else None for k, v in changes.items()}})
        controls[metric] = {"r4_r8_spatial_difference": spatial_difference, "controls": rows,
                            "interpretation": "Measured sensitivities, not a rigorous solver-error bound"}
    all_initial = [by_name[f"conservative_r{level}"] for level in LEVELS]
    column_spread = {gas: max(relative_change(all_initial[0]["initial_species_columns_m2"][gas],
                                           row["initial_species_columns_m2"][gas])
                             for row in all_initial[1:])
                     for gas in all_initial[0]["initial_species_columns_m2"]}
    report = {
        "schema": SCHEMA, "status": "completed", "plan_sha256": plan["plan_sha256"],
        "source_binding_sha256": plan["source_binding"]["sha256"], "new_coupled_runs": len(receipts),
        "legacy_parity": parity, "summaries": by_name, "conservative_height_analysis": height,
        "initial_column_relative_spread": column_spread,
        "coarse_relative_sensitivity": sensitivity,
        "coarse_relative_sensitivity_gate_passed": all(v <= .05 for row in sensitivity.values() for v in row),
        "conditional_height_gate_passed": all(row["conditional_convergence_gate_passed"] for row in height.values()),
        "time_and_chemistry_controls": controls,
        "historical_results_replaced": False, "observational_validation": False,
        "asymptotic_convergence_established": False, "rigorous_error_bound": False,
        "limitations": [
            "The original four-level failure remains a separate historical result.",
            "Temperature and pressure are still prescribed at layer centers; conservative number-density projection does not close thermodynamics.",
            "Spectral and angular discretization are fixed for this height experiment; the control runs do not establish full multidimensional convergence.",
            "These short initial-value experiments do not establish climatological equilibrium or observational accuracy.",
        ],
    }
    write_new(directory / "report.json", report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare", "run", "analyze", "verify"))
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--workers", type=int, choices=(1, 2, 3), default=2)
    args = parser.parse_args(argv)
    if args.command == "prepare":
        plan = prepare(args.directory)
        print(json.dumps({"tasks": len(plan["tasks"]), "plan_sha256": plan["plan_sha256"]}))
    elif args.command == "run":
        plan = read_plan(args.directory)
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            futures = {pool.submit(execute_task, str(args.directory), name): name for name in plan["tasks"]}
            for future in as_completed(futures):
                print(json.dumps(future.result()), flush=True)
    elif args.command == "analyze":
        report = analyze(args.directory)
        print(json.dumps({key: report[key] for key in ("new_coupled_runs", "legacy_parity", "coarse_relative_sensitivity_gate_passed", "conditional_height_gate_passed")}))
    else:
        plan = read_plan(args.directory)
        for name in plan["tasks"]:
            load_task(args.directory, plan, name)
        print(json.dumps({"verified_results": len(plan["tasks"]), "new_solver_calls": 0}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
