"""Freeze and execute the atmospheric limits campaign without relabelling history.

Each distinct normalized parameter set is calculated once. Gallery and study
references to the same result are declared reuse, not independent replications.
All original checkpoints, failed attempts, parameters and source hashes remain.
Run with OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 and a fresh build directory.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from labs.concave.advanced import artifacts, study
from labs.concave.advanced.coupled import run_experiment, source_binding
from labs.concave.advanced.settings import Experiment, json_ready
from labs.concave.advanced.validate_coupled import metrics

BASELINE = "c3497614b4930c6f3f96ebe9af85c42b8a85bc1d"
SCHEMA = "keum.atmosphere-limits-campaign.v1"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def write(path, value):
    study._write_new(Path(path), value)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def plan_campaign(output):
    output = Path(output).resolve()
    require(output.is_relative_to(ROOT / "build") and not output.exists(), "Use a fresh build directory")
    raw = subprocess.check_output(["git", "show", BASELINE + ":demos/atmosphere-gallery.json"], cwd=ROOT)
    original = json.loads(raw)
    binding = source_binding()
    tasks, aliases, parameter_ids = {}, {}, {}

    def add(alias, parameters, *, kind="experiment"):
        normalized = Experiment.from_dict(parameters).to_dict() if kind == "experiment" else parameters
        key = study.canonical_sha256({"kind": kind, "parameters": normalized})
        if key not in parameter_ids:
            name = alias.replace(":", "-")
            parameter_ids[key] = name
            tasks[name] = {"id": name, "kind": kind, "parameters": normalized, "parameters_sha256": key}
        aliases[alias] = parameter_ids[key]

    gallery = {}
    for case, old in original["results"].items():
        parameters = Experiment.from_dict({**old["parameters"], "vertical_refinement": 2,
                                           "upper_boundary_screen": "reference_o2"}).to_dict()
        gallery[case] = parameters
        add("gallery:" + case, parameters)

    plans = {}
    for case in ("clear", "overcast"):
        parameters = {**gallery[case], "vertical_refinement": 1}
        plans[case] = study.make_plan(parameters, variants={"baseline": {},
            "height_2": {"vertical_refinement": 2}, "height_3": {"vertical_refinement": 3},
            "height_4": {"vertical_refinement": 4}}, relative_tolerance=.05)
        for variant, changes in plans[case]["variants"].items():
            add("study:" + case + ":" + variant, {**parameters, **changes})
        add("unscreened:" + case, {**gallery[case], "upper_boundary_screen": "none"})
    add("unscreened:twilight", {**gallery["twilight"], "upper_boundary_screen": "none"})

    # This preserves the explicitly coarse short refinement contract, separately
    # from the new full-scenario height studies and the current gallery.
    refinement_base = dict(case="clear", duration_s=20, coupling_step_s=20,
        uv_step_nm=20, visible_step_nm=25, n_streams=2, vertical_refinement=1,
        eddy_diffusivity_m2_s=10, upper_boundary_screen="none")
    refinements = {"baseline": {}, "time_step_half": {"coupling_step_s": 10},
        "spectral_step_half": {"uv_step_nm": 10, "visible_step_nm": 12.5},
        "angular_double": {"n_streams": 4}, "vertical_double": {"vertical_refinement": 2}}
    for variant, changes in refinements.items():
        add("refinement:" + variant, {**refinement_base, **changes})
    component_parameters = dict(original["components"]["parameters"])
    component_parameters["n_packets"] = 20000
    add("components:20000", component_parameters, kind="components")
    add("components:2000", {**component_parameters, "n_packets": 2000}, kind="components")
    plan = {"schema": SCHEMA, "created_at_utc": now(), "source_binding": binding,
        "runner_sha256": sha(__file__), "historical_parameter_source_commit": BASELINE,
        "historical_gallery_sha256": hashlib.sha256(raw).hexdigest(),
        "tasks": tasks, "aliases": aliases, "study_plans": plans,
        "gallery_cases": list(gallery), "refinement_variants": list(refinements),
        "physical_comparisons": ["clear", "overcast", "twilight"],
        "numerical_relative_tolerance": .05,
        "monte_carlo_comparison": "Same declared seed and scene, larger packet count; not independent replications or a monotonic-error guarantee",
        "observational_validation": False,
        "reuse_policy": "One fresh calculation per distinct normalized parameter set; named aliases share that exact result"}
    plan["plan_sha256"] = study.canonical_sha256(plan)
    write(output / "plan.json", plan)
    return plan


def check(plan):
    require(plan["schema"] == SCHEMA, "Wrong campaign schema")
    require(plan["plan_sha256"] == study.canonical_sha256({k: v for k, v in plan.items() if k != "plan_sha256"}),
            "Changed campaign plan")
    require(plan["runner_sha256"] == sha(__file__), "Changed campaign runner")
    require(plan["source_binding"] == source_binding(), "Changed numerical sources")


def calculate(task, plan, output, attempt):
    from labs.concave.advanced.components import run_components
    output = Path(output)
    check(plan)
    began = time.monotonic()
    log_path = output / "progress" / f'{task["id"]}-attempt-{attempt:03d}.jsonl'
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("x", encoding="utf-8") as log:
        def progress(value):
            log.write(json.dumps({"at_utc": now(), "elapsed_wall_s": time.monotonic()-began, **value}, ensure_ascii=False)+"\n")
            log.flush()
        progress({"status": "started", "task": task["id"]})
        try:
            if task["kind"] == "components":
                result = run_components(**task["parameters"])
                result["source_binding"] = plan["source_binding"]
                result["source_unchanged_during_run"] = True
                artifacts.validate_components(result, expected_binding=plan["source_binding"])
            else:
                result = run_experiment(task["parameters"], progress=progress)
                artifacts.validate_experiment(result, expected_binding=plan["source_binding"],
                                              expected_parameters=task["parameters"])
            check(plan)
            result_path = output / "results" / (task["id"] + ".json")
            write(result_path, result)
            record = {"task": task["id"], "status": "completed", "attempt": attempt,
                "wall_seconds": time.monotonic()-began, "finished_at_utc": now(),
                "result_path": result_path.relative_to(output).as_posix(), "result_sha256": sha(result_path),
                "bytes": result_path.stat().st_size, "source_binding_sha256": plan["source_binding"]["sha256"]}
            if task["kind"] == "experiment":
                record["metrics"] = metrics(result)
            write(output / "records" / (task["id"] + ".json"), record)
            progress({"status": "completed", "result_sha256": record["result_sha256"]})
            return record
        except Exception as error:
            progress({"status": "failed", "type": type(error).__name__, "message": str(error)})
            raise


def execute(output, workers):
    output = Path(output).resolve()
    require(output.is_relative_to(ROOT / "build"), "Campaign outputs must be inside build/")
    require(os.environ.get("OPENBLAS_NUM_THREADS") == os.environ.get("OMP_NUM_THREADS") == "1",
            "Set OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1")
    require(1 <= workers <= 8, "Use one to eight workers")
    plan = json.loads((output / "plan.json").read_bytes())
    check(plan)
    pending, records = [], {}
    for name, task in plan["tasks"].items():
        path = output / "records" / (name + ".json")
        if not path.exists():
            require(not (output / "results" / (name + ".json")).exists(),
                    "Unindexed completed result needs an explicit recovery audit, not overwrite")
            pending.append(task)
            continue
        record = json.loads(path.read_bytes())
        require(record["task"] == name and record["source_binding_sha256"] == plan["source_binding"]["sha256"], "Wrong saved task record")
        result_path = output / record["result_path"]
        require(result_path.resolve().is_relative_to(output) and sha(result_path) == record["result_sha256"], "Changed result bytes")
        result = json.loads(result_path.read_bytes())
        if task["kind"] == "experiment":
            artifacts.validate_experiment(result, expected_binding=plan["source_binding"], expected_parameters=task["parameters"])
        else:
            artifacts.validate_components(result, expected_binding=plan["source_binding"])
            require(result["parameters"] == task["parameters"], "Changed component parameters")
        records[name] = record
    attempts = sorted(output.glob("attempt-*.json"))
    attempt = len(attempts) + 1
    failures = {}
    if pending:
        with ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn")) as pool:
            futures = {pool.submit(calculate, task, plan, output, attempt): task["id"] for task in pending}
            for future in as_completed(futures):
                name = futures[future]
                try:
                    records[name] = future.result()
                    print(json.dumps({"task": name, "status": "completed", "wall_seconds": records[name]["wall_seconds"]}), flush=True)
                except Exception as error:
                    failures[name] = {"type": type(error).__name__, "message": str(error)}
                    print(json.dumps({"task": name, "status": "failed", "error": failures[name]}), flush=True)
        write(output / f"attempt-{attempt:03d}.json", {"plan_sha256": plan["plan_sha256"],
            "finished_at_utc": now(), "completed_tasks": sorted(records), "failures": failures})
    check(plan)
    require(not failures, "Campaign failures preserved; repair the cause and resume the same unmodified plan if applicable")
    require(set(records) == set(plan["tasks"]), "Incomplete campaign")
    return plan, records


def assemble(output, plan, records):
    from labs.concave.advanced.viewer import render_viewer
    from research_tools.atmosphere_convergence import analyze_study
    output = Path(output)
    check(plan)

    def result(alias):
        return json.loads((output / records[plan["aliases"][alias]]["result_path"]).read_bytes())

    for case, subplan in plan["study_plans"].items():
        directory = output / "studies" / case
        write(directory / "plan.json", subplan)
        for variant in subplan["variants"]:
            alias = "study:" + case + ":" + variant
            record = records[plan["aliases"][alias]]
            write(directory / (variant + ".json"), study._checkpoint(subplan, variant, result(alias), record["wall_seconds"]))
        # All full, freshly calculated checkpoints are verified by the regular
        # resume path. This operation must not execute a second numerical run.
        study.run_study(subplan, directory, resume=True)
        write(output / (case + "-height-convergence.json"), analyze_study(directory))

    runs = {}
    for name in plan["refinement_variants"]:
        r = result("refinement:" + name)
        record = records[plan["aliases"]["refinement:" + name]]
        runs[name] = {"parameters": r["parameters"], "metrics": metrics(r),
            "wall_seconds": record["wall_seconds"],
            "maximum_atom_relative_drift": max(abs(v) for v in r["diagnostics"]["relative_element_column_drift"].values()),
            "diffuse_relative_balance_error": r["history"][-1]["diffuse_balance_relative_error"],
            "source_unchanged_during_run": True}
    for run in runs.values():
        run["relative_change_from_baseline"] = {key: (value-runs["baseline"]["metrics"][key])/max(abs(value), abs(runs["baseline"]["metrics"][key]), 1e-30)
            for key, value in run["metrics"].items()}
    refinement = {"schema": "keum.atmosphere-refinement.v1", "source_binding": plan["source_binding"],
        "source_unchanged_during_study": True, "purpose": "Short unscreened reference sensitivity, separate from the screened gallery height sequence",
        "runs": runs, "limitations": ["Single refinements do not establish an error bound or empirical accuracy."]}
    artifacts.validate_refinement(refinement, expected_binding=plan["source_binding"])
    gallery = {"schema": "keum.atmosphere-gallery.v2", "mode": "declared_screened_reference_examples",
        "results": {case: result("gallery:" + case) for case in plan["gallery_cases"]},
        "components": result("components:20000"), "observational_validation": False,
        "validation": {"coupled": refinement, "disort": json.loads(artifacts.DISORT_PATH.read_bytes())}}
    artifacts.validate_gallery(gallery, expected_binding=plan["source_binding"])
    write(output / "gallery.json", gallery)
    raw, export = render_viewer(gallery)
    with (output / "atmosphere.html").open("xb") as stream:
        stream.write(raw)
    write(output / "viewer-manifest.json", export)
    comparison = {}
    for case in plan["physical_comparisons"]:
        before, after = metrics(result("unscreened:" + case)), metrics(result("gallery:" + case))
        comparison[case] = {"unscreened": before, "reference_o2": after,
            "change_relative_to_unscreened": {key: None if before[key] == 0 else (after[key]-before[key])/abs(before[key]) for key in before},
            "only_changed_parameter": "upper_boundary_screen"}
    write(output / "screen-comparison.json", {"schema": "keum.upper-screen-comparison.v1", "plan_sha256": plan["plan_sha256"],
        "source_binding": plan["source_binding"], "cases": comparison, "observational_validation": False})
    mc = {n: result("components:" + n)["monte_carlo"]["summary"] for n in ("2000", "20000")}
    write(output / "monte-carlo-comparison.json", {"schema": "keum.monte-carlo-resolution-comparison.v1",
        "description": plan["monte_carlo_comparison"], "source_binding": plan["source_binding"], "summaries": mc})
    check(plan)
    write(output / "completion.json", {"schema": SCHEMA, "status": "completed", "plan_sha256": plan["plan_sha256"],
        "source_binding_sha256": plan["source_binding"]["sha256"], "tasks_completed": len(records),
        "aliases": plan["aliases"], "task_records": records, "finished_at_utc": now(),
        "gallery_sha256": sha(output / "gallery.json"), "html_sha256": sha(output / "atmosphere.html")})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "run", "assemble"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    if args.action == "plan":
        plan = plan_campaign(args.output)
        print(json.dumps({"status": "planned", "tasks": len(plan["tasks"]), "plan_sha256": plan["plan_sha256"], "source_binding_sha256": plan["source_binding"]["sha256"]}))
    else:
        plan, records = execute(args.output, args.workers)
        if args.action == "assemble":
            assemble(args.output, plan, records)


if __name__ == "__main__":
    main()
