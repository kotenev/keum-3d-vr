"""Append-only ozone study on grids aligned with prescribed coefficient knots.

The legacy height family crosses native AFGL and temperature-parameterization
knots. This opt-in research family includes those knots before subdivision;
it changes neither the physical interpolants nor the historical GCI policy.
Its outcome is new evidence, never a replacement of the negative legacy result.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal, localcontext
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import time

import numpy as np
import scipy

from labs.concave.advanced import chemistry, coupled, photodata
from labs.concave.advanced.settings import Experiment
from research_tools import atmosphere_convergence as convergence
from research_tools import atmosphere_grouped_radiation as backend

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "keum.ozone-knot-aligned.v1"
GRID_POLICY = "afgl_and_temperature_knots_v1"
LEVELS = [1, 2, 3, 4]
PART_BYTES = 8 * 1024 * 1024
THREADS = {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"}
# Explicit non-tabular temperature branches in photodata.cross_sections and
# quantum_yields. Tabular and chemistry-domain knots are read from pinned data.
ANALYTIC_TEMPERATURE_KNOTS = [150, 194, 200, 233, 240, 295, 300, 320, 360, 400]


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return sha(json.dumps(value, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False, allow_nan=False).encode())


def write_new(path, value):
    path = Path(path)
    raw = value if isinstance(value, bytes) else (json.dumps(
        value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(raw)


def temperature_knots():
    knots = set(ANALYTIC_TEMPERATURE_KNOTS)
    for table in photodata._read("photochemical_spectra.json")["tables"].values():
        if len(table["temperature_K"]) > 1:
            knots.update(table["temperature_K"])
    for reaction in chemistry.load_mechanism()["reactions"]:
        knots.update(reaction.get("valid_T_K") or [])
    return sorted(float(t) for t in knots)


def aligned_base_edges(config):
    """Split every piecewise-linear temperature branch at all rate-table knots."""
    original, _ = Experiment.grids(replace(config, vertical_refinement=1))
    profile = photodata._read("atmosphere_reference.json")
    heights, temperatures = profile["altitude_m"], profile["T_K"]
    lower, upper = float(original[0]), float(original[-1])
    edges = set(float(z) for z in original)
    edges.update(float(z) for z in heights if lower < z < upper)
    for z0, z1, t0, t1 in zip(heights, heights[1:], temperatures, temperatures[1:]):
        for value in temperature_knots():
            if min(t0, t1) < value < max(t0, t1):
                crossing = z0 + (z1-z0) * (value-t0) / (t1-t0)
                if lower < crossing < upper:
                    edges.add(float(crossing))
    return np.array(sorted(edges))


@dataclass(frozen=True)
class AlignedExperiment(backend.ResearchExperiment):
    vertical_grid_policy: str = GRID_POLICY

    def validate(self):
        require(self.vertical_grid_policy == GRID_POLICY, "Unknown aligned grid policy")
        require(self.vertical_profile_policy == "conservative", "Aligned study requires conservative profiles")
        value = asdict(self)
        value.pop("vertical_grid_policy")
        backend.ResearchExperiment(**value).validate()

    def grids(self):
        _, waves = Experiment.grids(self)
        base = aligned_base_edges(self)
        count = self.vertical_refinement
        edges = np.concatenate([np.linspace(a, b, count+1)[:-1]
                                for a, b in zip(base[:-1], base[1:])] + [base[-1:]])
        return edges, waves


def run_experiment(value, *, progress=None):
    config = value if isinstance(value, AlignedExperiment) else AlignedExperiment.from_dict(value)
    result = backend.batched._bind(coupled.run_experiment, Experiment=AlignedExperiment,
        _radiation_state=backend._radiation_state)(config, progress=progress)
    result["execution_backend"] = {
        "name": "grouped_spectral_paths.knot_aligned.v1",
        "source_sha256": sha(Path(__file__).read_bytes()),
        "grouped_kernel_sha256": sha(Path(backend.__file__).read_bytes()),
        "batched_kernel_sha256": sha(Path(backend.batched.__file__).read_bytes()),
        "physical_interpolants_changed": False,
        "grid_policy": GRID_POLICY,
        "independent_physical_validation": False,
    }
    return result


def sources():
    paths = [Path(__file__), Path(backend.__file__), Path(backend.batched.__file__),
             Path(convergence.__file__)]
    return {p.relative_to(ROOT).as_posix(): sha(p.read_bytes()) for p in paths}


def prepare(directory):
    directory = Path(directory)
    require(not directory.exists() or not any(directory.iterdir()), "Evidence directory must be empty")
    historical_path = ROOT / "data/ozone_resolved_2026-12-11/plan.json"
    historical = json.loads(historical_path.read_bytes())
    base = historical["tasks"]["r16_height"]["parameters"]
    tasks = {}
    for level in LEVELS:
        tasks[f"r{level}_height"] = {**base, "vertical_refinement": level,
                                     "vertical_grid_policy": GRID_POLICY}
    for role, step, rtol in [("time-control", 1.25, 1e-8), ("ode-control", 2.5, 1e-9)]:
        for level in LEVELS[-2:]:
            tasks[f"r{level}_{role}"] = {**base, "vertical_refinement": level,
                "vertical_grid_policy": GRID_POLICY, "coupling_step_s": step,
                "chemistry_rtol": rtol}
    configs = {name: AlignedExperiment.from_dict(params) for name, params in tasks.items()}
    plan = {"schema": SCHEMA, "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "sources_sha256": sources(), "physical_sources": coupled.source_binding(),
        "runtime": {"python": platform.python_version(), "numpy": np.__version__, "scipy": scipy.__version__},
        "historical_plan_path": historical_path.relative_to(ROOT).as_posix(),
        "historical_plan_file_sha256": sha(historical_path.read_bytes()),
        "tasks": tasks, "height_levels": LEVELS,
        "base_edges_m": aligned_base_edges(configs["r1_height"]).tolist(),
        "temperature_knots_K": temperature_knots(),
        "cell_counts": {name: len(config.grids()[0])-1 for name, config in configs.items()},
        "policy": dict(convergence.POLICY), "control_contamination_limit_fraction": .1,
        "thread_environment": THREADS, "historical_results_replaced": False,
        "observational_validation": False, "full_multidimensional_convergence_established": False,
        "hypothesis": "Cells crossing prescribed profile and temperature-parameterization knots may contaminate the legacy leading-error expansion; aligning all such knots tests this explanation.",
        "scope": "Same 20-second prescribed clear-sky exterior column, spectral grid, angular rule, radiation and chemistry operators. Only the vertical family changes.",
        "analysis": "Four predeclared levels and unchanged unequal-refinement Richardson/GCI policy; control the spatial difference on the two finest levels. No subset selection after results.",
        "interpretation": "New grid-family evidence does not erase the old failed gate, establish physical accuracy or prove that knot crossing is the sole cause.",
    }
    plan["plan_sha256"] = canonical(plan)
    for relative in plan["sources_sha256"]:
        write_new(directory / "executed-sources" / relative, (ROOT/relative).read_bytes())
    write_new(directory/"plan.json", plan)
    return plan


def read_plan(directory):
    plan = json.loads((Path(directory)/"plan.json").read_bytes())
    require(plan["schema"] == SCHEMA, "Unknown campaign")
    require(plan["plan_sha256"] == canonical({k: v for k, v in plan.items() if k != "plan_sha256"}), "Plan changed")
    require(plan["sources_sha256"] == sources(), "Campaign implementation changed")
    require(plan["physical_sources"] == coupled.source_binding(), "Physical implementation changed")
    require(plan["policy"] == convergence.POLICY and plan["height_levels"] == LEVELS, "Acceptance policy changed")
    require(plan["historical_plan_file_sha256"] == sha((ROOT/plan["historical_plan_path"]).read_bytes()), "Historical plan changed")
    for relative, digest in plan["sources_sha256"].items():
        require(sha((Path(directory)/"executed-sources"/relative).read_bytes()) == digest, "Archived source changed")
    return plan


def execute(directory, name):
    directory = Path(directory)
    plan = read_plan(directory)
    require(name in plan["tasks"], "Task absent from fixed plan")
    require(plan["runtime"] == {"python": platform.python_version(), "numpy": np.__version__, "scipy": scipy.__version__}, "Runtime changed")
    if (directory/"receipts"/f"{name}.json").exists():
        load(directory, name)
        return {"task": name, "status": "verified-existing"}
    require(all(os.environ.get(k) == v for k, v in THREADS.items()), "Thread environment differs")
    start = time.monotonic()
    log = directory/"progress"/f"{name}.jsonl"
    log.parent.mkdir(exist_ok=True)
    try:
        with log.open("x") as stream:
            def progress(event):
                stream.write(json.dumps({"elapsed_seconds": time.monotonic()-start, **event})+"\n")
                stream.flush()
            result = run_experiment(plan["tasks"][name], progress=progress)
        require(read_plan(directory) == plan, "Plan changed during execution")
        raw = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        packed = gzip.compress(raw, compresslevel=6, mtime=0)
        parts = []
        for offset in range(0, len(packed), PART_BYTES):
            part = packed[offset:offset+PART_BYTES]
            path = f"results/{name}.json.gz.part{len(parts):03d}"
            write_new(directory/path, part)
            parts.append({"path": path, "bytes": len(part), "sha256": sha(part)})
        receipt = {"task": name, "parameters": plan["tasks"][name],
            "plan_sha256": plan["plan_sha256"], "result_sha256": sha(raw),
            "compressed_sha256": sha(packed), "compressed_bytes": len(packed), "parts": parts,
            "elapsed_seconds": time.monotonic()-start,
            "completed_at_utc": datetime.now(timezone.utc).isoformat(),
            "source_unchanged_during_run": result["diagnostics"]["source_unchanged_during_run"]}
        write_new(directory/"receipts"/f"{name}.json", receipt)
        compact = {"task": name, "plan_sha256": plan["plan_sha256"],
                   "result_sha256": sha(raw), "metrics": convergence._raw_metrics(result),
                   "edges_m": result["grid"]["z_edges_m"],
                   "initial_O3_m3": result["initial_concentrations_m3"]["O3"],
                   "final_O3_m3": result["concentrations_m3"]["O3"],
                   "history": result["history"]}
        write_new(directory/"summaries"/f"{name}.json", compact)
        return {"task": name, "elapsed_seconds": receipt["elapsed_seconds"],
                "compressed_bytes": len(packed), "metrics": compact["metrics"]}
    except Exception as exc:
        write_new(directory/"failures"/f"{name}-{time.time_ns()}.json", {
            "task": name, "type": type(exc).__name__, "error": str(exc),
            "elapsed_seconds": time.monotonic()-start})
        raise


def load(directory, name):
    directory = Path(directory)
    plan = read_plan(directory)
    receipt = json.loads((directory/"receipts"/f"{name}.json").read_bytes())
    require(receipt["task"] == name and receipt["plan_sha256"] == plan["plan_sha256"], "Receipt plan mismatch")
    require(receipt["parameters"] == plan["tasks"][name], "Parameters mismatch")
    parts = []
    for part in receipt["parts"]:
        path = (directory/part["path"]).resolve()
        require(path.is_relative_to(directory.resolve()), "External evidence path")
        raw = path.read_bytes()
        require(len(raw) == part["bytes"] and sha(raw) == part["sha256"], "Result part mismatch")
        parts.append(raw)
    packed = b"".join(parts)
    require(len(packed) == receipt["compressed_bytes"] and sha(packed) == receipt["compressed_sha256"], "Compressed result mismatch")
    raw = gzip.decompress(packed)
    require(sha(raw) == receipt["result_sha256"], "Result bytes mismatch")
    result = json.loads(raw)
    require(result["parameters"] == plan["tasks"][name] and result["source_binding"] == plan["physical_sources"], "Physical identity mismatch")
    require(result["execution_backend"]["source_sha256"] == plan["sources_sha256"][Path(__file__).relative_to(ROOT).as_posix()], "Backend identity mismatch")
    require(result["diagnostics"]["source_unchanged_during_run"] and receipt["source_unchanged_during_run"], "Sources changed during run")
    expected_edges, expected_waves = AlignedExperiment.from_dict(receipt["parameters"]).grids()
    require(result["grid"]["z_edges_m"] == expected_edges.tolist() and
            result["grid"]["wavelengths_nm"] == expected_waves.tolist(), "Grid mismatch")
    return result


def decimal_column(edges, densities):
    require(len(edges) == len(densities)+1, "Profile shape differs")
    with localcontext() as context:
        context.prec = 80
        return sum((Decimal.from_float(float(n))*(Decimal.from_float(float(b))-Decimal.from_float(float(a)))
                    for a, b, n in zip(edges, edges[1:], densities)), Decimal(0))


def analyze(directory):
    directory = Path(directory)
    plan = read_plan(directory)
    metrics, inputs, decimal_columns = {}, {}, {}
    for name in plan["tasks"]:
        result = load(directory, name)
        metrics[name] = convergence._raw_metrics(result)
        edges = result["grid"]["z_edges_m"]
        exact = decimal_column(edges, result["concentrations_m3"]["O3"])
        require(abs(float(exact)-metrics[name]["O3_column_m2"]) <= 4*math.ulp(float(exact)), "Decimal column audit disagrees")
        decimal_columns[name] = str(exact)
        inputs[name] = sha((directory/"receipts"/f"{name}.json").read_bytes())
    height = {metric: convergence.analyze_sequence(LEVELS, [metrics[f"r{r}_height"][metric] for r in LEVELS])
              for metric in convergence.METRIC_UNITS}
    control_results = {}
    coarse, fine = LEVELS[-2:]
    with localcontext() as context:
        context.prec = 80
        nominal = Decimal(decimal_columns[f"r{coarse}_height"])-Decimal(decimal_columns[f"r{fine}_height"])
        for kind in ("time-control", "ode-control"):
            controlled = Decimal(decimal_columns[f"r{coarse}_{kind}"])-Decimal(decimal_columns[f"r{fine}_{kind}"])
            relative = float(abs(controlled-nominal)/abs(nominal)) if nominal else None
            control_results[kind] = {"nominal_spatial_difference_m2": str(nominal),
                "controlled_spatial_difference_m2": str(controlled), "relative_change": relative,
                "limit": plan["control_contamination_limit_fraction"],
                "passed": relative is not None and relative <= plan["control_contamination_limit_fraction"],
                "rigorous_error_bound": False}
    report = {"schema": SCHEMA, "status": "completed", "plan_sha256": plan["plan_sha256"],
        "receipt_file_sha256": inputs, "completed_runs": len(inputs), "metrics": metrics,
        "independent_decimal_columns_m2": decimal_columns, "height_analysis": height,
        "sensitivity_controls": control_results,
        "ozone_conditional_height_gate_passed": height["O3_column_m2"]["conditional_convergence_gate_passed"],
        "ozone_height_and_controls_passed": height["O3_column_m2"]["conditional_convergence_gate_passed"] and all(r["passed"] for r in control_results.values()),
        "historical_negative_result_preserved": True,
        "full_multidimensional_convergence_established": False, "observational_validation": False,
        "rigorous_error_bound": False,
        "scope": plan["scope"], "interpretation": plan["interpretation"]}
    report["report_sha256"] = canonical(report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["prepare", "run", "analyze", "verify"])
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--tasks", nargs="*")
    args = parser.parse_args(argv)
    if args.command == "prepare":
        plan = prepare(args.directory)
        output = {"plan_sha256": plan["plan_sha256"], "cell_counts": plan["cell_counts"]}
    elif args.command == "run":
        plan = read_plan(args.directory)
        names = args.tasks or list(plan["tasks"])
        with ProcessPoolExecutor(max_workers=args.jobs) as pool:
            for future in as_completed([pool.submit(execute, args.directory, name) for name in names]):
                print(json.dumps(future.result()), flush=True)
        output = {"completed": names}
    else:
        report = analyze(args.directory)
        if args.command == "analyze":
            write_new(args.directory/"report.json", report)
        else:
            require(json.loads((args.directory/"report.json").read_bytes()) == report, "Stored analysis differs")
        output = {key: report[key] for key in ("status", "completed_runs", "report_sha256", "ozone_conditional_height_gate_passed", "ozone_height_and_controls_passed")}
    print(json.dumps(output, indent=2), flush=True)


if __name__ == "__main__":
    main()
