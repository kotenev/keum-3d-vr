"""Recalculate all five original refinement variants concurrently.

Inputs come verbatim from the immutable published gallery. This runner changes
neither the numerical implementation nor its parameters, and writes only to a
new build directory. Each complete experiment is retained before aggregation.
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
BASELINE = "9a832b2bd26c8d7d760ef78cf4af824519aba359"
EXPECTED_BINDING = "cec6bc5abd01babdda47d97d15c68c8774e1c13c50900fe47f2dba8fee8196be"
VARIANTS = ("baseline", "time_step_half", "spectral_step_half", "angular_double", "vertical_double")


def now():
    return datetime.now(timezone.utc).isoformat()


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path, value):
    path = Path(path)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    temporary.replace(path)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def calculate(name, parameters, output, binding):
    from labs.concave.advanced.coupled import run_experiment, source_binding
    from labs.concave.advanced.validate_coupled import metrics

    require(source_binding() == binding, "Source binding changed before " + name)
    output = Path(output)
    began, started = now(), time.monotonic()
    with (output / (name + ".jsonl")).open("x") as log:
        def progress(value):
            log.write(json.dumps({"at": now(), "elapsed_wall_s": time.monotonic() - started,
                                  **value}, ensure_ascii=False, allow_nan=False) + "\n")
            log.flush()

        result = run_experiment(parameters, progress=progress)
    elapsed = time.monotonic() - started
    require(result["status"] == "completed", "Incomplete experiment: " + name)
    require(result["parameters"] == parameters, "Parameters changed: " + name)
    require(result["diagnostics"]["source_unchanged_during_run"] is True,
            "Source changed during experiment: " + name)
    require(result["source_binding"] == binding == source_binding(),
            "Source binding changed after " + name)
    path = output / (name + ".json")
    write(path, result)
    summary = {
        "parameters": result["parameters"], "metrics": metrics(result),
        "wall_seconds": elapsed,
        "maximum_atom_relative_drift": max(abs(v) for v in result["diagnostics"]["relative_element_column_drift"].values()),
        "diffuse_relative_balance_error": result["history"][-1]["diffuse_balance_relative_error"],
        "source_unchanged_during_run": result["diagnostics"]["source_unchanged_during_run"],
    }
    return {"name": name, "summary": summary, "started_at": began,
            "finished_at": now(), "pid": os.getpid(), "elapsed_wall_s": elapsed,
            "full_result": path.name, "full_result_sha256": sha(path),
            "progress_log": name + ".jsonl", "progress_log_sha256": sha(output / (name + ".jsonl")),
            "source_binding_sha256": binding["sha256"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build/atmosphere-parallel-refinements")
    parser.add_argument("--workers", type=int, default=5)
    args = parser.parse_args(argv)
    require(1 <= args.workers <= 5, "Use one to five independent workers")
    require(os.environ.get("OPENBLAS_NUM_THREADS") == os.environ.get("OMP_NUM_THREADS") == "1",
            "Run with OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1")
    output = args.output.resolve()
    require(output.is_relative_to(ROOT / "build") and not output.exists(),
            "Choose a new output directory under build/")
    raw = subprocess.check_output(["git", "show", BASELINE + ":demos/atmosphere-gallery.json"], cwd=ROOT)
    original = json.loads(raw)["validation"]["coupled"]
    require(tuple(original["runs"]) == VARIANTS, "Unexpected original refinement variants")
    inputs = {name: original["runs"][name]["parameters"] for name in VARIANTS}
    from labs.concave.advanced.coupled import source_binding
    from labs.concave.advanced.settings import json_ready
    binding = source_binding()
    require(binding["sha256"] == EXPECTED_BINDING, "Current source differs from the declared corrected implementation")
    output.mkdir(parents=True)
    runner_hash = sha(__file__)
    started = time.monotonic()
    manifest = {
        "schema": "keum.atmosphere-parallel-refinements.v1", "status": "running",
        "baseline_commit": BASELINE, "baseline_gallery_sha256": hashlib.sha256(raw).hexdigest(),
        "runner": Path(__file__).relative_to(ROOT).as_posix(), "runner_sha256": runner_hash,
        "source_binding": binding, "inputs": inputs, "workers": args.workers,
        "environment": {key: os.environ[key] for key in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS")},
        "started_at": now(), "completed": [],
        "scope": "New numerical runs with the exact five original refinement inputs; independent axes, not observational validation or a joint error bound.",
    }
    write(output / "manifest.json", manifest)
    try:
        with ProcessPoolExecutor(max_workers=args.workers, mp_context=multiprocessing.get_context("spawn")) as executor:
            futures = {executor.submit(calculate, name, inputs[name], str(output), binding): name for name in VARIANTS}
            completed = {}
            for future in as_completed(futures):
                record = future.result()
                name = record["name"]
                completed[name] = record["summary"]
                manifest["completed"].append({key: value for key, value in record.items() if key != "summary"})
                write(output / "manifest.json", manifest)
                print(json.dumps({"name": name, "elapsed_wall_s": record["elapsed_wall_s"],
                                  "full_result_sha256": record["full_result_sha256"]}), flush=True)
        require(binding == source_binding(), "Sources changed during the refinement study")
        require(sha(__file__) == runner_hash, "Runner changed during the refinement study")
        runs = {name: completed[name] for name in VARIANTS}
        reference = runs["baseline"]["metrics"]
        for run in runs.values():
            run["relative_change_from_baseline"] = {
                metric: (value - reference[metric]) / max(abs(value), abs(reference[metric]), 1e-30)
                for metric, value in run["metrics"].items()
            }
        convergence = json_ready({
            "schema": original["schema"], "source_binding": binding,
            "source_unchanged_during_study": binding == source_binding(),
            "purpose": original["purpose"], "runs": runs, "limitations": original["limitations"],
        })
        require(convergence["source_unchanged_during_study"] is True,
                "Sources changed before the final convergence result")
        write(output / "convergence.json", convergence)
        manifest.update(status="completed", completed_at=now(), elapsed_wall_s=time.monotonic() - started,
                        source_unchanged_during_study=True, convergence_sha256=sha(output / "convergence.json"))
        print(json.dumps({"status": "completed", "output": str(output / "convergence.json"),
                          "elapsed_wall_s": manifest["elapsed_wall_s"],
                          "convergence_sha256": manifest["convergence_sha256"]}), flush=True)
    except Exception as error:
        manifest.update(status="failed", failed_at=now(), elapsed_wall_s=time.monotonic() - started,
                        error={"type": type(error).__name__, "message": str(error)})
        raise
    finally:
        write(output / "manifest.json", manifest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
