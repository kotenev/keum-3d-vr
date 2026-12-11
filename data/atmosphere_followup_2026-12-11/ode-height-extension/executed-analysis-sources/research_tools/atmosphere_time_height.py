"""Frozen temporal/height continuation of the retained conservative-profile study.

Six archived results are inputs, not new executions. Six new calculations add
the fourth temporal level and two complete height sequences. Signed spatial
differences and common-cell ozone budgets expose cancellation without changing
any previous scientific threshold. Archived Python is never executed.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
import gzip
import json
import math
import os
from pathlib import Path
import platform
import time

import numpy as np
import scipy

from . import atmosphere_vertical_followup as base
from . import verify_atmosphere_vertical_followup as previous_audit
from . import atmosphere_convergence as convergence
from . import atmosphere_error_budget as budget
from .atmosphere_spectral_diagnostics import strict_json

SCHEMA = "keum.atmosphere-time-height.v1"
ROOT = Path(__file__).resolve().parents[1]
PREVIOUS_RELATIVE = "data/atmosphere_vertical_followup_2026-12-09"
PREVIOUS = ROOT / PREVIOUS_RELATIVE
LEVELS = (1, 2, 4, 8)
TIME_STEPS = (20, 10, 5, 2.5)
HEIGHT_TIME_STEPS = (5, 2.5)
PART_BYTES = 1000000
require = previous_audit.require
canonical, sha, encoded, write_new = base.canonical, base.sha, base.encoded, base.write_new


def task_name(level, dt):
    return f"r{level}_dt{dt:g}".replace(".", "p")


def runtime():
    return {"python": platform.python_version(), "numpy": np.__version__, "scipy": scipy.__version__}


def analysis_sources():
    modules = (Path(__file__), Path(base.__file__), Path(previous_audit.__file__),
               Path(convergence.__file__), Path(budget.__file__),
               ROOT / "research_tools/atmosphere_spectral_diagnostics.py",
               ROOT / "research_tools/atmosphere_observations.py")
    return {p.relative_to(ROOT).as_posix(): sha(p.read_bytes()) for p in modules}


def expected_tasks(previous_plan):
    reference = previous_plan["tasks"]["tight_r4_dt20"]
    tasks, reused = {}, {}
    for level in LEVELS:
        steps = TIME_STEPS if level in (4, 8) else HEIGHT_TIME_STEPS
        for dt in steps:
            name = task_name(level, dt)
            tasks[name] = base.Experiment.from_dict({**reference,
                "vertical_refinement": level, "coupling_step_s": dt}).to_dict()
            if level in (4, 8) and dt in (20, 10, 5):
                reused[name] = f"tight_r{level}_dt{dt}"
    return tasks, reused


def policy():
    return {
        "height_levels": list(LEVELS), "temporal_steps_s": list(TIME_STEPS),
        "height_series_time_steps_s": list(HEIGHT_TIME_STEPS),
        "chemistry_rtol": 1e-7, "original_conditional_policy": dict(convergence.POLICY),
        "temporal_policy_application": "Same declared four-level order/GCI diagnostics, using refinements 20/dt; this is a conditional calculation diagnostic, not a normative temporal threshold.",
        "cross_grid_comparison": "Signed coarse-minus-fine spatial differences at each time step and their difference-of-differences; measured sensitivities, no added acceptance threshold.",
        "ozone_budget": "Exact sums of piecewise constant cell columns on the original common 19-cell grid, with final, initial and change-from-initial budgets; no fitted-order gate on cancellation diagnostics.",
        "chemistry_tolerance_control": "No new chemistry-tolerance pair in this stage. Historical dt20 controls cannot bound ODE error at dt2.5.",
        "scientific_scope": "20-second clear exterior initial-value case; conservative profiles, fixed 1201-node spectrum and two streams.",
        "historical_results_replaced": False, "full_multidimensional_convergence_established": False,
        "observational_validation": False, "rigorous_error_bound": False,
    }


def checked_json(root, relative):
    return strict_json(previous_audit.safe_file(root, relative).read_bytes())


def prepare(directory):
    """Verify previous evidence, then freeze this complete continuation before runs."""
    directory = Path(directory)
    require(not directory.exists() or not any(directory.iterdir()), "Prepare requires an empty evidence directory")
    verified = previous_audit.verify(PREVIOUS)
    previous_plan = checked_json(PREVIOUS, "plan.json")
    tasks, reused = expected_tasks(previous_plan)
    require(len(tasks) == 12 and len(reused) == 6, "Twelve tasks and six reused inputs are required")
    inputs = {name: sha(previous_audit.safe_file(PREVIOUS, name).read_bytes())
              for name in ("plan.json", "report.json")}
    reused_inputs = {}
    for name, old_name in reused.items():
        result, receipt = base.load_task(PREVIOUS, previous_plan, old_name)
        require(result["parameters"] == tasks[name], "Reused parameters differ: " + name)
        require(result["runtime"] == runtime(), "Reused runtime differs from new execution runtime")
        paths = {"receipt": f"receipts/{old_name}.json", "result": f"results/{old_name}.json.gz"}
        for path in paths.values():
            inputs[path] = sha(previous_audit.safe_file(PREVIOUS, path).read_bytes())
        reused_inputs[name] = {"original_task": old_name, "original_plan_sha256": previous_plan["plan_sha256"],
            **paths, "compressed_sha256": receipt["compressed_sha256"],
            "result_sha256": receipt["result_sha256"]}
        del result
    audit_raw = encoded(verified)
    plan = {
        "schema": SCHEMA, "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_binding": base.coupled.source_binding(), "analysis_sources": analysis_sources(),
        "runtime": runtime(), "previous_evidence_relative_path": PREVIOUS_RELATIVE,
        "previous_input_sha256": inputs, "previous_audit_sha256": sha(audit_raw),
        "previous_verification_sha256": verified["verification_sha256"],
        "tasks": tasks, "task_sha256": {name: canonical(value) for name, value in tasks.items()},
        "reused_inputs": reused_inputs, "new_tasks": [name for name in tasks if name not in reused],
        "policy": policy(), "result_part_bytes": PART_BYTES,
        "execution_environment": {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"},
    }
    require(plan["source_binding"] == previous_plan["source_binding"], "Physics changed since previous execution")
    plan["plan_sha256"] = canonical(plan)
    write_new(directory / "previous-verification.json", verified)
    for name in plan["analysis_sources"]:
        path = directory / "executed-analysis-sources" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write((ROOT / name).read_bytes())
    write_new(directory / "plan.json", plan)
    return plan


def read_plan(directory):
    directory = Path(directory)
    plan = checked_json(directory, "plan.json")
    require(plan.get("schema") == SCHEMA and plan.get("plan_sha256") == canonical(
        {k: v for k, v in plan.items() if k != "plan_sha256"}), "Frozen plan identity or hash changed")
    require(plan.get("policy") == policy(), "Frozen scientific policy changed")
    require(plan.get("previous_evidence_relative_path") == PREVIOUS_RELATIVE, "Previous evidence path changed")
    require(plan.get("result_part_bytes") == PART_BYTES, "Frozen result part size changed")
    require(plan.get("execution_environment") == {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"},
            "Frozen execution environment changed")
    require(plan.get("analysis_sources") == analysis_sources(), "Frozen runner or analysis implementation changed")
    for name, digest in plan["analysis_sources"].items():
        require(sha(previous_audit.safe_file(directory / "executed-analysis-sources", name).read_bytes()) == digest,
                "Archived analysis bytes changed: " + name)
    actual_archive = {p.relative_to(directory / "executed-analysis-sources").as_posix()
                      for p in (directory / "executed-analysis-sources").rglob("*") if p.is_file()}
    require(not any(p.is_symlink() for p in (directory / "executed-analysis-sources").rglob("*")),
            "Symlink in archived analysis sources")
    require(actual_archive == set(plan["analysis_sources"]), "Archived analysis inventory changed")
    previous_plan = checked_json(PREVIOUS, "plan.json")
    tasks, reused = expected_tasks(previous_plan)
    expected_inputs = {"plan.json", "report.json"}
    expected_reused = {}
    for name, old_name in reused.items():
        paths = {"receipt": f"receipts/{old_name}.json", "result": f"results/{old_name}.json.gz"}
        expected_inputs.update(paths.values())
        receipt = checked_json(PREVIOUS, paths["receipt"])
        expected_reused[name] = {"original_task": old_name, "original_plan_sha256": previous_plan["plan_sha256"],
            **paths, "compressed_sha256": receipt["compressed_sha256"], "result_sha256": receipt["result_sha256"]}
    require(set(plan.get("previous_input_sha256", {})) == expected_inputs, "Previous input inventory changed")
    for name, digest in plan["previous_input_sha256"].items():
        require(sha(previous_audit.safe_file(PREVIOUS, name).read_bytes()) == digest,
                "Previous input bytes changed: " + name)
    verified_bytes = previous_audit.safe_file(directory, "previous-verification.json").read_bytes()
    require(sha(verified_bytes) == plan["previous_audit_sha256"], "Previous verification bytes changed")
    verified = strict_json(verified_bytes)
    require(verified.get("verification_sha256") == plan["previous_verification_sha256"]
            and verified.get("verification_sha256") == canonical({k: v for k, v in verified.items() if k != "verification_sha256"})
            and verified.get("verification_passed") is True and verified.get("new_solver_calls") == 0
            and verified.get("archived_code_executed") is False, "Previous verification identity changed")
    require(verified.get("execution_plan_sha256") == previous_plan.get("plan_sha256")
            and previous_plan.get("plan_sha256") == canonical({k: v for k, v in previous_plan.items() if k != "plan_sha256"}),
            "Previous plan disagrees with verified identity")
    require(all(verified.get("input_files_sha256", {}).get("followup/" + name) == digest
                for name, digest in plan["previous_input_sha256"].items()),
            "Previous inputs differ from the independently verified manifest")
    require(verified.get("original_report_sha256") == plan["previous_input_sha256"]["report.json"],
            "Previous report disagrees with verified identity")
    require(plan.get("tasks") == tasks and plan.get("task_sha256") == {k: canonical(v) for k, v in tasks.items()},
            "Frozen task inventory or parameters changed")
    require(plan.get("reused_inputs") == expected_reused, "Reused task provenance changed")
    require(plan.get("new_tasks") == [name for name in tasks if name not in reused], "New task inventory changed")
    base.artifacts.validate_binding(plan["source_binding"], expected_binding=base.coupled.source_binding())
    require(plan["source_binding"] == previous_plan["source_binding"], "Previous physics binding differs")
    require(isinstance(plan.get("runtime"), dict) and set(plan["runtime"]) == {"python", "numpy", "scipy"}
            and all(isinstance(v, str) and v for v in plan["runtime"].values()), "Invalid frozen runtime")
    return plan


def summarize(result):
    summary = base.summarize(result)
    steps = result["diagnostics"]["chemistry_steps"]
    accepted = Counter(layer["accepted_method"] for step in steps for layer in step["layers"])
    summary["chemistry_diagnostics"] = {
        "macro_steps": len(steps), "retry_count": sum(step["retry_count"] for step in steps),
        "accepted_method_counts": dict(sorted(accepted.items())),
        "projection_absolute_m3_sum": math.fsum(step["projection_absolute_m3"] for step in steps),
        "temperature_clipping_records": sum(len(step["temperature_clipping"]) for step in steps),
        "maximum_chemistry_conservation_relative_error": max((step["max_conservation_relative_error"] for step in steps), default=0.0),
        "nominal_rtol": result["parameters"]["chemistry_rtol"],
        "interpretation": "Recorded numerical controls; clipping count is not an uncertainty bound and is not a count of distinct physical regions.",
    }
    return summary


def validate_result(result, plan, name):
    base.artifacts.validate_experiment(result, expected_binding=plan["source_binding"],
                                      expected_parameters=plan["tasks"][name])
    require(result["parameters"] == plan["tasks"][name], "Result parameters changed: " + name)
    require(result.get("runtime") == plan["runtime"], "Result runtime differs from frozen runtime: " + name)
    config = base.Experiment.from_dict(plan["tasks"][name])
    edges, waves = config.grids()
    require(result["grid"]["z_edges_m"] == edges.tolist()
            and result["grid"]["wavelengths_nm"] == waves.tolist(), "Result grid differs from declared parameters: " + name)
    count = math.ceil(config.duration_s / config.coupling_step_s)
    expected_times = [min(i * config.coupling_step_s, config.duration_s) for i in range(count + 1)]
    require([frame["time_s"] for frame in result["history"]] == expected_times
            and len(result["diagnostics"]["chemistry_steps"]) == count,
            "Result temporal history differs from declared steps: " + name)
    return summarize(result)


def load_task(directory, plan, name):
    require(name in plan["tasks"], "Unknown task")
    if name in plan["reused_inputs"]:
        provenance = plan["reused_inputs"][name]
        for field in ("receipt", "result"):
            relative = provenance[field]
            require(sha(previous_audit.safe_file(PREVIOUS, relative).read_bytes()) == plan["previous_input_sha256"][relative],
                    "Reused input bytes changed: " + relative)
        previous_plan = checked_json(PREVIOUS, "plan.json")
        require(sha(previous_audit.safe_file(PREVIOUS, "plan.json").read_bytes()) == plan["previous_input_sha256"]["plan.json"],
                "Previous plan bytes changed")
        result, receipt = base.load_task(PREVIOUS, previous_plan, provenance["original_task"])
        summary = validate_result(result, plan, name)
        return result, {"task": name, "origin": "verified_previous_execution", "provenance": provenance,
                        "summary": summary, "elapsed_seconds": receipt["elapsed_seconds"]}
    receipt = checked_json(directory, f"receipts/{name}.json")
    require(receipt.get("task") == name and receipt.get("status") == "completed"
            and receipt.get("origin") == "new_execution" and receipt.get("plan_sha256") == plan["plan_sha256"]
            and receipt.get("source_binding_sha256") == plan["source_binding"]["sha256"], "Receipt identity or provenance changed")
    parts = receipt.get("parts")
    require(isinstance(parts, list) and parts, "Result parts missing")
    blobs = []
    for index, part in enumerate(parts, 1):
        expected = f"results/{name}.json.gz.part{index:03d}"
        require(part.get("path") == expected, "Result part path or order changed")
        raw_part = previous_audit.safe_file(directory, expected).read_bytes()
        require(type(part.get("bytes")) is int and len(raw_part) == part["bytes"] and sha(raw_part) == part.get("sha256")
                and 0 < len(raw_part) <= PART_BYTES and (index == len(parts) or len(raw_part) == PART_BYTES),
                "Result part bytes changed")
        blobs.append(raw_part)
    actual = {p.relative_to(directory).as_posix() for p in (Path(directory) / "results").glob(name + ".json.gz.part*")}
    require(actual == {part["path"] for part in parts}, "Unexpected result part inventory")
    blob = b"".join(blobs)
    require(type(receipt.get("compressed_bytes")) is int and len(blob) == receipt["compressed_bytes"]
            and sha(blob) == receipt.get("compressed_sha256"), "Complete compressed result changed")
    raw = gzip.decompress(blob)
    require(type(receipt.get("result_bytes")) is int and len(raw) == receipt["result_bytes"]
            and sha(raw) == receipt.get("result_sha256"), "Complete raw result changed")
    result = strict_json(raw)
    require(validate_result(result, plan, name) == receipt.get("summary"), "Independently integrated receipt summary changed")
    require(isinstance(receipt.get("elapsed_seconds"), (int, float)) and not isinstance(receipt["elapsed_seconds"], bool)
            and math.isfinite(receipt["elapsed_seconds"]) and receipt["elapsed_seconds"] >= 0, "Invalid elapsed time")
    return result, receipt


def save_result(directory, plan, name, result, elapsed):
    """Commit a checkpoint receipt last; partial writes never trigger silent reruns."""
    require(name in plan["new_tasks"], "Cannot save an archived input as a new calculation")
    require(isinstance(elapsed, (int, float)) and not isinstance(elapsed, bool)
            and math.isfinite(elapsed) and elapsed >= 0, "Invalid elapsed time")
    summary = validate_result(result, plan, name)
    raw = encoded(result)
    blob = gzip.compress(raw, compresslevel=6, mtime=0)
    parts = []
    for index, offset in enumerate(range(0, len(blob), PART_BYTES), 1):
        content = blob[offset:offset + PART_BYTES]
        relative = f"results/{name}.json.gz.part{index:03d}"
        path = Path(directory) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(content)
        parts.append({"path": relative, "bytes": len(content), "sha256": sha(content)})
    receipt = {"task": name, "status": "completed", "origin": "new_execution", "plan_sha256": plan["plan_sha256"],
        "source_binding_sha256": plan["source_binding"]["sha256"], "compressed_sha256": sha(blob),
        "compressed_bytes": len(blob), "result_sha256": sha(raw), "result_bytes": len(raw),
        "parts": parts, "summary": summary, "elapsed_seconds": elapsed}
    write_new(Path(directory) / "receipts" / (name + ".json"), receipt)
    return receipt


def execute_task(directory_string, name):
    directory = Path(directory_string)
    plan = read_plan(directory)
    require(name in plan["tasks"], "Unknown task")
    existing = ((directory / "receipts" / (name + ".json")).exists()
                or any((directory / "results").glob(name + ".json.gz.part*")))
    if name in plan["reused_inputs"] or existing:
        _, receipt = load_task(directory, plan, name)
        return {"task": name, "status": "verified_existing", "origin": receipt["origin"]}
    require(runtime() == plan["runtime"], "Execution runtime differs from frozen runtime")
    require(all(os.environ.get(key) == value for key, value in plan["execution_environment"].items()),
            "Execution thread environment differs from frozen plan")
    locks = directory / "locks"
    locks.mkdir(exist_ok=True)
    lock = locks / (name + ".lock")
    with lock.open("x") as stream:
        stream.write(str(os.getpid()))
    started = time.monotonic()
    progress_path = directory / "progress" / (name + ".jsonl")
    progress_path.parent.mkdir(exist_ok=True)
    try:
        with progress_path.open("x") as progress_stream:
            def progress(event):
                progress_stream.write(json.dumps({"elapsed_seconds": time.monotonic() - started, **event}) + "\n")
                progress_stream.flush()
            result = base.coupled.run_experiment(plan["tasks"][name], progress=progress)
        require(base.coupled.source_binding() == plan["source_binding"] and analysis_sources() == plan["analysis_sources"],
                "Numerical or analysis sources changed during calculation")
        receipt = save_result(directory, plan, name, result, time.monotonic() - started)
        return {"task": name, "status": "completed", "origin": "new_execution", "seconds": receipt["elapsed_seconds"]}
    except Exception as exc:
        write_new(directory / "failed-attempts" / f"{name}-{time.time_ns()}.json", {
            "task": name, "plan_sha256": plan["plan_sha256"], "error_type": type(exc).__name__,
            "error": str(exc), "elapsed_seconds": time.monotonic() - started})
        raise
    finally:
        lock.unlink()


def analyze(directory):
    """Read and validate complete evidence. No writing or execution fallback."""
    directory = Path(directory)
    plan = read_plan(directory)
    summaries, receipts, ozone_fields, input_hashes = {}, {}, {}, {}
    for name in plan["tasks"]:
        if name in plan["new_tasks"]:
            relative = f"receipts/{name}.json"
            input_hashes[relative] = sha(previous_audit.safe_file(directory, relative).read_bytes())
        result, receipts[name] = load_task(directory, plan, name)
        if name in plan["new_tasks"]:
            for part in receipts[name]["parts"]:
                input_hashes[part["path"]] = part["sha256"]
        summaries[name] = summarize(result)
        ozone_fields[name] = {key: result[key] for key in ("grid", "concentrations_m3", "initial_concentrations_m3")}
        del result
    metrics = tuple(convergence.METRIC_UNITS)
    height, temporal = {}, {}
    for dt in HEIGHT_TIME_STEPS:
        height[f"dt{dt:g}"] = {metric: convergence.analyze_sequence(list(LEVELS),
            [summaries[task_name(r, dt)]["metrics"][metric] for r in LEVELS]) for metric in metrics}
    for r in (4, 8):
        temporal[f"r{r}"] = {metric: convergence.analyze_sequence([1, 2, 4, 8],
            [summaries[task_name(r, dt)]["metrics"][metric] for dt in TIME_STEPS]) for metric in metrics}
    differential = {}
    for metric in metrics:
        values = {dt: [summaries[task_name(r, dt)]["metrics"][metric] for r in (4, 8)] for dt in TIME_STEPS}
        differential[metric] = {
            "signed_r4_minus_r8_by_step": {f"{dt:g}": values[dt][0] - values[dt][1] for dt in TIME_STEPS},
            "adjacent_time_refinements": [
                {"coarse_dt_s": a, "fine_dt_s": b, **budget.differential_temporal_change(*values[a], *values[b])}
                for a, b in zip(TIME_STEPS, TIME_STEPS[1:])],
            "full_dt20_to2p5": budget.differential_temporal_change(*values[20], *values[2.5]),
        }
    common = ozone_fields[task_name(1, 2.5)]["grid"]["z_edges_m"]
    ozone = {f"dt{dt:g}": {f"r{a}_minus_r{b}": budget.common_grid_ozone_budget(
        ozone_fields[task_name(a, dt)], ozone_fields[task_name(b, dt)], common_edges_m=common)
        for a, b in zip(LEVELS, LEVELS[1:])} for dt in HEIGHT_TIME_STEPS}
    initial = [summaries[task_name(r, 2.5)]["initial_species_columns_m2"]["O3"] for r in LEVELS]
    height_pass = {name: all(v["conditional_convergence_gate_passed"] for v in values.values()) for name, values in height.items()}
    temporal_pass = {name: all(v["conditional_convergence_gate_passed"] for v in values.values()) for name, values in temporal.items()}
    report = {"schema": SCHEMA, "status": "completed", "plan_sha256": plan["plan_sha256"],
        "source_binding_sha256": plan["source_binding"]["sha256"], "runtime": plan["runtime"],
        "new_coupled_runs": len(plan["new_tasks"]), "reused_coupled_runs": len(plan["reused_inputs"]),
        "total_parameter_points": len(plan["tasks"]), "summaries": summaries,
        "height_analysis": height, "temporal_analysis": temporal,
        "conditional_height_gate_passed_by_dt": height_pass, "conditional_temporal_gate_passed_by_grid": temporal_pass,
        "signed_spatial_temporal_interaction": differential, "common_grid_ozone_budgets": ozone,
        "initial_O3_relative_spread": (max(initial) - min(initial)) / max(initial),
        "receipt_provenance": {name: ({"origin": receipt["origin"], "provenance": receipt["provenance"]}
            if name in plan["reused_inputs"] else {key: receipt[key] for key in (
                "origin", "compressed_sha256", "compressed_bytes", "result_sha256", "result_bytes", "parts")})
            for name, receipt in receipts.items()},
        "historical_results_replaced": False, "archived_code_executed": False,
        "full_multidimensional_convergence_established": False, "asymptotic_convergence_established": False,
        "observational_validation": False, "rigorous_error_bound": False,
        "limitations": [
            "This stage does not repeat the chemistry-tolerance controls at the new finest time step.",
            "Fixed spectral and angular discretization are not certified by temporal or vertical gates.",
            "A small integrated ozone difference can result from cancellation among height intervals.",
            "Conditional order/GCI diagnostics are not rigorous bounds and do not establish full convergence.",
            "The prescribed 20-second initial-value atmosphere is not a validated climatological equilibrium.",
            "O1D and the 630 nm line share the same mechanism and are not independent confirmations.",
        ]}
    # Detect changes to sources/plan/historical inputs during the read-only analysis.
    require(read_plan(directory) == plan, "Plan changed during analysis")
    require(all(sha(previous_audit.safe_file(directory, name).read_bytes()) == digest
                for name, digest in input_hashes.items()), "New result evidence changed during analysis")
    report["report_sha256"] = canonical(report)
    return report


def verify(directory):
    report = analyze(directory)
    original = checked_json(directory, "report.json")
    require(original == report, "Stored report differs from independently reintegrated fields")
    return {"schema": SCHEMA, "status": "verified", "verification_passed": True,
            "plan_sha256": report["plan_sha256"], "report_sha256": report["report_sha256"],
            "new_solver_calls": 0, "archived_code_executed": False,
            "verified_new_results": report["new_coupled_runs"], "verified_reused_results": report["reused_coupled_runs"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare", "run", "analyze", "verify"))
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--task", action="append", help="Run only an explicitly frozen task (repeatable)")
    args = parser.parse_args(argv)
    if args.command == "prepare":
        plan = prepare(args.directory)
        print(json.dumps({"plan_sha256": plan["plan_sha256"], "new_tasks": plan["new_tasks"], "reused_tasks": list(plan["reused_inputs"])}))
    elif args.command == "run":
        plan = read_plan(args.directory)
        names = args.task or plan["new_tasks"]
        require(type(args.workers) is int and 1 <= args.workers <= 8, "workers must be between 1 and 8")
        require(len(names) == len(set(names)) and all(name in plan["tasks"] for name in names), "Invalid or repeated requested task")
        # Submit the expensive fine grids first; preserve the plan's task inventory.
        names = sorted(names, key=lambda n: plan["tasks"][n]["vertical_refinement"] / plan["tasks"][n]["coupling_step_s"], reverse=True)
        with ProcessPoolExecutor(max_workers=args.workers) as executor:
            futures = {executor.submit(execute_task, str(args.directory), name): name for name in names}
            for future in as_completed(futures):
                print(json.dumps(future.result()), flush=True)
    elif args.command == "analyze":
        report = analyze(args.directory)
        write_new(args.directory / "report.json", report)
        print(json.dumps({key: report[key] for key in ("status", "new_coupled_runs", "reused_coupled_runs",
              "conditional_height_gate_passed_by_dt", "conditional_temporal_gate_passed_by_grid", "report_sha256")}))
    else:
        print(json.dumps(verify(args.directory)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
