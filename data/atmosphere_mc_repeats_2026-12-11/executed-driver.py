"""Distinct-seed vector Monte Carlo repetitions of the frozen cloud scene.

Cloud seed 7 remains fixed. Only the photon RNG seed changes. The unchanged
component builder supplies every optical/geometry argument before the first
photon is launched. The complete plan and source inventory precede all runs.
Verification re-reads full saved fields and never invokes the transport kernel.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
import gzip
import hashlib
import inspect
import json
import math
from pathlib import Path
import platform
import time
from unittest.mock import patch

import numpy as np
import scipy

from labs.concave.advanced import components, coupled, monte_carlo


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "keum.atmosphere-mc-distinct-seed-repeats.v1"
SEEDS = (1103, 2207, 3307, 4409)
PACKETS = 20000
PARAMETERS = {
    "n_packets": PACKETS, "seed": 7, "solar_elevation_deg": 30.0,
    "wavelength_nm": 550.0, "ionosphere_duration_s": 300.0,
    "cloud_times_s": [0.0, 60.0, 120.0], "wind_m_s": [10.0, 4.0, 0.0],
    "initial_relative_humidity": 1.01, "droplet_radius_um": 10.0,
}
PRIOR = Path("data/atmosphere_limits_2026-12-08/reports")
BUDGET_NAMES = ("escaped", "ground_absorbed", "atmosphere_absorbed", "unresolved", "missed_aperture")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def encoded(value):
    return (json.dumps(components._json_ready(value), ensure_ascii=False,
                       indent=2, sort_keys=True, allow_nan=False) + "\n").encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return sha(encoded(value))


def read(path):
    raw = Path(path).read_bytes()
    value = json.loads(gzip.decompress(raw) if Path(path).suffix == ".gz" else raw)
    encoded(value)  # Reject every nonfinite value, including nested fields.
    return value


def write_new(path, value, *, compressed=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = encoded(value)
    content = gzip.compress(raw, mtime=0) if compressed else raw
    with path.open("xb") as stream:
        stream.write(content)
    return {"sha256": sha(content), "bytes": len(content), "decoded_sha256": sha(raw)}


def now():
    return datetime.now(timezone.utc).isoformat()


def source_binding():
    binding = coupled.source_binding()
    files = {**binding["files_sha256"],
             "research_tools/atmosphere_mc_repeats.py": sha(Path(__file__).read_bytes())}
    return {"files_sha256": files, "sha256": canonical(files)}


def capture_scene():
    """Stop the original builder at its MC call; no photon is sampled here."""
    captured = {}

    class SceneCaptured(Exception):
        pass

    def capture(**kwargs):
        captured.update(kwargs)
        raise SceneCaptured()

    try:
        with patch.object(components, "simulate_spherical", side_effect=capture):
            components.run_components(**PARAMETERS)
    except SceneCaptured:
        pass
    require(bool(captured) and captured["seed"] == 7 and captured["n_packets"] == PACKETS,
            "Original builder did not supply the declared scene")
    callback = captured["optical_properties"]
    closure = inspect.getclosurevars(callback).nonlocals
    require(set(closure) == {"abs_per_water", "clear_optics", "initial_cloud", "phase", "sca_per_water"},
            "Original optical callback closure changed")
    cloud = closure["initial_cloud"]
    declaration = {
        "kernel_arguments_except_callback": {k: v for k, v in captured.items() if k != "optical_properties"},
        "callback_source_sha256": sha(inspect.getsource(callback).encode()),
        "callback_qualified_name": callback.__qualname__,
        "callback_closure": {k: v for k, v in closure.items() if k != "initial_cloud"},
        "initial_cloud": vars(cloud),
        "cloud_seed": 7, "photon_seed_in_builder": 7,
        "capture_did_not_execute_transport": True,
    }
    return captured, components._json_ready(declaration)


def prepare(directory):
    directory = Path(directory)
    require(not directory.exists(), "Preserve previous plans and executions; use a new directory")
    prior_plan = read(ROOT / PRIOR / "plan.json")
    require(prior_plan["tasks"]["components-20000"]["parameters"] == PARAMETERS,
            "Physical parameters differ from the original 20000-packet scenario")
    source = source_binding()
    _, scene = capture_scene()
    require(source_binding() == source, "Sources changed during scene preparation")
    prior_records = read(ROOT / PRIOR / "completion.json")["task_records"]
    plan = {
        "schema": SCHEMA, "prepared_at_utc": now(),
        "source_binding": source, "component_parameters": PARAMETERS,
        "cloud_seed": 7, "photon_seeds": list(SEEDS), "packets_per_seed": PACKETS,
        "total_scheduled_packets": len(SEEDS) * PACKETS, "max_parallel_workers": 2,
        "scene_sha256": canonical(scene),
        "original_files_sha256": {str(PRIOR / name): sha((ROOT / PRIOR / name).read_bytes())
                                  for name in ("plan.json", "completion.json", "monte-carlo-comparison.json")},
        "original_runtime_seconds": {name: prior_records[name]["wall_seconds"]
                                     for name in ("components-2000", "components-20000")},
        "only_kernel_argument_varied": "seed",
        "analysis_declared_before_runs": {
            "budget": "Every category: arithmetic mean, sample SD (ddof=1), between-run SE of mean, range, RMS internal history SE",
            "fields": "All 480 voxel values and 20 shell values: arithmetic mean, sample SD, between-run SE and RMS within-run SE",
            "noise_comparison": "Descriptive sample SD divided by RMS within-run SE; no pass threshold and no independence claim for different cells",
            "coverage": "Per-run unvisited cells and per-cell number of visited runs; zeros remain in the full grid",
            "retention": "All four scheduled seeds and all failures retained; no retries, reseeding, exclusion or stopping on a favorable result",
        },
        "new_acceptance_threshold": None, "original_gates_modified": False,
        "distinct_seed_stochastic_replicates": True,
        "formal_prng_stream_independence_proven": False,
        "independent_algorithm": False, "mystic_comparison": False,
        "observational_validation": False, "full_coupled_atmosphere_validation": False,
        "scope": "Same monochromatic polarized finite-cloud/aperture experiment; fixed cloud realization, different photon RNG seeds",
        "limitations": [
            "Four seeds are a small sample of Monte Carlo variation, not a proof of unbiasedness or uncertainty calibration.",
            "The existing kernel and Mie/Rayleigh implementation are reused; no independent radiative-transfer algorithm is compared.",
            "Straight photon segments omit refraction; no new weather, chemistry, ionosphere, or observational validation is performed.",
            "Different detector cells share photon histories and are correlated; per-cell noise ratios are descriptive only.",
        ],
    }
    plan["plan_sha256"] = canonical(plan)
    directory.mkdir(parents=True, exist_ok=False)
    write_new(directory / "scene.json", scene)
    (directory / "executed-driver.py").write_bytes(Path(__file__).read_bytes())
    write_new(directory / "plan.json", plan)
    return plan


def read_plan(directory):
    directory = Path(directory)
    plan = read(directory / "plan.json")
    require(plan["schema"] == SCHEMA and plan["plan_sha256"] == canonical(
        {k: v for k, v in plan.items() if k != "plan_sha256"}), "Frozen plan hash differs")
    require(plan["component_parameters"] == PARAMETERS and plan["photon_seeds"] == list(SEEDS)
            and plan["cloud_seed"] == 7 and plan["packets_per_seed"] == PACKETS
            and plan["total_scheduled_packets"] == 80000
            and plan["only_kernel_argument_varied"] == "seed", "Frozen experiment design differs")
    require(plan["new_acceptance_threshold"] is None and not plan["original_gates_modified"]
            and not plan["independent_algorithm"] and not plan["mystic_comparison"]
            and not plan["observational_validation"] and not plan["full_coupled_atmosphere_validation"],
            "Scientific scope changed")
    require(plan["source_binding"] == source_binding(), "Source bytes differ from preregistration")
    require((directory / "executed-driver.py").read_bytes() == Path(__file__).read_bytes(),
            "Executed driver differs from preregistered source")
    require(canonical(read(directory / "scene.json")) == plan["scene_sha256"], "Fixed physical scene changed")
    require(all(sha((ROOT / name).read_bytes()) == digest for name, digest in plan["original_files_sha256"].items()),
            "Historical scenario evidence changed")
    return plan


def validate_run(record, plan, seed):
    require(record["schema"] == SCHEMA and record["status"] == "completed"
            and record["plan_sha256"] == plan["plan_sha256"]
            and record["scene_sha256"] == plan["scene_sha256"]
            and record["photon_seed"] == seed and seed in SEEDS
            and record["cloud_seed"] == 7 and record["packets"] == PACKETS,
            "Run identity, scene, seed or photon budget differs")
    require(datetime.fromisoformat(plan["prepared_at_utc"]) <= datetime.fromisoformat(record["started_at_utc"])
            <= datetime.fromisoformat(record["finished_at_utc"]), "Run chronology precedes preregistration")
    result = record["result"]
    require(result["diagnostics"]["seed"] == seed and result["diagnostics"]["n_packets"] == PACKETS
            and result["diagnostics"]["polarisation"] is True
            and "Mie" in result["diagnostics"]["particle_phase"], "Wrong kernel execution")
    budget = result["budget"]
    require(set(budget["fractions"]) == set(BUDGET_NAMES)
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
                    and 0 <= v <= 1 + 1e-10 for v in budget["fractions"].values())
            and abs(math.fsum(budget["fractions"].values()) - 1) <= 1e-10
            and 0 <= budget["maximum_packet_closure_error"] <= 1e-10
            and budget["unfinished_included_in_budget"] is True, "Original photon conservation contract failed")
    require(0 <= result["diagnostics"]["maximum_degree_of_polarisation"] <= 1 + 1e-8,
            "Original physical Stokes bound failed")
    for key in ("fraction_standard_errors", "batch_fraction_standard_errors"):
        require(set(budget[key]) == set(BUDGET_NAMES) and all(
            math.isfinite(v) and v >= 0 for v in budget[key].values()), "Invalid budget uncertainty")
    voxel = result["voxel_detector"]
    require(voxel["shape"] == [24, 1, 20], "Detector shape changed")
    for container, value_key, error_key, shape in (
        (voxel, "actinic_photon_flux_m2_s_nm", "actinic_standard_error_m2_s_nm", (24, 1, 20)),
        (result, "actinic_photon_flux_m2_s_nm", "actinic_standard_error_m2_s_nm", (20,)),
    ):
        for key in (value_key, error_key):
            array = np.asarray(container[key], dtype=float)
            require(array.shape == shape and np.isfinite(array).all() and (array >= 0).all(),
                    "Invalid retained field or uncertainty")
    values = np.asarray(voxel["actinic_photon_flux_m2_s_nm"])
    require(np.array_equal(np.asarray(voxel["sampled_mask"]), values > 0)
            and voxel["unvisited_cells"] == int(np.count_nonzero(values == 0)), "Sampled-cell accounting differs")
    return record


def run_seed(directory, seed):
    directory = Path(directory)
    plan = read_plan(directory)
    require(seed in SEEDS, "Unregistered seed")
    result_path = directory / "results" / (str(seed) + ".json.gz")
    receipt_path = directory / "receipts" / (str(seed) + ".json")
    require(not result_path.exists() and not receipt_path.exists(), "No reruns or overwrites of completed seeds")
    started = now()
    write_new(directory / "attempts" / (str(seed) + ".json"), {
        "seed": seed, "started_at_utc": started, "plan_sha256": plan["plan_sha256"], "attempt": 1})
    tick = time.monotonic()
    try:
        arguments, scene = capture_scene()
        require(canonical(scene) == plan["scene_sha256"], "Rebuilt scene differs before photon sampling")
        arguments["seed"] = seed
        result = monte_carlo.simulate_spherical(**arguments)
        require(source_binding() == plan["source_binding"], "Sources changed during photon sampling")
        record = {
            "schema": SCHEMA, "status": "completed", "photon_seed": seed, "cloud_seed": 7,
            "packets": PACKETS, "plan_sha256": plan["plan_sha256"], "scene_sha256": plan["scene_sha256"],
            "started_at_utc": started, "finished_at_utc": now(), "wall_seconds": time.monotonic() - tick,
            "runtime": {"python": platform.python_version(), "numpy": np.__version__, "scipy": scipy.__version__},
            "result": components._json_ready(result),
        }
        validate_run(record, plan, seed)
        receipt = write_new(result_path, record, compressed=True)
        receipt.update(photon_seed=seed, plan_sha256=plan["plan_sha256"],
                       result_path=result_path.relative_to(directory).as_posix())
        write_new(receipt_path, receipt)
        return {"seed": seed, "status": "completed", "wall_seconds": record["wall_seconds"], **receipt}
    except Exception as error:
        write_new(directory / "failures" / (str(seed) + ".json"), {
            "seed": seed, "status": "failed", "started_at_utc": started,
            "finished_at_utc": now(), "plan_sha256": plan["plan_sha256"],
            "error_type": type(error).__name__, "error": str(error)})
        raise


def variation(values, internal_errors=None):
    values = np.asarray(values, dtype=float)
    require(len(values) == len(SEEDS) and np.isfinite(values).all(), "All four finite repetitions required")
    sd = np.std(values, axis=0, ddof=1)
    result = {"mean": np.mean(values, axis=0), "sample_sd": sd,
              "between_run_standard_error_of_mean": sd / math.sqrt(len(SEEDS)),
              "minimum": np.min(values, axis=0), "maximum": np.max(values, axis=0)}
    if internal_errors is not None:
        errors = np.asarray(internal_errors, dtype=float)
        require(errors.shape == values.shape and np.isfinite(errors).all() and (errors >= 0).all(),
                "Invalid within-run errors")
        rms = np.sqrt(np.mean(errors**2, axis=0))
        result["rms_within_run_standard_error"] = rms
        ratio = np.divide(sd, rms, out=np.zeros_like(sd), where=rms > 0)
        result["sd_over_rms_internal_error"] = np.where(rms > 0, ratio, None).tolist()
    return components._json_ready(result)


def summarize(plan, records):
    require(set(records) == set(SEEDS), "Missing or extra seed; cannot select favorable repeats")
    for seed, record in records.items():
        validate_run(record, plan, seed)
    results = [records[seed]["result"] for seed in SEEDS]
    fields = [r["voxel_detector"] for r in results]
    values = np.asarray([f["actinic_photon_flux_m2_s_nm"] for f in fields])
    errors = np.asarray([f["actinic_standard_error_m2_s_nm"] for f in fields])
    voxel = variation(values, errors)
    voxel.update(shape=[24, 1, 20], visited_run_count=np.sum(values > 0, axis=0).tolist(),
                 grid_cells=480, uncertainty_ratio_is_a_descriptive_diagnostic=True)
    budgets = {name: variation([r["budget"]["fractions"][name] for r in results],
                              [r["budget"]["fraction_standard_errors"][name] for r in results])
               for name in BUDGET_NAMES}
    per_run = []
    for seed, r, value, error in zip(SEEDS, results, values, errors):
        mask = value > 0
        relative = np.divide(error, value, out=np.zeros_like(error), where=mask)
        per_run.append({
            "photon_seed": seed, "cloud_seed": 7, "packets": PACKETS,
            "wall_seconds": records[seed]["wall_seconds"], "budget": r["budget"],
            "diagnostics": r["diagnostics"], "unvisited_cells": r["voxel_detector"]["unvisited_cells"],
            "median_relative_standard_error_sampled": float(np.median(relative[mask])) if mask.any() else None,
            "maximum_relative_standard_error_sampled": float(np.max(relative[mask])) if mask.any() else None,
            "equal_volume_voxel_mean_photon_flux": float(np.mean(value)),
        })
    report = {
        "schema": SCHEMA, "status": "complete_four_seeds", "plan_sha256": plan["plan_sha256"],
        "source_binding_sha256": plan["source_binding"]["sha256"], "scene_sha256": plan["scene_sha256"],
        "seed_count": 4, "photon_seeds": list(SEEDS), "total_packets": 80000,
        "new_transport_runs": 4, "new_transport_runs_during_analysis": 0,
        "distinct_seed_stochastic_replicates": True, "formal_prng_stream_independence_proven": False,
        "independent_algorithm": False, "mystic_comparison": False, "observational_validation": False,
        "new_acceptance_threshold": None, "statistical_significance_claimed": False,
        "per_run": per_run, "budget_between_run_variation": budgets,
        "voxel_between_run_variation": voxel,
        "shell_between_run_variation": variation(
            [r["actinic_photon_flux_m2_s_nm"] for r in results],
            [r["actinic_standard_error_m2_s_nm"] for r in results]),
        "equal_volume_voxel_mean_between_run_variation": variation(
            [float(np.mean(value)) for value in values]),
        "note_on_field_average_uncertainty": "Between-run variation uses four whole-field means; per-cell internal errors are not averaged as if cells were independent.",
        "maximum_packet_closure_error": max(r["budget"]["maximum_packet_closure_error"] for r in results),
        "maximum_absolute_fraction_sum_residual": max(abs(math.fsum(r["budget"]["fractions"].values()) - 1) for r in results),
        "limitations": plan["limitations"],
    }
    report["report_sha256"] = canonical(report)
    return report


def analyze(directory):
    directory = Path(directory)
    plan = read_plan(directory)
    require(not (directory / "failures").exists(), "Retained failed run prevents complete-four-seed claim")
    expected_names = {str(seed) + ".json.gz" for seed in SEEDS}
    require({p.name for p in (directory / "results").iterdir()} == expected_names, "Full exact run inventory required")
    records = {}
    for seed in SEEDS:
        receipt = read(directory / "receipts" / (str(seed) + ".json"))
        expected_path = "results/" + str(seed) + ".json.gz"
        require(receipt["result_path"] == expected_path and receipt["photon_seed"] == seed
                and receipt["plan_sha256"] == plan["plan_sha256"], "Receipt belongs to another run")
        raw = (directory / expected_path).read_bytes()
        require(sha(raw) == receipt["sha256"] and len(raw) == receipt["bytes"]
                and sha(gzip.decompress(raw)) == receipt["decoded_sha256"], "Retained raw report bytes changed")
        record = read(directory / expected_path)
        attempt = read(directory / "attempts" / (str(seed) + ".json"))
        require(attempt == {"seed": seed, "started_at_utc": record["started_at_utc"],
                            "plan_sha256": plan["plan_sha256"], "attempt": 1}, "Attempt chronology changed")
        records[seed] = record
    return summarize(plan, records)


def verify(directory):
    directory = Path(directory)
    report = analyze(directory)
    require(report == read(directory / "report.json"), "Saved inter-run analysis differs from full raw fields")
    return {"schema": SCHEMA, "verification_passed": True, "new_solver_calls": 0,
            "seed_count": 4, "total_retained_packets": 80000,
            "report_sha256": report["report_sha256"], "plan_sha256": report["plan_sha256"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare", "run", "analyze", "verify"))
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--workers", type=int, choices=(1, 2), default=2)
    args = parser.parse_args(argv)
    if args.command == "prepare":
        result = prepare(args.directory)
        print(json.dumps({key: result[key] for key in ("plan_sha256", "photon_seeds", "total_scheduled_packets")}))
    elif args.command == "run":
        plan = read_plan(args.directory)
        failures = []
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            futures = {pool.submit(run_seed, str(args.directory), seed): seed for seed in plan["photon_seeds"]}
            for future in as_completed(futures):
                try:
                    print(json.dumps(future.result()), flush=True)
                except Exception as error:
                    failures.append({"seed": futures[future], "error": str(error)})
                    print(json.dumps(failures[-1]), flush=True)
        return int(bool(failures))
    elif args.command == "analyze":
        result = analyze(args.directory)
        write_new(args.directory / "report.json", result)
        print(json.dumps({key: result[key] for key in ("status", "seed_count", "total_packets", "report_sha256")}))
    else:
        print(json.dumps(verify(args.directory)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
