"""Run an explicit, source-bound resolution study for a chosen experiment.

A plan fixes all physical parameters, numerical variants and comparison tolerances
before execution. Each variant is a fresh coupled calculation. This measures
sensitivity along individual resolution axes; it does not establish an error
bound, asymptotic convergence, or agreement with atmospheric observations.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
import math
import multiprocessing
import os
from pathlib import Path
import re
import tempfile
import time

from .coupled import ROOT, run_experiment, source_binding
from .settings import Experiment, SCHEMA, json_ready
from .validate_coupled import metrics

PLAN_SCHEMA = "keum.atmosphere-study-plan.v1"
REPORT_SCHEMA = "keum.atmosphere-study.v1"
CHECKPOINT_SCHEMA = "keum.atmosphere-study-checkpoint.v1"
COMPARISON_RULE = "abs(refined-baseline) <= absolute + relative*max(abs(refined),abs(baseline))"
METRICS = ("surface_direct_W_m2", "surface_diffuse_W_m2", "O3_column_m2",
           "O1D_column_m2", "red_6300_R")
AXES = {
    "time": {"coupling_step_s"},
    "spectrum": {"uv_step_nm", "visible_step_nm"},
    "angle": {"n_streams"},
    "height": {"vertical_refinement"},
}


def canonical_sha256(value):
    payload = json.dumps(json_ready(value), sort_keys=True, separators=(",", ":"),
                         ensure_ascii=True, allow_nan=False).encode()
    return hashlib.sha256(payload).hexdigest()


def _parse(payload):
    def reject_constant(value):
        raise ValueError("Nonfinite JSON constant: " + value)
    return json.loads(payload, parse_constant=reject_constant)


def _read(path):
    return _parse(Path(path).read_bytes())


def _write_new(path, value):
    """Publish a complete file atomically, without overwriting existing evidence."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(json_ready(value), ensure_ascii=False, indent=2,
                          allow_nan=False) + "\n").encode()
    fd, temporary = tempfile.mkstemp(prefix=".study-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _nonnegative(value, description):
    _require(not isinstance(value, bool) and isinstance(value, (int, float))
             and math.isfinite(value) and value >= 0, description)


def _input(value, case=None):
    from .artifacts import validate_experiment
    _require(isinstance(value, dict), "Study input must be a JSON object")
    original = value
    kind = "parameters"
    if value.get("schema") == "keum.atmosphere-gallery.v2":
        _require(isinstance(case, str) and case in value.get("results", {}),
                 "A gallery input requires an existing --case")
        value = value["results"][case]
        kind = "gallery_experiment"
    elif case is not None:
        _require(value.get("parameters", value).get("case", "clear") == case,
                 "Requested case differs from the input experiment")
    if value.get("schema") == SCHEMA:
        validate_experiment(value, expected_case=case)
        parameters = Experiment.from_dict(value["parameters"]).to_dict()
        if kind == "parameters":
            kind = "completed_experiment"
        binding = value["source_binding"]
    else:
        _require(kind == "parameters", "Gallery member must be a completed experiment")
        parameters, binding = Experiment.from_dict(value).to_dict(), None
    return parameters, {"kind": kind, "input_content_sha256": canonical_sha256(original),
                        "input_source_binding": binding}


def _validate_variants(parameters, variants):
    _require(isinstance(variants, dict) and 2 <= len(variants) <= 17,
             "Study requires baseline and 1–16 explicit refinements")
    _require(variants.get("baseline") == {}, "Baseline must retain every input parameter")
    seen = {canonical_sha256(parameters)}
    axis_by_variant = {"baseline": "baseline"}
    for name, changes in variants.items():
        _require(isinstance(name, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,47}", name),
                 "Variant names must be safe lowercase identifiers")
        _require(name not in {"plan", "report"}, "Variant name is reserved for study evidence")
        _require(isinstance(changes, dict), "Variant changes must be an object")
        if name == "baseline":
            continue
        keys = set(changes)
        axes = [axis for axis, allowed in AXES.items() if keys and keys <= allowed]
        _require(len(axes) == 1, "A variant may refine one numerical axis only")
        candidate = Experiment.from_dict({**parameters, **changes}).to_dict()
        axis = axes[0]
        if axis in {"time", "spectrum"}:
            _require(all(candidate[key] <= parameters[key] for key in keys)
                     and any(candidate[key] < parameters[key] for key in keys),
                     "A refinement must decrease numerical step size")
        else:
            _require(all(candidate[key] > parameters[key] for key in keys),
                     "A refinement must increase angular or vertical resolution")
        if axis == "time":
            _require(_time_grid(parameters) != _time_grid(candidate),
                     "The temporal refinement does not change the actual integration grid")
        fingerprint = canonical_sha256(candidate)
        _require(fingerprint not in seen, "Duplicate numerical variant")
        seen.add(fingerprint)
        axis_by_variant[name] = axis
    return axis_by_variant


def _time_grid(parameters):
    phases = []
    for duration in (parameters["preillumination_s"], parameters["duration_s"]):
        elapsed, times = 0.0, []
        while elapsed < duration - 1e-12:
            elapsed += min(parameters["coupling_step_s"], duration - elapsed)
            times.append(elapsed)
        phases.append(tuple(times))
    return tuple(phases)


def make_plan(value, *, case=None, variants=None, relative_tolerance=0.05,
              absolute_tolerances=None):
    parameters, origin = _input(value, case)
    automatic = variants is None
    if variants is None:
        variants = {
            "baseline": {},
            "time_step_half": {"coupling_step_s": parameters["coupling_step_s"] / 2},
            "spectral_step_half": {"uv_step_nm": parameters["uv_step_nm"] / 2,
                                   "visible_step_nm": parameters["visible_step_nm"] / 2},
            "angular_double": {"n_streams": parameters["n_streams"] * 2},
            "vertical_double": {"vertical_refinement": parameters["vertical_refinement"] * 2},
        }
    _nonnegative(relative_tolerance, "Relative tolerance must be finite and nonnegative")
    absolute_tolerances = {} if absolute_tolerances is None else absolute_tolerances
    _require(isinstance(absolute_tolerances, dict) and set(absolute_tolerances) <= set(METRICS),
             "Unknown absolute-tolerance metric")
    thresholds = {}
    for metric in METRICS:
        absolute = absolute_tolerances.get(metric, 0.0)
        _nonnegative(absolute, "Absolute tolerances must be finite and nonnegative")
        thresholds[metric] = {"relative": relative_tolerance, "absolute": absolute}
    try:
        axes = _validate_variants(parameters, variants)
    except ValueError as exc:
        if automatic:
            raise ValueError("Default refinements are not valid for this experiment; provide an explicit --variants plan: " + str(exc)) from exc
        raise
    plan = {
        "schema": PLAN_SCHEMA, "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_binding": source_binding(), "origin": origin,
        "parameters": parameters, "variants": variants, "axes": axes,
        "metrics": list(METRICS), "thresholds": thresholds,
        "comparison_rule": COMPARISON_RULE,
        "purpose": "Case-specific one-axis sensitivity; thresholds describe this study, not observational accuracy",
        "observational_validation": False, "asymptotic_convergence_established": False,
    }
    plan["plan_sha256"] = canonical_sha256(plan)
    return plan


def validate_plan(plan, *, expected_binding=None):
    _require(isinstance(plan, dict) and plan.get("schema") == PLAN_SCHEMA, "Unknown study plan schema")
    digest = plan.get("plan_sha256")
    _require(digest == canonical_sha256({k: v for k, v in plan.items() if k != "plan_sha256"}),
             "Study plan bytes differ from its announced content hash")
    binding = plan.get("source_binding")
    _require(isinstance(binding, dict) and isinstance(binding.get("files_sha256"), dict)
             and bool(binding["files_sha256"])
             and binding.get("sha256") == canonical_sha256(binding["files_sha256"]),
             "Invalid plan source binding")
    if expected_binding is not None:
        _require(binding == expected_binding, "Sources differ from the frozen study plan")
    parameters = Experiment.from_dict(plan.get("parameters")).to_dict()
    _require(parameters == plan["parameters"], "Plan must contain all normalized experiment parameters")
    _require(plan.get("axes") == _validate_variants(parameters, plan.get("variants")),
             "Variant axes differ from their declared parameter changes")
    _require(plan.get("metrics") == list(METRICS) and set(plan.get("thresholds", {})) == set(METRICS),
             "Plan must declare every study metric and tolerance")
    _require(plan.get("comparison_rule") == COMPARISON_RULE, "Unsupported comparison rule")
    origin = plan.get("origin")
    _require(isinstance(origin, dict) and origin.get("kind") in
             {"parameters", "completed_experiment", "gallery_experiment"}
             and isinstance(origin.get("input_content_sha256"), str)
             and re.fullmatch(r"[0-9a-f]{64}", origin["input_content_sha256"]),
             "Study input provenance is incomplete")
    for threshold in plan["thresholds"].values():
        _require(isinstance(threshold, dict) and set(threshold) == {"relative", "absolute"},
                 "Unknown tolerance fields")
        for value in threshold.values():
            _nonnegative(value, "Nonfinite or negative tolerance")
    _require(plan.get("observational_validation") is False
             and plan.get("asymptotic_convergence_established") is False,
             "A sensitivity plan cannot certify observational or asymptotic validity")
    return plan


def compare_metrics(reference, candidate, thresholds):
    result = {}
    for metric in METRICS:
        before, after = reference[metric], candidate[metric]
        _require(all(not isinstance(x, bool) and isinstance(x, (int, float)) and math.isfinite(x)
                     for x in (before, after)), "Study metrics must be finite numbers")
        difference = after - before
        scale = max(abs(before), abs(after))
        bound = thresholds[metric]["absolute"] + thresholds[metric]["relative"] * scale
        result[metric] = {"baseline": before, "refined": after, "difference": difference,
                          "relative_change": difference / scale if scale else 0.0,
                          "allowed_absolute_difference": bound,
                          "within_declared_tolerance": abs(difference) <= bound}
    return result


def _execute_variant(parameters):
    began = time.monotonic()
    result = run_experiment(parameters)
    return result, time.monotonic() - began


def _checkpoint(plan, name, result, elapsed):
    from .artifacts import validate_experiment
    parameters = Experiment.from_dict({**plan["parameters"], **plan["variants"][name]}).to_dict()
    validate_experiment(result, expected_binding=plan["source_binding"],
                        expected_case=parameters["case"], expected_parameters=parameters)
    _require(result["diagnostics"].get("source_unchanged_during_run") is True,
             "Source files changed during a study variant")
    return {"schema": CHECKPOINT_SCHEMA, "variant": name, "axis": plan["axes"][name],
            "plan_sha256": plan["plan_sha256"], "source_binding": plan["source_binding"],
            "parameters": parameters, "result_sha256": canonical_sha256(result),
            "wall_seconds": elapsed, "metrics": metrics(result), "result": result}


def _load_checkpoint(path, plan, name):
    value = _read(path)
    _require(value.get("schema") == CHECKPOINT_SCHEMA and value.get("variant") == name
             and value.get("plan_sha256") == plan["plan_sha256"], "Checkpoint belongs to another study")
    rebuilt = _checkpoint(plan, name, value["result"], value["wall_seconds"])
    _nonnegative(value["wall_seconds"], "Checkpoint timing must be finite and nonnegative")
    _require(value == rebuilt, "Checkpoint result, parameters, metrics or binding were altered")
    return value


def _failure_history(output, plan):
    records = {}
    for path in sorted(output.glob("attempt-*-failures.json")):
        _require(re.fullmatch(r"attempt-[0-9]{3}-failures\.json", path.name),
                 "Invalid failure-history filename")
        value = _read(path)
        _require(value.get("schema") == "keum.atmosphere-study-failures.v1"
                 and value.get("plan_sha256") == plan["plan_sha256"]
                 and isinstance(value.get("failures"), dict) and bool(value["failures"]),
                 "Failure history belongs to another study or is malformed")
        records[path.name] = canonical_sha256(value)
    return records


def run_study(plan, output, *, workers=1, resume=False, progress=None):
    validate_plan(plan, expected_binding=source_binding())
    _require(type(workers) is int and 1 <= workers <= 8, "Use between one and eight workers")
    output = Path(output).resolve()
    protected = ("labs", "demos", "data", "mkdocs", "concept_engine", "knowledge_service",
                 "validation", "evidence_tools", "ci_support", ".github", "research_tools")
    _require(not any(output.is_relative_to(ROOT / name) for name in protected),
             "Write study results outside source and historical-evidence directories")
    if output.exists():
        _require(resume and output.is_dir(), "Existing output requires --resume")
        _require(_read(output / "plan.json") == plan, "Cannot resume with a different study plan")
    else:
        output.mkdir(parents=True)
        _write_new(output / "plan.json", plan)
    names = list(plan["variants"])
    allowed_files = {"plan.json", "report.json", *(name + ".json" for name in names)}
    _require(all((path.name in allowed_files or re.fullmatch(r"attempt-[0-9]{3}-failures\.json", path.name))
                 and path.is_file() for path in output.iterdir()),
             "Unexpected files in the study directory")
    failure_history = _failure_history(output, plan)
    runs = {}
    pending = []
    for name in names:
        path = output / (name + ".json")
        if path.exists():
            runs[name] = _load_checkpoint(path, plan, name)
            if progress:
                progress({"variant": name, "status": "verified_checkpoint"})
        else:
            pending.append(name)
    if (output / "report.json").exists():
        _require(not pending, "A final report cannot accompany incomplete checkpoints")
        existing = _read(output / "report.json")
        _require(existing == _report(plan, runs, failure_history), "Saved report differs from verified checkpoints")
        _require(source_binding() == plan["source_binding"], "Sources changed during completed-study verification")
        return existing

    def save(name, value, elapsed):
        _require(source_binding() == plan["source_binding"], "Sources changed during the study")
        checkpoint = _checkpoint(plan, name, value, elapsed)
        _write_new(output / (name + ".json"), checkpoint)
        runs[name] = checkpoint

    failures = {}
    serial_error = None

    def failed(name, exc, phase):
        failure = {"type": type(exc).__name__, "message": str(exc), "phase": phase}
        failures[name] = failure
        if progress:
            try:
                progress({"variant": name, "status": "failed", "error": dict(failure)})
            except Exception as notification_error:
                # Reporting a failure must not discard its cause or prevent
                # already submitted results from reaching their checkpoints.
                failure["notification_error"] = {
                    "type": type(notification_error).__name__, "message": str(notification_error)}

    if workers == 1:
        for name in pending:
            phase = "progress"
            try:
                if progress:
                    progress({"variant": name, "status": "running"})
                phase = "execution"
                value, elapsed = _execute_variant({**plan["parameters"], **plan["variants"][name]})
                phase = "checkpoint"
                save(name, value, elapsed)
                phase = "progress"
                if progress:
                    progress({"variant": name, "status": "completed", "metrics": runs[name]["metrics"]})
            except Exception as exc:
                failed(name, exc, phase)
                serial_error = exc
                break  # Preserve serial fail-fast behavior and the original exception type.
    elif pending:
        with ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn")) as pool:
            futures = {}
            for name in pending:
                phase = "progress"
                try:
                    if progress:
                        progress({"variant": name, "status": "submitted"})
                    phase = "submission"
                    future = pool.submit(_execute_variant, {**plan["parameters"], **plan["variants"][name]})
                    futures[future] = name
                except Exception as exc:
                    failed(name, exc, phase)
                    break  # Drain previously submitted work before persisting this attempt.
            for future in as_completed(futures):
                name = futures[future]
                phase = "execution"
                try:
                    value, elapsed = future.result()
                    phase = "checkpoint"
                    save(name, value, elapsed)
                    phase = "progress"
                    if progress:
                        progress({"variant": name, "status": "completed", "metrics": runs[name]["metrics"]})
                except Exception as exc:
                    failed(name, exc, phase)
    if failures:
        attempt = max((int(name.split("-")[1]) for name in failure_history), default=0) + 1
        _require(attempt <= 999, "Use a new study directory after 999 failed attempts")
        _write_new(output / f"attempt-{attempt:03d}-failures.json", {
            "schema": "keum.atmosphere-study-failures.v1", "plan_sha256": plan["plan_sha256"],
            "observed_at_utc": datetime.now(timezone.utc).isoformat(), "failures": failures,
            "retained_successful_variants": sorted(runs), "source_binding_after": source_binding()})
        if serial_error is not None:
            raise serial_error
        raise RuntimeError("Study variants failed; successful checkpoints and diagnostics were preserved: " + ", ".join(sorted(failures)))
    _require(source_binding() == plan["source_binding"], "Sources changed before study completion")
    report = _report(plan, runs, failure_history)
    _write_new(output / "report.json", report)
    return report


def _report(plan, runs, failure_history):
    reference = runs["baseline"]["metrics"]
    summaries = {}
    for name in plan["variants"]:
        run = runs[name]
        comparison = compare_metrics(reference, run["metrics"], plan["thresholds"])
        summaries[name] = {key: run[key] for key in ("axis", "parameters", "result_sha256", "wall_seconds", "metrics")}
        summaries[name]["comparison"] = comparison
        summaries[name]["within_declared_tolerances"] = all(
            item["within_declared_tolerance"] for item in comparison.values())
    passed = all(row["within_declared_tolerances"] for row in summaries.values())
    return {"schema": REPORT_SCHEMA, "status": "completed", "plan_sha256": plan["plan_sha256"],
            "source_binding": plan["source_binding"], "source_unchanged_during_study": True,
            "parameters": plan["parameters"], "origin": plan["origin"], "thresholds": plan["thresholds"],
            "runs": summaries, "sensitivity_gate_passed": passed,
            "execution_failure_history_sha256": failure_history,
            "sensitivity_status": "within_declared_tolerances" if passed else "declared_tolerances_exceeded",
            "observational_validation": False, "asymptotic_convergence_established": False,
            "scope": "Only the recorded experiment and one-axis refinements; full results retained in checkpoints",
            "limitations": ["One refinement per axis does not establish convergence order or an error bound.",
                            "Independent refinements do not bound simultaneous discretization error.",
                            "Prescribed atmospheric fields, mechanism omissions and statistical errors remain separate."]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    create = actions.add_parser("plan", help="Freeze parameters, variants and tolerances before calculating")
    create.add_argument("--input", type=Path, required=True)
    create.add_argument("--case")
    create.add_argument("--variants", type=Path)
    create.add_argument("--absolute-tolerances", type=Path)
    create.add_argument("--relative-tolerance", type=float, default=0.05)
    create.add_argument("--output", type=Path, required=True)
    run = actions.add_parser("run", help="Calculate or exactly resume a frozen plan")
    run.add_argument("--plan", type=Path, required=True)
    run.add_argument("--output", type=Path, required=True)
    run.add_argument("--workers", type=int, default=1)
    run.add_argument("--resume", action="store_true")
    run.add_argument("--strict", action="store_true", help="Exit nonzero when declared sensitivity tolerances are exceeded")
    args = parser.parse_args(argv)
    if args.action == "plan":
        input_bytes = args.input.read_bytes()
        plan = make_plan(_parse(input_bytes), case=args.case,
                         variants=_read(args.variants) if args.variants else None,
                         absolute_tolerances=_read(args.absolute_tolerances) if args.absolute_tolerances else None,
                         relative_tolerance=args.relative_tolerance)
        plan["origin"]["input_file_name"] = args.input.name
        plan["origin"]["input_file_sha256"] = hashlib.sha256(input_bytes).hexdigest()
        plan["plan_sha256"] = canonical_sha256({k: v for k, v in plan.items() if k != "plan_sha256"})
        validate_plan(plan, expected_binding=source_binding())
        _write_new(args.output, plan)
        print(json.dumps({"plan": str(args.output), "plan_sha256": plan["plan_sha256"]}))
        return 0
    report = run_study(_read(args.plan), args.output, workers=args.workers, resume=args.resume,
                       progress=lambda item: print(json.dumps(item), flush=True))
    print(json.dumps({key: report[key] for key in ("status", "sensitivity_status", "plan_sha256")}, indent=2))
    return int(args.strict and not report["sensitivity_gate_passed"])


if __name__ == "__main__":
    raise SystemExit(main())
