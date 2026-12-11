"""Describe conditional vertical-grid convergence from completed study evidence.

No atmospheric solver is run. Richardson/GCI estimates assume a leading error
f(h) = f(0) + C*h**p; they are neither rigorous bounds nor physical validation.
Reference: NASA Glenn NPARC, "Examining Spatial (Grid) Convergence":
https://www.grc.nasa.gov/www/wind/valid/tutorial/spatconv.html

For unequal ratios we eliminate f(0) and C to solve the difference-ratio
equation explicitly. The 25% agreement rule for consecutive observed orders is
our declared diagnostic policy, not a threshold prescribed by NASA.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import sys

from labs.concave.advanced import artifacts, settings, study, validate_coupled
from . import atmosphere_observations as observation_io


SCHEMA = "keum.atmosphere-convergence-analysis.v1"
ROOT = Path(__file__).resolve().parents[1]
REFERENCE_URL = "https://www.grc.nasa.gov/www/wind/valid/tutorial/spatconv.html"
METRIC_UNITS = {
    "surface_direct_W_m2": "W m-2", "surface_diffuse_W_m2": "W m-2",
    "O3_column_m2": "m-2", "O1D_column_m2": "m-2", "red_6300_R": "Rayleigh",
}
POLICY = {
    "relative_tolerance": 0.05,
    "order_spread_relative_tolerance": 0.25,
    "order_search_minimum": 0.001,
    "order_search_maximum": 10.0,
    "minimum_refinement_ratio": 1.1,
    "relative_difference_noise_floor": 1e-8,
    "roundoff_ulps": 64,
    "gci_safety_factor": 1.25,
    "minimum_levels_for_conditional_gate": 4,
    "raw_metric_relative_tolerance": 1e-10,
}
ValidationError = observation_io.ValidationError
canonical_sha256 = observation_io.canonical_sha256


def _require(condition, message):
    if not condition:
        raise ValidationError(message)


def _number(value, name):
    _require(not isinstance(value, bool) and isinstance(value, (int, float)),
             name + " must be a finite number")
    try:
        valid = math.isfinite(value)
    except OverflowError:
        valid = False
    _require(valid, name + " must be a finite number")
    return float(value)


def _close(left, right, name):
    left, right = _number(left, name), _number(right, name)
    allowance = (POLICY["raw_metric_relative_tolerance"] * max(abs(left), abs(right))
                 + POLICY["roundoff_ulps"] * max(math.ulp(left), math.ulp(right)))
    _require(abs(left - right) <= allowance,
             name + " disagrees with independently integrated physical fields")


def _log_difference_ratio(order, a, b):
    # a=log(h_coarse/h_middle), b=log(h_middle/h_fine). expm1 avoids
    # cancellation near p=0; logarithms avoid taking a ratio of small numbers.
    return math.log(math.expm1(order * a)) - math.log(-math.expm1(-order * b))


def _order_for_triplet(h, values):
    first, second = values[0] - values[1], values[1] - values[2]
    a, b = math.log(h[0] / h[1]), math.log(h[1] / h[2])
    log_observed_ratio = math.log(abs(first)) - math.log(abs(second))
    # For p>0 the theoretical ratio is strictly increasing, with p->0 limit a/b.
    if log_observed_ratio <= math.log(a / b):
        return None, "no_positive_observed_order"
    low, high = POLICY["order_search_minimum"], POLICY["order_search_maximum"]
    if not (_log_difference_ratio(low, a, b) <= log_observed_ratio
            <= _log_difference_ratio(high, a, b)):
        return None, "no_root_in_declared_order_interval"
    for _ in range(80):
        middle = (low + high) / 2
        if _log_difference_ratio(middle, a, b) < log_observed_ratio:
            low = middle
        else:
            high = middle
    return (low + high) / 2, None


def analyze_sequence(refinements, values):
    """Analyze one nonnegative physical metric; inadequate evidence never passes."""
    _require(isinstance(refinements, (list, tuple)) and isinstance(values, (list, tuple))
             and len(refinements) == len(values) and bool(values),
             "Refinements and values must be nonempty arrays of equal length")
    _require(all(type(r) is int and r > 0 for r in refinements)
             and all(a < b for a, b in zip(refinements, refinements[1:])),
             "Refinements must be strictly increasing positive integers")
    values = [_number(v, "metric value") for v in values]
    h = [1.0 / refinement for refinement in refinements]
    differences = [a - b for a, b in zip(values, values[1:])]
    scale = max(abs(v) for v in values)
    noise = max(POLICY["relative_difference_noise_floor"] * scale,
                POLICY["roundoff_ulps"] * math.ulp(scale))
    result = {
        "refinements": list(refinements), "normalized_spacing": h, "values": values,
        "coarse_minus_fine_differences": differences,
        "difference_noise_floor": noise, "solver_noise_empirically_quantified": False,
        "status": "insufficient_evidence", "reason": None,
        "triplets": [], "order_spread_relative": None,
        "order_consistency_passed": False, "finest_estimate": None,
        "conditional_convergence_gate_passed": False,
        "asymptotic_convergence_established": False,
        "observational_validation": False, "rigorous_error_bound": False,
    }

    def insufficient(reason):
        result["reason"] = reason
        return result

    if len(values) < 3:
        return insufficient("fewer_than_three_levels")
    if any(v < 0 for v in values):
        return insufficient("negative_physical_metric")
    if scale == 0:
        return insufficient("zero_sequence_does_not_identify_order")
    if any(a / b < POLICY["minimum_refinement_ratio"] for a, b in zip(h, h[1:])):
        return insufficient("refinement_ratio_below_declared_minimum")
    if any(abs(difference) <= noise for difference in differences):
        return insufficient("differences_unresolved_above_declared_noise_floor")
    if any(math.copysign(1, difference) != math.copysign(1, differences[0])
           for difference in differences[1:]):
        return insufficient("oscillatory_sequence")
    for index in range(len(values) - 2):
        triplet_h = h[index:index + 3]
        triplet_values = values[index:index + 3]
        order, reason = _order_for_triplet(triplet_h, triplet_values)
        row = {"refinements": list(refinements[index:index + 3]),
               "observed_order": order, "reason": reason, "estimate": None}
        result["triplets"].append(row)
        if reason:
            return insufficient(reason)
        ratio = triplet_h[-2] / triplet_h[-1]
        denominator = math.expm1(order * math.log(ratio))
        correction = (triplet_values[-1] - triplet_values[-2]) / denominator
        extrapolated = triplet_values[-1] + correction
        if extrapolated < 0:
            return insufficient("negative_extrapolated_physical_limit")
        if abs(triplet_values[-1]) <= noise:
            return insufficient("finest_value_too_small_for_relative_gci")
        gci_absolute = POLICY["gci_safety_factor"] * abs(correction)
        gci_relative = gci_absolute / abs(triplet_values[-1])
        row["estimate"] = {
            "extrapolated_zero_spacing_value": extrapolated,
            "signed_correction_to_finest": correction,
            "absolute_discretization_error_estimate": abs(correction),
            "gci_absolute": gci_absolute, "gci_relative": gci_relative,
            "gci_percent": 100 * gci_relative,
            "fine_pair_refinement_ratio": ratio,
            "within_relative_tolerance": gci_relative <= POLICY["relative_tolerance"],
            "interpretation": "Conditional leading-error-term estimate, not a rigorous bound",
        }
    result["finest_estimate"] = result["triplets"][-1]["estimate"]
    orders = [row["observed_order"] for row in result["triplets"]]
    if len(values) < POLICY["minimum_levels_for_conditional_gate"]:
        result["status"] = "conditional_estimate"
        result["reason"] = "fourth_level_required_to_check_order_consistency"
        return result
    result["order_spread_relative"] = (max(orders) - min(orders)) / max(orders)
    result["order_consistency_passed"] = (
        result["order_spread_relative"] <= POLICY["order_spread_relative_tolerance"])
    if not result["order_consistency_passed"]:
        return insufficient("observed_orders_inconsistent")
    result["status"] = "conditional_estimate"
    result["conditional_convergence_gate_passed"] = result["finest_estimate"]["within_relative_tolerance"]
    result["reason"] = ("conditional_order_and_gci_criteria_met"
                        if result["conditional_convergence_gate_passed"] else
                        "conditional_gci_exceeds_relative_tolerance")
    canonical_sha256(result)
    return result


def _physical_vector(value, length, name):
    _require(isinstance(value, list) and len(value) == length, name + " has an invalid shape")
    result = [_number(v, name) for v in value]
    _require(all(v >= 0 for v in result), name + " must be nonnegative")
    return result


def _raw_metrics(result):
    """Integrate stored fields independently of the checkpoint/history summaries."""
    waves, edges = result["grid"]["wavelengths_nm"], result["grid"]["z_edges_m"]
    dz = [right - left for left, right in zip(edges, edges[1:])]
    def spectral_integral(field):
        row = result["radiation"][field][0]
        return math.fsum((b - a) * (left + right) / 2
                         for a, b, left, right in zip(waves, waves[1:], row, row[1:]))
    def column(species):
        return math.fsum(n * thickness for n, thickness in zip(result["concentrations_m3"][species], dz))
    lines = result.get("emission_lines")
    _require(isinstance(lines, list), "Full emission-line fields are required")
    red = [line for line in lines if isinstance(line, dict) and line.get("name") == "A_6300"]
    _require(len(red) == 1, "Exactly one raw A_6300 emission field is required")
    photons = _physical_vector(red[0].get("photons_m3_s"), len(dz), "A_6300 photons_m3_s")
    raw = {
        "surface_direct_W_m2": spectral_integral("direct_down_flux_W_m2_nm"),
        "surface_diffuse_W_m2": spectral_integral("diffuse_down_flux_W_m2_nm"),
        "O3_column_m2": column("O3"), "O1D_column_m2": column("O1D"),
        "red_6300_R": math.fsum(n * thickness for n, thickness in zip(photons, dz)) / 1e10,
    }
    for name, value in raw.items():
        _number(value, "raw metric " + name)
        _close(value, validate_coupled.metrics(result)[name], "history metric " + name)
    return raw


def _coarse_grid(result, refinement):
    edges = result["grid"]["z_edges_m"]
    _require((len(edges) - 1) % refinement == 0,
             "Actual vertical grid does not match the refinement factor")
    coarse = edges[::refinement]
    for cell, (left, right) in enumerate(zip(coarse, coarse[1:])):
        for offset in range(refinement + 1):
            expected = left + (right - left) * offset / refinement
            _require(math.isclose(edges[cell * refinement + offset], expected,
                                  rel_tol=1e-11, abs_tol=1e-9),
                     "Height levels are not uniform subdivisions of the same coarse grid")
    return coarse


def _analysis_sources():
    paths = [Path(__file__), Path(study.__file__), Path(artifacts.__file__),
             Path(settings.__file__), Path(validate_coupled.__file__), Path(observation_io.__file__)]
    files = {path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
             for path in sorted(paths)}
    return {"files_sha256": files, "sha256": canonical_sha256(files)}


def analyze_study(directory):
    """Validate complete v1 checkpoints/report and analyze their height-only subset."""
    directory = Path(directory).resolve()
    _require(directory.is_dir(), "--study must name an existing study directory")
    analysis_sources = _analysis_sources()
    input_hashes = {}
    def read(name):
        path = (directory / name).resolve()
        _require(path.is_relative_to(directory) and path.is_file(), "Missing or external study input: " + name)
        value, byte_sha = observation_io.read_json(path)
        input_hashes[name] = {"sha256": byte_sha, "canonical_sha256": canonical_sha256(value)}
        return value
    plan = read("plan.json")
    study.validate_plan(plan)
    original_report = read("report.json")
    _require(original_report.get("schema") == study.REPORT_SCHEMA
             and original_report.get("status") == "completed",
             "A completed v1 study report is required")
    checkpoints, selected, excluded = {}, [], []
    for name in plan["variants"]:
        checkpoint = read(name + ".json")
        _require(checkpoint.get("schema") == study.CHECKPOINT_SCHEMA, "Unknown checkpoint schema")
        elapsed = _number(checkpoint.get("wall_seconds"), "checkpoint wall_seconds")
        _require(elapsed >= 0, "Checkpoint wall time must be nonnegative")
        rebuilt = study._checkpoint(plan, name, checkpoint.get("result"), elapsed)
        _require(canonical_sha256(rebuilt) == canonical_sha256(checkpoint),
                 "Checkpoint content/hash/metrics differs from its stored physical result: " + name)
        raw = _raw_metrics(checkpoint["result"])
        for metric, value in raw.items():
            _close(value, checkpoint["metrics"][metric], "checkpoint metric " + metric)
        checkpoints[name] = checkpoint
        if plan["axes"][name] in {"baseline", "height"}:
            parameters = checkpoint["parameters"]
            physical = {k: v for k, v in parameters.items() if k != "vertical_refinement"}
            expected = {k: v for k, v in plan["parameters"].items() if k != "vertical_refinement"}
            _require(physical == expected,
                     "Height sequence mixes physical or other numerical conditions: " + name)
            refinement = parameters["vertical_refinement"]
            selected.append({"variant": name, "vertical_refinement": refinement,
                             "normalized_spacing": 1 / refinement, "metrics": raw,
                             "result_sha256": checkpoint["result_sha256"],
                             "coarse_edges_m": _coarse_grid(checkpoint["result"], refinement)})
        else:
            excluded.append({"variant": name, "axis": plan["axes"][name],
                             "reason": "Only independent height refinements enter this analysis"})
    failure_history = {}
    for path in sorted(directory.glob("attempt-*-failures.json")):
        _require(re.fullmatch(r"attempt-[0-9]{3}-failures\.json", path.name),
                 "Invalid failure-history filename")
        value = read(path.name)
        _require(value.get("schema") == "keum.atmosphere-study-failures.v1"
                 and value.get("plan_sha256") == plan["plan_sha256"]
                 and isinstance(value.get("failures"), dict) and bool(value["failures"]),
                 "Invalid study failure history")
        failure_history[path.name] = canonical_sha256(value)
    rebuilt_report = study._report(plan, checkpoints, failure_history)
    _require(canonical_sha256(original_report) == canonical_sha256(rebuilt_report),
             "Original report differs from independently validated checkpoints/failure history")
    selected.sort(key=lambda row: row["vertical_refinement"])
    _require(len({row["vertical_refinement"] for row in selected}) == len(selected),
             "Height sequence contains duplicate refinement levels")
    reference = checkpoints[selected[0]["variant"]]["result"]
    for row in selected[1:]:
        _require(row["coarse_edges_m"] == selected[0]["coarse_edges_m"],
                 "Height levels do not share the same coarse vertical grid")
        result = checkpoints[row["variant"]]["result"]
        _require(result["grid"]["wavelengths_nm"] == reference["grid"]["wavelengths_nm"],
                 "Height sequence mixes spectral grids")
        _require([(h["time_s"], h["solar_elevation_deg"]) for h in result["history"]]
                 == [(h["time_s"], h["solar_elevation_deg"]) for h in reference["history"]],
                 "Height sequence mixes time grids or solar trajectories")
    refinements = [row["vertical_refinement"] for row in selected]
    metric_results = {metric: {"units": METRIC_UNITS[metric], **analyze_sequence(
        refinements, [row["metrics"][metric] for row in selected])} for metric in study.METRICS}
    for name, digests in input_hashes.items():
        _require(hashlib.sha256((directory / name).read_bytes()).hexdigest() == digests["sha256"],
                 "Study inputs changed during analysis")
    _require(analysis_sources == _analysis_sources(), "Analysis sources changed during processing")
    report = {
        "schema": SCHEMA, "status": "completed",
        "study_plan_sha256": plan["plan_sha256"], "experiment_source_binding": plan["source_binding"],
        "analysis_source_binding": analysis_sources,
        "analysis_script_sha256": analysis_sources["files_sha256"][Path(__file__).relative_to(ROOT).as_posix()],
        "inputs": input_hashes, "inputs_manifest_sha256": canonical_sha256(input_hashes),
        "thresholds": dict(POLICY), "thresholds_sha256": canonical_sha256(POLICY),
        "original_sensitivity_gate_passed": original_report["sensitivity_gate_passed"],
        "original_sensitivity_thresholds": original_report["thresholds"],
        "selected_levels": selected, "excluded_variants": excluded,
        "metric_results": metric_results,
        "conditional_convergence_gate_passed": all(
            row["conditional_convergence_gate_passed"] for row in metric_results.values()),
        "observational_validation": False, "asymptotic_convergence_established": False,
        "rigorous_error_bound": False, "solver_executed": False,
        "method": {
            "reference": REFERENCE_URL, "reference_accessed_utc_date": "2026-12-08",
            "spacing": "h = 1 / vertical_refinement; verified uniform subdivisions of a common coarse grid",
            "assumption": "f(h) = f(0) + C*h**p plus unquantified higher-order and other errors",
            "observed_order_equation": "(f1-f2)/(f2-f3) = (h1**p-h2**p)/(h2**p-h3**p), h1>h2>h3",
            "richardson_correction": "(f_fine-f_middle) / ((h_middle/h_fine)**p - 1)",
            "relative_gci": "1.25 * abs(correction) / abs(f_fine)",
            "four_level_rule": "max(p)-min(p) <= 0.25*max(p); declared project diagnostic, not a NASA acceptance standard",
            "three_level_rule": "Estimate only; the same three points cannot independently confirm their fitted order",
        },
        "limitations": [
            "These conditional vertical-discretization estimates are not rigorous error bounds or atmospheric validation.",
            "A consistent observed order across four levels is evidence under a leading-term model, not proof of asymptotic convergence.",
            "The declared difference floor screens unresolved changes; actual chemistry, iterative and sampling noise is not empirically bounded.",
            "Time, wavelength and angular errors, prescribed profiles and missing physical processes remain separate.",
            "Internal hashes and raw-field consistency do not externally authenticate computation or observation provenance.",
            "Original study reports, thresholds, checkpoints and failed attempts are read without rewriting them.",
        ],
    }
    report["report_sha256"] = canonical_sha256(report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    analyze = actions.add_parser("analyze", help="Inspect completed height-study checkpoints without rerunning physics")
    analyze.add_argument("--study", type=Path, required=True)
    analyze.add_argument("--output", type=Path, required=True)
    analyze.add_argument("--strict", action="store_true", help="Exit 1 unless every conditional order/GCI gate passes")
    args = parser.parse_args(argv)
    try:
        destination = args.output.resolve()
        _require(not destination.is_relative_to(args.study.resolve()),
                 "Output must be outside the input study; historical evidence is read-only")
        for name in ("labs", "demos", "data", "mkdocs", "research_tools", "ci_support", ".github"):
            _require(not destination.is_relative_to(ROOT / name), "Output must not replace source or historical evidence")
        report = analyze_study(args.study)
        study._write_new(destination, report)
        print(json.dumps({"output": str(destination), "report_sha256": report["report_sha256"],
                          "conditional_convergence_gate_passed": report["conditional_convergence_gate_passed"]}))
        return int(args.strict and not report["conditional_convergence_gate_passed"])
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        print("Convergence analysis rejected: " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
