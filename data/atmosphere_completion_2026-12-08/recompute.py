"""Recalculate the exact PR11 gallery once after source-bound integrity changes.

Seven saved cases, one component pack and five independent historical refinement
variants are separate tasks. No sequential duplicate refinement study is run.
Only a new build directory is written; published inputs come from immutable Git.

Example (after checking and announcing the finalized source binding):
  OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python \
    data/atmosphere_completion_2026-12-08/recompute.py \
    --expected-source-sha256 HASH --workers 4
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
RUNNER = Path(__file__).resolve()
sys.path.insert(0, str(ROOT))
BASELINE = "b8234a9a9bb6e467ebdedf3ec10027947ec8ec6e"
BASELINE_GALLERY = "demos/atmosphere-gallery.json"
BASELINE_GALLERY_SHA256 = "e352fc5be0a3bf8bcba76575f9f50f3f88b9397185091caaaa490ceda7c30a56"
BASELINE_BINDING = "cec6bc5abd01babdda47d97d15c68c8774e1c13c50900fe47f2dba8fee8196be"
DISORT = "labs/concave/advanced/validation/disort-comparison.json"
VARIANTS = ("baseline", "time_step_half", "spectral_step_half", "angular_double", "vertical_double")
IGNORED_COMPARISON_KEYS = frozenset({"source_binding", "elapsed_wall_s", "wall_seconds"})


def now():
    return datetime.now(timezone.utc).isoformat()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def strict_json(raw):
    def constant(value):
        raise ValueError("Nonfinite JSON constant: " + value)

    def pairs(values):
        result = {}
        for key, value in values:
            require(key not in result, "Duplicate JSON key: " + key)
            result[key] = value
        return result

    return json.loads(raw, parse_constant=constant, object_pairs_hook=pairs)


def json_bytes(value, *, compact=False):
    return (json.dumps(value, ensure_ascii=False, allow_nan=False,
                       indent=None if compact else 2,
                       separators=(",", ":") if compact else None) + "\n").encode()


def write_new(path, raw):
    """Publish complete bytes atomically without replacing earlier evidence."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".recompute-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def update_manifest(path, value):
    """Only this running index is updated; inputs, logs and results are retained."""
    temporary = path.with_suffix(".json.tmp")
    temporary.write_bytes(json_bytes(value))
    temporary.replace(path)


def check_sources(binding, runner_sha256):
    from labs.concave.advanced.coupled import source_binding
    require(source_binding() == binding, "Atmosphere sources changed during recomputation")
    require(sha(RUNNER) == runner_sha256, "Recomputation runner changed during execution")


def calculate(task, output, binding, runner_sha256):
    from labs.concave.advanced.artifacts import validate_components, validate_experiment
    from labs.concave.advanced.coupled import run_experiment
    from labs.concave.advanced.validate_coupled import metrics

    output = Path(output)
    began, started = now(), time.monotonic()
    progress_path = output / "progress" / (task["id"] + ".jsonl")
    progress_path.parent.mkdir(parents=True, exist_ok=True)
    with progress_path.open("x", encoding="utf-8") as log:
        def progress(value):
            log.write(json.dumps({"at_utc": now(), "elapsed_wall_s": time.monotonic() - started,
                                  **value}, ensure_ascii=False, allow_nan=False) + "\n")
            log.flush()

        progress({"status": "started", "task": task["id"], "kind": task["kind"]})
        try:
            check_sources(binding, runner_sha256)
            if task["kind"] == "components":
                from labs.concave.advanced.components import run_components
                # This API has no inner progress callback; keep explicit task boundaries.
                result = run_components(**task["parameters"])
                result["source_binding"] = binding
                validate_components(result, expected_binding=binding)
            else:
                result = run_experiment(task["parameters"], progress=progress)
                validate_experiment(result, expected_binding=binding,
                                    expected_case=task["parameters"]["case"],
                                    expected_parameters=task["parameters"])
                require(result["diagnostics"]["source_unchanged_during_run"] is True,
                        "Sources changed inside " + task["id"])
            require(result["parameters"] == task["parameters"], "Parameters changed: " + task["id"])
            check_sources(binding, runner_sha256)
            elapsed = time.monotonic() - started
            target = output / task["result_path"]
            write_new(target, json_bytes(result))
            record = {"id": task["id"], "kind": task["kind"], "name": task["name"],
                      "status": "completed", "started_at_utc": began, "finished_at_utc": now(),
                      "pid": os.getpid(), "elapsed_wall_s": elapsed,
                      "result_path": task["result_path"], "result_sha256": sha(target),
                      "result_bytes": target.stat().st_size,
                      "source_binding_sha256": binding["sha256"], "runner_sha256": runner_sha256,
                      "source_unchanged_during_task": True}
            if task["kind"] == "refinement":
                record["refinement_summary"] = {
                    "parameters": result["parameters"], "metrics": metrics(result),
                    "wall_seconds": elapsed,
                    "maximum_atom_relative_drift": max(abs(v) for v in result["diagnostics"]["relative_element_column_drift"].values()),
                    "diffuse_relative_balance_error": result["history"][-1]["diffuse_balance_relative_error"],
                    "source_unchanged_during_run": result["diagnostics"]["source_unchanged_during_run"],
                }
            progress({"status": "completed", "task": task["id"], "result_sha256": record["result_sha256"]})
        except Exception as error:
            progress({"status": "failed", "task": task["id"],
                      "error": {"type": type(error).__name__, "message": str(error)}})
            raise
    record["progress_log"] = progress_path.relative_to(output).as_posix()
    record["progress_log_sha256"] = sha(progress_path)
    return record


def strip_execution_metadata(value):
    if isinstance(value, dict):
        return {key: strip_execution_metadata(item) for key, item in value.items()
                if key not in IGNORED_COMPARISON_KEYS}
    if isinstance(value, list):
        return [strip_execution_metadata(item) for item in value]
    return value


def payload_digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def physical_comparison(original, packet):
    pairs = [("case:" + name, original["results"][name], packet["results"][name]) for name in original["results"]]
    pairs += [("components", original["components"], packet["components"]),
              ("coupled_refinements", original["validation"]["coupled"], packet["validation"]["coupled"]),
              ("historical_disort", original["validation"]["disort"], packet["validation"]["disort"]),
              ("complete_gallery", original, packet)]
    comparisons = {}
    for name, old, new in pairs:
        old, new = strip_execution_metadata(old), strip_execution_metadata(new)
        old_hash, new_hash = payload_digest(old), payload_digest(new)
        comparisons[name] = {"equal": old_hash == new_hash,
                             "baseline_payload_sha256": old_hash, "current_payload_sha256": new_hash}
    return {"schema": "keum.atmosphere-physical-comparison.v1", "baseline_commit": BASELINE,
            "baseline_gallery_sha256": BASELINE_GALLERY_SHA256,
            "ignored_keys_at_any_depth": sorted(IGNORED_COMPARISON_KEYS),
            "comparison": "Exact canonical JSON equality after excluding only the declared provenance/timing keys",
            "comparisons": comparisons, "all_equal": all(row["equal"] for row in comparisons.values()),
            "new_observational_validation": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-source-sha256", required=True)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--output", type=Path, default=ROOT / "build/atmosphere-completion-recompute")
    args = parser.parse_args(argv)
    require(re.fullmatch(r"[0-9a-f]{64}", args.expected_source_sha256) is not None,
            "Supply the announced final source SHA-256")
    require(1 <= args.workers <= 8, "Use one to eight workers")
    require(os.environ.get("OPENBLAS_NUM_THREADS") == os.environ.get("OMP_NUM_THREADS") == "1",
            "Set OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 before starting Python")
    output = args.output.resolve()
    require(output.is_relative_to(ROOT / "build") and not output.exists(),
            "Choose a new output directory under build/; existing evidence is never overwritten")
    raw = subprocess.check_output(["git", "show", BASELINE + ":" + BASELINE_GALLERY], cwd=ROOT)
    require(hashlib.sha256(raw).hexdigest() == BASELINE_GALLERY_SHA256, "Unexpected immutable baseline gallery")
    original = strict_json(raw)
    from labs.concave.advanced.artifacts import validate_gallery, validate_refinement
    from labs.concave.advanced.coupled import source_binding
    from labs.concave.advanced.viewer import render_viewer
    binding, runner_hash = source_binding(), sha(RUNNER)
    require(binding["sha256"] == args.expected_source_sha256, "Sources differ from the announced final freeze")
    baseline_binding = original["results"]["clear"]["source_binding"]
    require(baseline_binding["sha256"] == BASELINE_BINDING, "Unexpected baseline provenance")
    validate_gallery(original, expected_binding=baseline_binding)
    require(set(original["results"]) == {"clear", "overcast", "sunset", "twilight", "night", "airglow", "chemistry"},
            "Baseline must retain all seven saved cases")
    old_refinement = original["validation"]["coupled"]
    require(tuple(old_refinement["runs"]) == VARIANTS, "Unexpected historical refinement variants")
    tasks = [{"id": "case-" + name, "kind": "case", "name": name,
              "parameters": result["parameters"], "result_path": "cases/" + name + ".json",
              "historical_scheduling_seconds": result["diagnostics"]["elapsed_wall_s"]}
             for name, result in original["results"].items()]
    tasks.append({"id": "components", "kind": "components", "name": "components",
                  "parameters": original["components"]["parameters"], "result_path": "components.json",
                  "historical_scheduling_seconds": 0})
    tasks.extend({"id": "refinement-" + name, "kind": "refinement", "name": name,
                  "parameters": old_refinement["runs"][name]["parameters"],
                  "result_path": "refinements/" + name + ".json",
                  "historical_scheduling_seconds": old_refinement["runs"][name]["wall_seconds"]}
                 for name in VARIANTS)
    tasks.sort(key=lambda task: task["historical_scheduling_seconds"], reverse=True)
    require(len(tasks) == 13, "Expected exactly thirteen independent calculations")
    check_sources(binding, runner_hash)
    output.mkdir(parents=True)
    write_new(output / "inputs" / "baseline-gallery.json", raw)
    disort_raw = subprocess.check_output(["git", "show", BASELINE + ":" + DISORT], cwd=ROOT)
    require(strict_json(disort_raw) == original["validation"]["disort"], "Historical DISORT attachment differs")
    write_new(output / "inputs" / "historical-disort.json", disort_raw)
    started = time.monotonic()
    manifest = {
        "schema": "keum.atmosphere-completion-recompute.v1", "status": "running",
        "baseline_commit": BASELINE, "baseline_gallery_path": BASELINE_GALLERY,
        "baseline_gallery_sha256": BASELINE_GALLERY_SHA256,
        "runner": RUNNER.relative_to(ROOT).as_posix(), "runner_sha256": runner_hash,
        "source_binding": binding, "expected_source_sha256": args.expected_source_sha256,
        "checkout_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "checkout_scope": "Worktree inputs are identified by source_binding and runner hash; the checkout may have uncommitted completion edits",
        "workers": args.workers, "environment": {key: os.environ[key] for key in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS")},
        "started_at_utc": now(), "inputs": tasks, "completed": [], "failures": [],
        "calculation_count": 13, "duplicate_sequential_refinement_study": False,
        "historical_disort": {"path": DISORT, "sha256": hashlib.sha256(disort_raw).hexdigest(),
                              "rerun": False, "attachment_unchanged": True},
        "scope": "New calculations of the exact PR11 inputs; source-integrity refresh, not expanded physics, convergence proof, or observational validation",
    }
    update_manifest(output / "manifest.json", manifest)
    try:
        records = {}
        with ProcessPoolExecutor(max_workers=args.workers, mp_context=multiprocessing.get_context("spawn")) as executor:
            futures = {executor.submit(calculate, task, str(output), binding, runner_hash): task for task in tasks}
            for future in as_completed(futures):
                task = futures[future]
                try:
                    record = future.result()
                    records[task["id"]] = record
                    manifest["completed"].append({k: v for k, v in record.items() if k != "refinement_summary"})
                    print(json.dumps({"task": task["id"], "status": "completed",
                                      "elapsed_wall_s": record["elapsed_wall_s"], "result_sha256": record["result_sha256"]}), flush=True)
                except Exception as error:
                    failure = {"task": task["id"], "at_utc": now(),
                               "type": type(error).__name__, "message": str(error)}
                    manifest["failures"].append(failure)
                    print(json.dumps({"status": "failed", **failure}), flush=True)
                update_manifest(output / "manifest.json", manifest)
        require(not manifest["failures"], "Some independent calculations failed; completed results and diagnostics are preserved")
        require(len(records) == 13, "Incomplete calculation coverage")
        check_sources(binding, runner_hash)
        runs = {name: records["refinement-" + name]["refinement_summary"] for name in VARIANTS}
        reference = runs["baseline"]["metrics"]
        for run in runs.values():
            run["relative_change_from_baseline"] = {
                metric: (value - reference[metric]) / max(abs(value), abs(reference[metric]), 1e-30)
                for metric, value in run["metrics"].items()}
        convergence = {"schema": old_refinement["schema"], "source_binding": binding,
                       "source_unchanged_during_study": True, "purpose": old_refinement["purpose"],
                       "runs": runs, "limitations": old_refinement["limitations"]}
        validate_refinement(convergence, expected_binding=binding)
        write_new(output / "convergence.json", json_bytes(convergence))
        packet = deepcopy(original)
        packet["results"] = {name: strict_json((output / "cases" / (name + ".json")).read_bytes()) for name in original["results"]}
        packet["components"] = strict_json((output / "components.json").read_bytes())
        packet["validation"]["coupled"] = convergence
        require(packet["validation"]["disort"] == original["validation"]["disort"], "Historical DISORT evidence changed")
        validate_gallery(packet, expected_binding=binding)
        write_new(output / "gallery.json", json_bytes(packet, compact=True))
        html, viewer = render_viewer(packet)
        write_new(output / "atmosphere.html", html)
        write_new(output / "viewer-manifest.json", json_bytes(viewer))
        comparison = physical_comparison(original, packet)
        write_new(output / "physical-comparison.json", json_bytes(comparison))
        require(comparison["all_equal"], "Physical payload changed; exact comparison and all results were retained")
        check_sources(binding, runner_hash)
        manifest.update(status="completed", completed_at_utc=now(),
                        elapsed_wall_s=time.monotonic() - started, source_unchanged_during_run=True,
                        runner_unchanged_during_run=True, physical_payloads_equal=True,
                        gallery_sha256=sha(output / "gallery.json"), standalone_sha256=sha(output / "atmosphere.html"))
    except Exception as error:
        manifest.update(status="failed", failed_at_utc=now(), elapsed_wall_s=time.monotonic() - started,
                        error={"type": type(error).__name__, "message": str(error)})
        raise
    finally:
        manifest["files"] = [{"path": path.relative_to(output).as_posix(), "bytes": path.stat().st_size,
                              "sha256": sha(path)} for path in sorted(output.rglob("*"))
                             if path.is_file() and path.name not in {"manifest.json", "manifest.json.tmp"}]
        update_manifest(output / "manifest.json", manifest)
    print(json.dumps({"status": manifest["status"], "output": str(output),
                      "elapsed_wall_s": manifest["elapsed_wall_s"], "physical_payloads_equal": True}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
