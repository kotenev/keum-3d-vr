"""Append-only four-grid extension of the two-grid chemistry-rtol controls.

Two new r1/r2 executions complete the rtol=1e-8, dt=2.5 spatial series.
The original r4/r8 campaign remains unchanged and is reused with exact
plan/result provenance. No prior report or convergence threshold is replaced.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time

from . import atmosphere_ode_controls as controls
from . import independent_time_height_audit as independent


ROOT = Path(__file__).resolve().parents[1]
UPSTREAM_RELATIVE = "data/atmosphere_followup_2026-12-11/ode-controls"
UPSTREAM = ROOT / UPSTREAM_RELATIVE
SCHEMA = "keum.atmosphere-ode-height-extension.v1"
LEVELS = (1, 2, 4, 8)
NEW_LEVELS = (1, 2)
previous, budget = controls.previous, controls.budget
require, canonical, sha, encoded, write_new = controls.require, controls.canonical, controls.sha, controls.encoded, controls.write_new


def analysis_sources():
    paths = (Path(__file__), Path(independent.__file__))
    return {**controls.analysis_sources(), **{p.relative_to(ROOT).as_posix(): sha(p.read_bytes()) for p in paths}}


def policy():
    return {"height_refinements": list(LEVELS), "new_refinements": list(NEW_LEVELS),
            "reused_refinements": [4, 8], "coupling_step_s": 2.5, "chemistry_rtol": 1e-8,
            "absolute_chemistry_tolerance_m3": .01,
            "original_conditional_policy": previous.convergence.POLICY,
            "new_acceptance_threshold": None,
            "historical_results_replaced": False, "full_multidimensional_convergence_established": False,
            "observational_validation": False, "rigorous_error_bound": False}


def expected_tasks():
    baseline = previous.read_plan(controls.BASELINE)
    return {controls.task_name(level): previous.base.Experiment.from_dict({
        **baseline["tasks"][previous.task_name(level, 2.5)], "chemistry_rtol": 1e-8}).to_dict()
        for level in NEW_LEVELS}


def prepare(directory):
    directory = Path(directory)
    require(not directory.exists() or not any(directory.iterdir()), "Prepare requires an empty evidence directory")
    upstream = controls.read_plan(UPSTREAM)
    tasks = expected_tasks()
    plan = {"schema": SCHEMA, "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "source_binding": upstream["source_binding"], "runtime": upstream["runtime"],
            "analysis_sources": analysis_sources(), "policy": policy(),
            "upstream_evidence_relative_path": UPSTREAM_RELATIVE,
            "upstream_plan_sha256": upstream["plan_sha256"],
            "upstream_plan_file_sha256": sha((UPSTREAM / "plan.json").read_bytes()),
            "upstream_reuse": {controls.task_name(level): {"task_sha256": upstream["task_sha256"][controls.task_name(level)],
                "origin": "reused_unchanged_two_grid_execution"} for level in (4, 8)},
            "tasks": tasks, "task_sha256": {name: canonical(value) for name, value in tasks.items()},
            "new_tasks": list(tasks), "reused_inputs": {}, "result_part_bytes": previous.PART_BYTES,
            "execution_environment": {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"},
            "preregistration_note": "This new plan freezes only the two missing coarse-grid executions and their four-grid analysis. The upstream two-grid plan, archived results and claims remain unchanged; upstream result hashes are bound when reading completed receipts."}
    plan["plan_sha256"] = canonical(plan)
    for path in plan["analysis_sources"]:
        target = directory / "executed-analysis-sources" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write((ROOT / path).read_bytes())
    write_new(directory / "plan.json", plan)
    return plan


def read_plan(directory):
    directory = Path(directory)
    plan = previous.checked_json(directory, "plan.json")
    require(plan.get("schema") == SCHEMA and plan.get("plan_sha256") == canonical(
        {k: v for k, v in plan.items() if k != "plan_sha256"}), "Frozen extension plan digest differs")
    upstream = controls.read_plan(UPSTREAM)
    require(plan.get("policy") == policy(), "Historical convergence policy or extension scope changed")
    require(plan.get("analysis_sources") == analysis_sources(), "Extension analysis sources changed")
    require(plan.get("upstream_evidence_relative_path") == UPSTREAM_RELATIVE
            and plan.get("upstream_plan_sha256") == upstream["plan_sha256"]
            and plan.get("upstream_plan_file_sha256") == sha((UPSTREAM / "plan.json").read_bytes()),
            "Upstream two-grid plan changed")
    require(plan.get("upstream_reuse") == {controls.task_name(level): {
        "task_sha256": upstream["task_sha256"][controls.task_name(level)],
        "origin": "reused_unchanged_two_grid_execution"} for level in (4, 8)}, "Upstream task mapping changed")
    tasks = expected_tasks()
    require(plan.get("tasks") == tasks and plan.get("task_sha256") == {name: canonical(value) for name, value in tasks.items()}
            and plan.get("new_tasks") == list(tasks) and plan.get("reused_inputs") == {}, "Extension task inventory or parameters changed")
    require(plan.get("source_binding") == upstream["source_binding"] == previous.base.coupled.source_binding()
            and plan.get("runtime") == upstream["runtime"], "Physical sources or frozen runtime changed")
    require(plan.get("execution_environment") == {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"}
            and plan.get("result_part_bytes") == previous.PART_BYTES, "Execution environment changed")
    archive = directory / "executed-analysis-sources"
    require(not any(p.is_symlink() for p in archive.rglob("*"))
            and {p.relative_to(archive).as_posix() for p in archive.rglob("*") if p.is_file()} == set(plan["analysis_sources"]),
            "Archived extension source inventory changed")
    for path, digest in plan["analysis_sources"].items():
        require(sha(previous.previous_audit.safe_file(archive, path).read_bytes()) == digest, "Archived extension source changed")
    return plan


def execute_task(directory_string, name):
    directory = Path(directory_string)
    plan = read_plan(directory)
    require(name in plan["tasks"], "Only a frozen new coarse-grid task can be executed")
    if ((directory / "receipts" / f"{name}.json").exists()
            or any((directory / "results").glob(name + ".json.gz.part*"))):
        previous.load_task(directory, plan, name)
        return {"task": name, "status": "verified_existing", "new_solver_calls": 0}
    require(previous.runtime() == plan["runtime"], "Execution runtime differs")
    require(all(os.environ.get(k) == v for k, v in plan["execution_environment"].items()), "Execution thread environment differs")
    locks = directory / "locks"
    locks.mkdir(exist_ok=True)
    lock = locks / f"{name}.lock"
    with lock.open("x") as stream:
        stream.write(str(os.getpid()))
    started = time.monotonic()
    progress_path = directory / "progress" / f"{name}.jsonl"
    progress_path.parent.mkdir(exist_ok=True)
    try:
        with progress_path.open("x") as stream:
            def progress(event):
                stream.write(json.dumps({"elapsed_seconds": time.monotonic() - started, **event}) + "\n")
                stream.flush()
            result = previous.base.coupled.run_experiment(plan["tasks"][name], progress=progress)
        require(read_plan(directory) == plan, "Plan or sources changed during coarse-grid calculation")
        receipt = previous.save_result(directory, plan, name, result, time.monotonic() - started)
        return {"task": name, "status": "completed", "seconds": receipt["elapsed_seconds"]}
    except Exception as exc:
        write_new(directory / "failed-attempts" / f"{name}-{time.time_ns()}.json", {
            "task": name, "plan_sha256": plan["plan_sha256"], "error_type": type(exc).__name__,
            "error": str(exc), "elapsed_seconds": time.monotonic() - started})
        raise
    finally:
        lock.unlink()


def analyze(directory):
    directory = Path(directory)
    plan, upstream = read_plan(directory), controls.read_plan(UPSTREAM)
    summaries, fields, provenance, inputs = {}, {}, {}, {}
    for level in LEVELS:
        name = controls.task_name(level)
        base, origin_plan, origin = ((directory, plan, "new") if level in NEW_LEVELS else (UPSTREAM, upstream, "upstream"))
        result, receipt = previous.load_task(base, origin_plan, name)
        summaries[name] = previous.summarize(result)
        independent_metrics, field, decimal = independent.raw_metrics(result)
        require(independent_metrics == summaries[name]["metrics"], "Independent raw field integrals differ")
        fields[name] = {key: result[key] for key in ("grid", "concentrations_m3", "initial_concentrations_m3")}
        paths = [f"receipts/{name}.json", *(part["path"] for part in receipt["parts"])]
        inputs.update({origin + "/" + path: sha(previous.previous_audit.safe_file(base, path).read_bytes()) for path in paths})
        provenance[name] = {"origin": "new_execution" if origin == "new" else "reused_unchanged_two_grid_execution",
                            "original_plan_sha256": origin_plan["plan_sha256"],
                            "result_sha256": receipt["result_sha256"], "compressed_sha256": receipt["compressed_sha256"],
                            "independent_decimal_column_check": decimal}
    # Every parameter except height must be exactly shared by the four points.
    parameters = [plan["tasks"][controls.task_name(level)] if level in NEW_LEVELS else upstream["tasks"][controls.task_name(level)] for level in LEVELS]
    reference = {k: v for k, v in parameters[0].items() if k != "vertical_refinement"}
    require(all({k: v for k, v in row.items() if k != "vertical_refinement"} == reference for row in parameters), "Height series mixes physical or numerical parameters")
    height = {metric: previous.convergence.analyze_sequence(list(LEVELS),
        [summaries[controls.task_name(level)]["metrics"][metric] for level in LEVELS]) for metric in previous.convergence.METRIC_UNITS}
    independent_orders = {metric: independent.check_sequence(
        [summaries[controls.task_name(level)]["metrics"][metric] for level in LEVELS], row,
        plan["policy"]["original_conditional_policy"], metric) for metric, row in height.items()}
    common = fields[controls.task_name(1)]["grid"]["z_edges_m"]
    ozone = {f"r{a}_minus_r{b}": budget.common_grid_ozone_budget(fields[controls.task_name(a)],
        fields[controls.task_name(b)], common_edges_m=common) for a, b in zip(LEVELS, LEVELS[1:])}
    initial = [summaries[controls.task_name(level)]["initial_species_columns_m2"]["O3"] for level in LEVELS]
    report = {"schema": SCHEMA, "status": "completed", "plan_sha256": plan["plan_sha256"],
              "new_coupled_runs": 2, "reused_coupled_runs": 2, "total_parameter_points": 4,
              "source_binding_sha256": plan["source_binding"]["sha256"], "runtime": plan["runtime"],
              "summaries": summaries, "receipt_provenance": provenance, "input_files_sha256": inputs,
              "height_analysis": height, "independent_order_checks": independent_orders,
              "conditional_height_gate_passed": all(row["conditional_convergence_gate_passed"] for row in height.values()),
              "common_grid_ozone_budgets": ozone,
              "initial_O3_relative_spread": (max(initial) - min(initial)) / max(initial),
              "policy": plan["policy"], "upstream_two_grid_report_replaced": False,
              "historical_results_replaced": False, "archived_code_executed": False,
              "full_multidimensional_convergence_established": False, "observational_validation": False,
              "rigorous_error_bound": False,
              "limitations": ["One four-grid height series at fixed dt2.5, rtol1e-8, spectrum and angles is a conditional diagnostic only.",
                              "Nominal-versus-tight rtol changes measure sensitivity, not a rigorous ODE error bound.",
                              "This appended series does not alter any earlier report, threshold or negative convergence finding.",
                              "The prescribed short-time atmosphere is not observational validation or climatological equilibrium."]}
    require(read_plan(directory) == plan, "Sources or plan changed during extension analysis")
    for label, digest in inputs.items():
        origin, relative = label.split("/", 1)
        base = directory if origin == "new" else UPSTREAM
        require(sha(previous.previous_audit.safe_file(base, relative).read_bytes()) == digest, "Result bytes changed during extension analysis")
    report["report_sha256"] = canonical(report)
    return report


def verify(directory):
    report = analyze(directory)
    require(previous.checked_json(Path(directory), "report.json") == report, "Stored extension report differs from archived fields")
    return {"schema": SCHEMA, "verification_passed": True, "new_solver_calls": 0,
            "plan_sha256": report["plan_sha256"], "report_sha256": report["report_sha256"],
            "verified_new_results": 2, "verified_reused_results": 2,
            "conditional_height_gate_passed": report["conditional_height_gate_passed"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare", "run", "analyze", "verify"))
    parser.add_argument("--directory", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.command == "prepare":
        plan = prepare(args.directory)
        result = {"plan_sha256": plan["plan_sha256"], "new_tasks": plan["new_tasks"]}
    elif args.command == "run":
        plan = read_plan(args.directory)
        with ProcessPoolExecutor(max_workers=2) as pool:
            for future in as_completed([pool.submit(execute_task, str(args.directory), name)
                                        for name in reversed(plan["new_tasks"])]):
                print(json.dumps(future.result()), flush=True)
        result = {"completed": True}
    elif args.command == "analyze":
        result = analyze(args.directory)
        write_new(args.directory / "report.json", result)
    else:
        result = verify(args.directory)
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
