"""Frozen chemistry-tolerance controls at the finest retained coupling step.

Two new physical executions compare rtol=1e-8 with the retained rtol=1e-7
results at dt=2.5 seconds on 76 and 152 layers. These are measured
sensitivities, not rigorous ODE error bounds or new convergence gates.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import time

from . import atmosphere_time_height as previous
from . import atmosphere_error_budget as budget

ROOT = Path(__file__).resolve().parents[1]
BASELINE_RELATIVE = "data/atmosphere_time_height_2026-12-09"
BASELINE = ROOT / BASELINE_RELATIVE
SCHEMA = "keum.atmosphere-ode-controls.v1"
LEVELS = (4, 8)
TIGHT_RTOL = 1e-8
canonical, sha, encoded, write_new = previous.canonical, previous.sha, previous.encoded, previous.write_new
require = previous.require


def analysis_sources():
    return {**previous.analysis_sources(),
            Path(__file__).relative_to(ROOT).as_posix(): sha(Path(__file__).read_bytes())}


def task_name(level):
    return f"r{level}_dt2p5_rtol1e8"


def policy():
    return {"levels": list(LEVELS), "coupling_step_s": 2.5,
            "baseline_chemistry_rtol": 1e-7, "tight_chemistry_rtol": TIGHT_RTOL,
            "absolute_chemistry_tolerance_m3": 0.01,
            "comparison": "Tight minus nominal on each fixed grid; coarse minus fine spatial gaps; signed difference of the spatial gaps.",
            "denominator": "Absolute nominal r4 minus r8 spatial difference; a zero denominator gives null, never a pass.",
            "interpretation": "Measured tolerance sensitivity only. Two tolerances do not bound ODE error or establish convergence.",
            "new_acceptance_threshold": None,
            "historical_results_replaced": False,
            "full_multidimensional_convergence_established": False,
            "observational_validation": False, "rigorous_error_bound": False}


def expected_tasks(baseline_plan):
    result = {}
    for level in LEVELS:
        source = baseline_plan["tasks"][previous.task_name(level, 2.5)]
        require(source["chemistry_rtol"] == 1e-7 and source["coupling_step_s"] == 2.5,
                "Baseline tolerance or coupling step changed")
        result[task_name(level)] = previous.base.Experiment.from_dict(
            {**source, "chemistry_rtol": TIGHT_RTOL}).to_dict()
    return result


def baseline_inputs(baseline_plan):
    paths = ["plan.json", "report.json"]
    for level in LEVELS:
        name = previous.task_name(level, 2.5)
        _, receipt = previous.load_task(BASELINE, baseline_plan, name)
        paths.append(f"receipts/{name}.json")
        paths.extend(part["path"] for part in receipt["parts"])
    return {path: sha(previous.previous_audit.safe_file(BASELINE, path).read_bytes())
            for path in paths}


def prepare(directory):
    directory = Path(directory)
    require(not directory.exists() or not any(directory.iterdir()),
            "Prepare requires an empty evidence directory")
    baseline_plan = previous.read_plan(BASELINE)
    verified = previous.verify(BASELINE)
    require(previous.runtime() == baseline_plan["runtime"], "Baseline runtime differs")
    tasks = expected_tasks(baseline_plan)
    plan = {"schema": SCHEMA, "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "source_binding": previous.base.coupled.source_binding(),
            "analysis_sources": analysis_sources(), "runtime": previous.runtime(),
            "baseline_evidence_relative_path": BASELINE_RELATIVE,
            "baseline_input_sha256": baseline_inputs(baseline_plan),
            "baseline_plan_sha256": baseline_plan["plan_sha256"],
            "baseline_verification_sha256": sha(encoded(verified)),
            "tasks": tasks, "task_sha256": {name: canonical(value) for name, value in tasks.items()},
            "new_tasks": list(tasks), "reused_inputs": {}, "policy": policy(),
            "result_part_bytes": previous.PART_BYTES,
            "execution_environment": {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"}}
    require(plan["source_binding"] == baseline_plan["source_binding"], "Baseline physics differs")
    plan["plan_sha256"] = canonical(plan)
    write_new(directory / "baseline-verification.json", verified)
    for name in plan["analysis_sources"]:
        path = directory / "executed-analysis-sources" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write((ROOT / name).read_bytes())
    write_new(directory / "plan.json", plan)
    return plan


def read_plan(directory):
    directory = Path(directory)
    plan = previous.checked_json(directory, "plan.json")
    require(plan.get("schema") == SCHEMA and plan.get("plan_sha256") == canonical(
        {key: value for key, value in plan.items() if key != "plan_sha256"}),
        "Frozen plan identity or hash changed")
    require(plan.get("policy") == policy(), "Scientific policy changed")
    require(plan.get("analysis_sources") == analysis_sources(), "Analysis sources changed")
    require(plan.get("baseline_evidence_relative_path") == BASELINE_RELATIVE,
            "Baseline evidence path changed")
    baseline_plan = previous.read_plan(BASELINE)
    require(plan.get("baseline_plan_sha256") == baseline_plan["plan_sha256"], "Baseline plan changed")
    expected_paths = {"plan.json", "report.json"}
    for level in LEVELS:
        name = previous.task_name(level, 2.5)
        path = f"receipts/{name}.json"
        expected_paths.add(path)
        receipt = previous.checked_json(BASELINE, path)
        expected_paths.update(part["path"] for part in receipt["parts"])
    require(set(plan.get("baseline_input_sha256", {})) == expected_paths,
            "Baseline input inventory changed")
    for path, digest in plan["baseline_input_sha256"].items():
        require(sha(previous.previous_audit.safe_file(BASELINE, path).read_bytes()) == digest,
                "Baseline input bytes changed: " + path)
    verified_bytes = previous.previous_audit.safe_file(directory, "baseline-verification.json").read_bytes()
    require(sha(verified_bytes) == plan.get("baseline_verification_sha256"), "Baseline verification changed")
    verified = previous.strict_json(verified_bytes)
    require(verified.get("verification_passed") is True and verified.get("new_solver_calls") == 0
            and verified.get("plan_sha256") == baseline_plan["plan_sha256"], "Invalid baseline verification")
    tasks = expected_tasks(baseline_plan)
    require(plan.get("tasks") == tasks and plan.get("task_sha256") == {
        name: canonical(value) for name, value in tasks.items()}, "Frozen task parameters changed")
    require(plan.get("new_tasks") == list(tasks) and plan.get("reused_inputs") == {}, "Task inventory changed")
    require(plan.get("runtime") == baseline_plan["runtime"], "Frozen runtime changed")
    require(plan.get("execution_environment") == {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"},
            "Execution thread environment changed")
    require(plan.get("result_part_bytes") == previous.PART_BYTES, "Part size changed")
    require(plan.get("source_binding") == baseline_plan["source_binding"]
            == previous.base.coupled.source_binding(), "Current physical sources differ from frozen plan")
    archived = directory / "executed-analysis-sources"
    require(not any(path.is_symlink() for path in archived.rglob("*")), "Symlink in archived sources")
    require({path.relative_to(archived).as_posix() for path in archived.rglob("*") if path.is_file()}
            == set(plan["analysis_sources"]), "Archived analysis inventory changed")
    for path, digest in plan["analysis_sources"].items():
        require(sha(previous.previous_audit.safe_file(archived, path).read_bytes()) == digest,
                "Archived analysis bytes changed: " + path)
    return plan


def execute_task(directory_string, name):
    directory = Path(directory_string)
    plan = read_plan(directory)
    require(name in plan["tasks"], "Unknown task")
    if ((directory / "receipts" / f"{name}.json").exists()
            or any((directory / "results").glob(name + ".json.gz.part*"))):
        previous.load_task(directory, plan, name)
        return {"task": name, "status": "verified_existing", "new_solver_calls": 0}
    require(previous.runtime() == plan["runtime"], "Execution runtime differs")
    require(all(os.environ.get(key) == value for key, value in plan["execution_environment"].items()),
            "Execution thread environment differs")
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
        require(read_plan(directory) == plan, "Plan or sources changed during calculation")
        receipt = previous.save_result(directory, plan, name, result, time.monotonic() - started)
        return {"task": name, "status": "completed", "seconds": receipt["elapsed_seconds"]}
    except Exception as exc:
        write_new(directory / "failed-attempts" / f"{name}-{time.time_ns()}.json", {
            "task": name, "plan_sha256": plan["plan_sha256"], "error_type": type(exc).__name__,
            "error": str(exc), "elapsed_seconds": time.monotonic() - started})
        raise
    finally:
        lock.unlink()


def tolerance_interaction(nominal_coarse, nominal_fine, tight_coarse, tight_fine):
    """Signed ODE shifts and their effect on a fixed spatial difference."""
    raw = budget.differential_temporal_change(nominal_coarse, nominal_fine, tight_coarse, tight_fine)
    denominator = abs(raw["signed_gap_at_coarse_dt"])
    quotient = lambda value: abs(value) / denominator if denominator else None
    return {"signed_spatial_gap_nominal": raw["signed_gap_at_coarse_dt"],
            "signed_spatial_gap_tight": raw["signed_gap_at_fine_dt"],
            "coarse_grid_tolerance_shift": raw["coarse_grid_temporal_change"],
            "fine_grid_tolerance_shift": raw["fine_grid_temporal_change"],
            "spatial_gap_shift": raw["difference_of_differences"],
            "compensated_four_value_difference": raw["compensated_four_value_difference"],
            "floating_point_identity_residual": raw["floating_point_identity_residual"],
            "absolute_nominal_spatial_gap": denominator,
            "coarse_shift_over_nominal_spatial_gap": quotient(raw["coarse_grid_temporal_change"]),
            "fine_shift_over_nominal_spatial_gap": quotient(raw["fine_grid_temporal_change"]),
            "gap_shift_over_nominal_spatial_gap": quotient(raw["difference_of_differences"]),
            "rigorous_error_bound": False, "convergence_established": False}


def analyze(directory):
    directory = Path(directory)
    plan = read_plan(directory)
    baseline_plan = previous.read_plan(BASELINE)
    summaries, fields, input_hashes = {}, {}, {}
    for level in LEVELS:
        nominal_name = previous.task_name(level, 2.5)
        nominal, nominal_receipt = previous.load_task(BASELINE, baseline_plan, nominal_name)
        name = task_name(level)
        tight, receipt = previous.load_task(directory, plan, name)
        for field in ("grid", "background", "initial_concentrations_m3"):
            require(nominal[field] == tight[field], "Tolerance pair changed initial/grid fields: " + field)
        summaries[f"r{level}"] = {"nominal": previous.summarize(nominal), "tight": previous.summarize(tight)}
        fields[f"r{level}"] = {"nominal": nominal, "tight": tight}
        relative = f"receipts/{name}.json"
        input_hashes[relative] = sha(previous.previous_audit.safe_file(directory, relative).read_bytes())
        input_hashes.update({part["path"]: part["sha256"] for part in receipt["parts"]})
    metrics = tuple(previous.convergence.METRIC_UNITS)
    interaction = {metric: tolerance_interaction(*[
        summaries[f"r{level}"][kind]["metrics"][metric]
        for kind, level in (("nominal", 4), ("nominal", 8), ("tight", 4), ("tight", 8))]) for metric in metrics}
    common = fields["r4"]["nominal"]["grid"]["z_edges_m"][::4]
    ozone = {name: budget.common_grid_ozone_budget(pair["nominal"], pair["tight"], common_edges_m=common)
             for name, pair in fields.items()}
    report = {"schema": SCHEMA, "status": "completed", "plan_sha256": plan["plan_sha256"],
              "source_binding_sha256": plan["source_binding"]["sha256"], "runtime": plan["runtime"],
              "new_coupled_runs": 2, "reused_coupled_runs": 2, "total_parameter_points": 4,
              "summaries": summaries, "tolerance_spatial_interaction": interaction,
              "ozone_nominal_minus_tight_common_cell_budgets": ozone,
              "input_files_sha256": input_hashes, "policy": plan["policy"],
              "historical_results_replaced": False, "archived_code_executed": False,
              "full_multidimensional_convergence_established": False,
              "observational_validation": False, "rigorous_error_bound": False,
              "limitations": ["Two tolerances measure sensitivity; no rigorous ODE-error bound follows.",
                              "Only r4 and r8 at dt2.5 are newly controlled; no new four-grid spatial series is formed.",
                              "Historical O3 height-convergence failure and original thresholds remain unchanged.",
                              "Spectral/angular resolution, prescribed backgrounds and temperature clipping remain fixed."]}
    require(read_plan(directory) == plan, "Plan changed during analysis")
    require(all(sha(previous.previous_audit.safe_file(directory, path).read_bytes()) == digest
                for path, digest in input_hashes.items()), "New result evidence changed during analysis")
    report["report_sha256"] = canonical(report)
    return report


def verify(directory):
    report = analyze(directory)
    require(previous.checked_json(Path(directory), "report.json") == report,
            "Stored report differs from independently reintegrated fields")
    return {"schema": SCHEMA, "verification_passed": True, "new_solver_calls": 0,
            "plan_sha256": report["plan_sha256"], "report_sha256": report["report_sha256"],
            "archived_code_executed": False, "verified_new_results": 2, "verified_reused_results": 2}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare", "run", "analyze", "verify"))
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args(argv)
    if args.command == "prepare":
        plan = prepare(args.directory)
        result = {"plan_sha256": plan["plan_sha256"], "tasks": list(plan["tasks"])}
    elif args.command == "run":
        require(1 <= args.workers <= 2, "workers must be 1 or 2")
        plan = read_plan(args.directory)
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            for future in as_completed([pool.submit(execute_task, str(args.directory), name)
                                        for name in plan["tasks"]]):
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
