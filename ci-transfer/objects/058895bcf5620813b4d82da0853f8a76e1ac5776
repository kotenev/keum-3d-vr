"""Execute the predeclared SURFRAD snapshot without modifying its plan or inputs.

Run from the repository root with --expected-binding SHA256. Results go into a
fresh directory under build/. The caller should preserve stdout/stderr as well.
This file is outside the numerical source binding and does not change it.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from labs.concave.advanced.artifacts import validate_experiment
from labs.concave.advanced.coupled import run_experiment, source_binding
from labs.concave.advanced.settings import json_ready
from research_tools.atmosphere_surfrad import compare_par, parse_surfrad, validate_plan


def write_new(path, value):
    with path.open("x", encoding="utf-8") as handle:
        json.dump(json_ready(value), handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-binding", required=True)
    parser.add_argument("--output", type=Path, default=ROOT/"build/atmosphere-surfrad-recalculation-v2-2026-12-08/calculation")
    args = parser.parse_args(argv)
    out = args.output.resolve()
    if not out.is_relative_to(ROOT/"build"):
        raise ValueError("calculation output must be under build/")
    out.mkdir(parents=True, exist_ok=False)
    bundle = Path(__file__).resolve().parent
    raw = (bundle.parent/"noaa-surfrad/bon20173.dat").read_bytes()
    plan_bytes = (bundle/"plan.json").read_bytes()
    plan = json.loads(plan_bytes)
    parameters_bytes = (bundle/"parameters.json").read_bytes()
    parameters = json.loads(parameters_bytes)
    recalculation_bytes = (bundle/"recalculation-plan.json").read_bytes()
    recalculation = json.loads(recalculation_bytes)
    from research_tools.atmosphere_surfrad import canonical_sha256
    if recalculation["recalculation_plan_sha256"] != canonical_sha256({
        k: v for k, v in recalculation.items() if k != "recalculation_plan_sha256"
    }):
        raise ValueError("recalculation plan hash mismatch")
    if args.expected_binding != recalculation["expected_source_binding"]["sha256"]:
        raise ValueError("requested binding differs from the pre-execution recalculation plan")
    if hashlib.sha256(plan_bytes).hexdigest() != recalculation["new_par_plan_file_sha256"]:
        raise ValueError("PAR plan changed after recalculation registration")
    if hashlib.sha256(parameters_bytes).hexdigest() != recalculation["parameters_file_sha256"]:
        raise ValueError("parameters changed after recalculation registration")
    if parameters_bytes != (bundle.parent/"parameters.json").read_bytes():
        raise ValueError("recalculation parameters are not byte-identical to the first run")
    daily = parse_surfrad(raw, source_uri=plan["source"]["uri"],
                          expected_sha256=plan["source"]["sha256"])
    validate_plan(plan, daily)
    if parameters != plan["model_parameters"]:
        raise ValueError("parameters differ from the preregistered snapshot plan")
    started = time.monotonic()
    execution = {"schema": "keum.surfrad-snapshot-execution.v1",
                 "started_at_utc": datetime.now(timezone.utc).isoformat(),
                 "expected_source_binding_sha256": args.expected_binding,
                 "plan_sha256": plan["plan_sha256"],
                 "plan_file_sha256": hashlib.sha256(plan_bytes).hexdigest(),
                 "parameters_file_sha256": hashlib.sha256(parameters_bytes).hexdigest(),
                 "recalculation_plan_sha256": recalculation["recalculation_plan_sha256"],
                 "recalculation_plan_file_sha256": hashlib.sha256(recalculation_bytes).hexdigest(),
                 "execution_script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                 "status": "running"}
    write_new(out/"execution-start.json", execution)
    try:
        before = source_binding()
        if before["sha256"] != args.expected_binding or before != recalculation["expected_source_binding"]:
            raise RuntimeError("source binding differs from the declared frozen implementation")
        execution["source_binding_before"] = before
        def progress(item):
            print(json.dumps({"progress": json_ready(item)}, ensure_ascii=False), flush=True)
        result = json_ready(run_experiment(parameters, progress=progress))
        write_new(out/"snapshot.json", result)
        after = source_binding()
        execution["source_binding_after"] = after
        if before != after or result["source_binding"] != before:
            raise RuntimeError("source binding changed during calculation")
        validate_experiment(result, expected_binding=before, expected_parameters=parameters)
        comparison = compare_par(daily, result, plan)
        write_new(out/"comparison.json", comparison)
        execution["status"] = "completed"
        execution["source_unchanged_during_run"] = result["diagnostics"]["source_unchanged_during_run"]
        execution["snapshot_file_sha256"] = hashlib.sha256((out/"snapshot.json").read_bytes()).hexdigest()
        execution["comparison_file_sha256"] = hashlib.sha256((out/"comparison.json").read_bytes()).hexdigest()
        execution["observational_validation"] = comparison["observational_validation"]
        print(json.dumps(comparison["comparison"], ensure_ascii=False), flush=True)
    except Exception as exc:
        execution["status"] = "failed"
        execution["error"] = {"type": type(exc).__name__, "message": str(exc)}
        raise
    finally:
        execution["wall_seconds"] = time.monotonic()-started
        execution["finished_at_utc"] = datetime.now(timezone.utc).isoformat()
        write_new(out/"execution.json", execution)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
