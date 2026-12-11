"""Portable read-only audit of the frozen carbon chamber evidence.

No solver is called and no archive is rewritten. Byte, inventory, source, plan,
mechanism, copied-field and semantic-flag checks remain exact. Only reductions
and quantities derived from them use explicit binary64 roundoff enclosures.

For a dot product of n terms, at most 2*n rounded products/additions are allowed.
With u=2**-53, gamma(k)=k*u/(1-k*u), the absolute allowance is gamma(2*n) times
the sum of product magnitudes, plus propagated input allowances and a gradual-
underflow term. This covers sequential or reordered standard BLAS reductions,
including FMA, without choosing a CPU kernel. Fraction arithmetic evaluates the
nominal quantities and the bounds exactly. Subtraction/division propagate whole
intervals; cancellation therefore cannot be hidden by a relative-only isclose.
Acceptance thresholds are the original CRITERIA. An enclosure touching a
threshold is rejected as ambiguous; the physical thresholds are never widened.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from fractions import Fraction
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import sys

from . import atmosphere_carbon_chamber as archived
from .independent_time_height_audit import safe_path, strict_json

SCHEMA = "keum.independent-carbon-chamber-audit.v1"
UNIT_ROUNDOFF = Fraction(1, 2**53)
HALF_SUBNORMAL = Fraction(1, 2**1075)
MAX_FINITE = Fraction(sys.float_info.max)
TRACKED = ("O3", "HCHO", "CO", "CH4", "CH3OH", "CH3OOH")
NEGATIVE_FLAGS = ("full_atmosphere_photochemistry_complete", "convergence_established",
                  "observational_validation")
KNOWN_EXACT_FAILURES = {
    "Stored element drift differs from the fields",
    "Chamber report differs from archived fields",
}


class AuditError(ValueError):
    """The archive is inconsistent, outside a bound, or numerically ambiguous."""


def require(condition, message):
    if not condition:
        raise AuditError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encoded(value):
    return (json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def exact(value):
    if isinstance(value, Fraction):
        return value
    require(type(value) in (int, float) and math.isfinite(value), "Nonfinite/non-numeric value")
    return Fraction(value)


def round64(value):
    value = exact(value)
    require(abs(value) <= MAX_FINITE, "Binary64 overflow in an audited expression")
    return Fraction(float(value))


def strict_equal(actual, expected, path):
    if isinstance(expected, dict):
        require(type(actual) is dict and set(actual) == set(expected), "Mapping differs: " + path)
        for key in expected:
            strict_equal(actual[key], expected[key], path + "/" + key)
    elif isinstance(expected, list):
        require(type(actual) is list and len(actual) == len(expected), "List differs: " + path)
        for index, value in enumerate(expected):
            strict_equal(actual[index], value, path + "/" + str(index))
    else:
        require(type(actual) is type(expected) and actual == expected, "Copied value differs: " + path)


def gamma(count):
    require(type(count) is int and count >= 0 and count * UNIT_ROUNDOFF < 1,
            "Invalid binary64 operation count")
    return count * UNIT_ROUNDOFF / (1 - count * UNIT_ROUNDOFF)


@dataclass(frozen=True)
class Enclosure:
    nominal: Fraction
    lower: Fraction
    upper: Fraction

    def __post_init__(self):
        require(self.lower <= self.nominal <= self.upper, "Invalid roundoff enclosure")
        require(max(abs(self.lower), abs(self.upper)) <= MAX_FINITE,
                "Possible binary64 overflow in an audited reduction")

    @classmethod
    def point(cls, value):
        value = exact(value)
        return cls(value, value, value)

    @property
    def radius(self):
        return max(self.nominal - self.lower, self.upper - self.nominal)


def dot_enclosure(values, weights):
    """Order-independent enclosure of an ordinary binary64 dot/GEMM reduction."""
    require(len(values) == len(weights) and bool(values), "Invalid dot-product dimensions")
    items = [value if isinstance(value, Enclosure) else Enclosure.point(value) for value in values]
    weights = [exact(value) for value in weights]
    products = [item.nominal * weight for item, weight in zip(items, weights)]
    inherited = sum((item.radius * abs(weight) for item, weight in zip(items, weights)), Fraction())
    magnitude = sum(map(abs, products), Fraction()) + inherited
    require(magnitude <= MAX_FINITE, "Possible overflow of a product or partial reduction sum")
    nominal = sum(products, Fraction())
    if magnitude == 0:
        return Enclosure.point(0.)
    operations = 2 * len(items)  # n products and at most n additions, including accumulator setup.
    underflow = operations * HALF_SUBNORMAL / (1 - operations * UNIT_ROUNDOFF)
    error = inherited + gamma(operations) * magnitude + underflow
    return Enclosure(nominal, nominal - error, nominal + error)


def rounded_enclosure(nominal, lower, upper):
    # Conversion Fraction -> binary64 is monotone and correctly rounded. Round
    # interval endpoints out through that same monotone map, rather than adding
    # an arbitrary tolerance to cancellation-sensitive elementary operations.
    return Enclosure(round64(nominal), round64(lower), round64(upper))


def subtract(left, right):
    return rounded_enclosure(left.nominal - right.nominal,
                             left.lower - right.upper, left.upper - right.lower)


def absolute(value):
    lower = Fraction() if value.lower <= 0 <= value.upper else min(abs(value.lower), abs(value.upper))
    return Enclosure(abs(value.nominal), lower, max(abs(value.lower), abs(value.upper)))


def maximum(values):
    require(bool(values), "Maximum of an empty enclosure list")
    return Enclosure(max(value.nominal for value in values),
                     max(value.lower for value in values), max(value.upper for value in values))


def divide(numerator, denominator):
    require(denominator.lower > 0, "Uncertain or nonpositive denominator")
    endpoints = [a / b for a in (numerator.lower, numerator.upper)
                 for b in (denominator.lower, denominator.upper)]
    return rounded_enclosure(numerator.nominal / denominator.nominal, min(endpoints), max(endpoints))


def relative_change(left, right, *, absolute_difference=False):
    difference = subtract(left, right)
    if absolute_difference:
        difference = absolute(difference)
    return divide(difference, maximum([absolute(right), Enclosure.point(1.)]))


def criterion_passed(value, threshold, path):
    """Preserve the frozen threshold, with a conservative ambiguity guard."""
    threshold = exact(threshold)
    if value.upper < threshold:
        return True
    if value.lower > threshold:
        raise AuditError("Original acceptance criterion failed: " + path)
    raise AuditError("Roundoff enclosure touches/straddles acceptance threshold: " + path)


def outward(value, direction):
    converted = float(value)
    if (direction < 0 and Fraction(converted) > value) or (direction > 0 and Fraction(converted) < value):
        converted = math.nextafter(converted, -math.inf if direction < 0 else math.inf)
    require(math.isfinite(converted), "Nonfinite diagnostic enclosure endpoint")
    return converted


class Comparisons:
    def __init__(self):
        self.arithmetic = []

    def number(self, actual, enclosure, path):
        value = exact(actual)
        require(enclosure.lower <= value <= enclosure.upper,
                "Arithmetic value exceeds the derived binary64 roundoff enclosure: " + path)
        deviation = abs(value - enclosure.nominal)
        fraction = deviation / enclosure.radius if enclosure.radius else Fraction()
        self.arithmetic.append({"path": path, "archived_value": actual,
            "nominal_exact_reduction_rounded_to_binary64": float(enclosure.nominal),
            "lower_bound": outward(enclosure.lower, -1), "upper_bound": outward(enclosure.upper, 1),
            "absolute_deviation_from_nominal": float(deviation),
            "maximum_absolute_roundoff_allowance": outward(enclosure.radius, 1),
            "fraction_of_roundoff_allowance_used": float(fraction)})

    def report(self, actual, expected, path="report"):
        if isinstance(expected, Enclosure):
            self.number(actual, expected, path)
        elif isinstance(expected, dict):
            require(type(actual) is dict and set(actual) == set(expected), "Report mapping differs: " + path)
            for name in expected:
                self.report(actual[name], expected[name], path + "/" + name)
        elif isinstance(expected, list):
            require(type(actual) is list and len(actual) == len(expected), "Report list differs: " + path)
            for index, value in enumerate(expected):
                self.report(actual[index], value, path + "/" + str(index))
        else:
            strict_equal(actual, expected, path)


def load_archive(directory):
    # Preserve the lexical path until the original safe_path checks run;
    # resolving it first would hide a symlinked root or ancestor.
    directory = Path(directory).absolute()
    require(not any(path.is_symlink() for path in (directory, *directory.parents))
            and directory.is_dir(), "Missing/unsafe chamber directory (symlink rejected)")
    expected = {"plan.json", "mechanism.json", "report.json", *(name + ".json.gz" for name in archived.cases())}
    require({path.name for path in directory.iterdir()} == expected | {"manifest.json"},
            "Chamber directory inventory differs")

    def read(name):
        path = safe_path(directory, name)
        require(not path.is_symlink(), "Symlinked chamber evidence")
        raw = path.read_bytes()
        return strict_json(gzip.decompress(raw) if name.endswith(".gz") else raw)

    manifest = read("manifest.json")
    strict_equal(set(manifest), {"files_sha256"}, "manifest keys")
    require(set(manifest["files_sha256"]) == expected, "Chamber manifest inventory differs")
    snapshot = {}
    for name in sorted(expected | {"manifest.json"}):
        path = safe_path(directory, name)
        require(not path.is_symlink(), "Symlinked chamber evidence")
        snapshot[name] = sha(path.read_bytes())
        if name != "manifest.json":
            require(snapshot[name] == manifest["files_sha256"][name], "Chamber evidence bytes changed: " + name)
    plan, mechanism, report = read("plan.json"), read("mechanism.json"), read("report.json")
    for name, value in (("schema", archived.SCHEMA), ("source_files_sha256", archived.source_files()),
            ("cases", archived.cases()), ("common_parameters", archived.COMMON),
            ("criteria", archived.CRITERIA), ("initial_trace_concentrations_m3", archived.TRACE_MIXTURE)):
        strict_equal(plan[name], value, "plan/" + name)
    require(plan["plan_sha256"] == sha(encoded({k: v for k, v in plan.items() if k != "plan_sha256"})),
            "Frozen plan canonical digest differs")
    require(sha(encoded(mechanism)) == plan["mechanism_sha256"] ==
            sha(encoded(archived.carbon.build_mechanism())), "Frozen chamber mechanism differs")
    require(report["report_sha256"] == sha(encoded({k: v for k, v in report.items() if k != "report_sha256"})),
            "Archived report canonical digest differs")
    runs = {name: read(name + ".json.gz") for name in archived.cases()}
    return directory, plan, mechanism, report, runs, snapshot


def element_columns(state, mechanism, widths):
    species = list(mechanism["species"])
    require(set(state) == set(species), "State species differ from the frozen mechanism")
    elements = sorted({element for row in mechanism["species"].values() for element in row["elements"]}) + ["charge"]
    for name, values in state.items():
        require(type(values) is list and len(values) == len(widths), "State/grid dimensions differ")
        require(all(exact(value) >= 0 for value in values), "Negative archived concentration")
    result = {}
    for element in elements:
        coefficients = [mechanism["species"][name].get("charge", 0) if element == "charge"
                        else mechanism["species"][name]["elements"].get(element, 0) for name in species]
        require(all(type(value) is int for value in coefficients), "Noninteger atom/charge inventory")
        layers = [dot_enclosure([state[name][layer] for name in species], coefficients)
                  for layer in range(len(widths))]
        result[element] = dot_enclosure(layers, widths)
    return result


def build_expected_report(plan, mechanism, runs, stored_report, comparisons):
    records, conservation = {}, {}
    for name, run in runs.items():
        p = archived.validate_parameters({**archived.COMMON, **archived.cases()[name]})
        strict_equal(run["parameters"], p, name + "/parameters")
        strict_equal(run["schema"], archived.SCHEMA, name + "/schema")
        strict_equal(run["mechanism_sha256"], plan["mechanism_sha256"], name + "/mechanism")
        for flag in ("full_atmosphere_photochemistry_complete", "observational_validation",
                     "standard_atmospheric_profile_used"):
            strict_equal(run[flag], False, name + "/" + flag)
        strict_equal(run["species_count"], len(mechanism["species"]), name + "/species_count")
        strict_equal(run["reaction_count"], len(mechanism["reactions"]), name + "/reaction_count")
        edges = run["grid"]["z_edges_m"]
        require(len(edges) == p["cells"] + 1 and exact(edges[0]) == 0 and exact(edges[-1]) == exact(p["height_m"]),
                "Chamber grid identity differs")
        widths = [float(round64(exact(right) - exact(left))) for left, right in zip(edges, edges[1:])]
        require(all(value > 0 for value in widths), "Nonpositive chamber cell width")
        initial = element_columns(run["initial_concentrations_m3"], mechanism, widths)
        final = element_columns(run["concentrations_m3"], mechanism, widths)
        require(set(run["relative_element_column_drift"]) == set(initial), "Element drift inventory differs")
        drifts = {element: relative_change(final[element], initial[element]) for element in initial}
        for element, enclosure in drifts.items():
            comparisons.number(run["relative_element_column_drift"][element], enclosure,
                               "payload/" + name + "/relative_element_column_drift/" + element)
        maximum_drift = maximum([absolute(value) for value in drifts.values()])
        conservation[name] = maximum_drift
        history = run["history"]
        require(bool(history) and history[0]["time_s"] == 0 and history[-1]["time_s"] == p["duration_s"],
                "Chamber time-history endpoints differ")
        strict_equal(history[0]["concentrations_m3"], run["initial_concentrations_m3"], name + "/initial history")
        strict_equal(history[-1]["concentrations_m3"], run["concentrations_m3"], name + "/final history")
        columns = {gas: dot_enclosure(values, widths) for gas, values in run["concentrations_m3"].items()}
        records[name] = {
            "final_columns_m2": columns,
            "maximum_element_column_relative_drift": maximum_drift,
            "maximum_transport_relative_budget_residual": max((abs(d["relative_residual"])
                for step in run["transport_diagnostics"] for d in step.values()), default=0.),
            "maximum_radiation_closure_relative_residual": max(row["radiation"]["radiation_closure_relative_residual"]
                for row in history),
            "maximum_HCHO_photolysis_absorption_overshoot": max(row["radiation"]["HCHO_branch_budget_overshoot"]
                for row in history),
            "HCHO_optical_depth_initial": history[0]["radiation"]["maximum_HCHO_vertical_optical_depth"],
            "HCHO_optical_depth_final": history[-1]["radiation"]["maximum_HCHO_vertical_optical_depth"],
            "initial_HCHO_J_s1": {channel: history[0]["radiation"]["photolysis_rates_s1"][channel]
                for channel in archived.carbon.HCHO_CHANNELS},
            "final_HCHO_J_s1": {channel: history[-1]["radiation"]["photolysis_rates_s1"][channel]
                for channel in archived.carbon.HCHO_CHANNELS},
            "final_surface_direct_W_m2": history[-1]["radiation"]["surface_direct_W_m2"],
            "final_surface_diffuse_W_m2": history[-1]["radiation"]["surface_diffuse_W_m2"],
        }
        # The original campaign explicitly required recomputed == stored drift
        # before creating its report. Their archived max linkage must stay exact.
        strict_equal(stored_report["cases"][name]["maximum_element_column_relative_drift"],
            max(abs(value) for value in run["relative_element_column_drift"].values()),
            name + "/maximum drift linkage to archived payload")
    names = ["time_dt20p0", "time_dt10p0", "time_dt5p0", "time_dt2p5"]
    changes = {gas: [relative_change(records[a]["final_columns_m2"][gas], records[b]["final_columns_m2"][gas],
                                    absolute_difference=True) for a, b in zip(names, names[1:])] for gas in TRACKED}
    controls = {name: {gas: relative_change(records[name]["final_columns_m2"][gas],
                    records[names[-1]]["final_columns_m2"][gas]) for gas in TRACKED}
                for name in ("dark", "vertical_eight", "spectral_half")}
    checks, criterion_margins = {}, {}
    for key, threshold in plan["criteria"].items():
        criterion_margins[key] = {}
        for name, record in records.items():
            value = record[key] if isinstance(record[key], Enclosure) else Enclosure.point(record[key])
            require(value.lower >= 0, "Negative conservation/closure metric")
            criterion_passed(value, threshold, name + "/" + key)
            criterion_margins[key][name] = outward(exact(threshold) - value.upper, -1)
        checks[key] = True
    expected_channels = sorted({r["photolysis_id"] for r in mechanism["reactions"] if r["kind"] == "photolysis"})
    for name, run in runs.items():
        strict_equal(run["evaluated_photolysis_channels"], expected_channels, name + "/photolysis channels")
    checks["all_19_photolysis_channels_bound"] = all(len(run["evaluated_photolysis_channels"]) == 19
        and all(not step["photolysis_missing_assumed_zero"] for step in run["chemistry_diagnostics"]) for run in runs.values())
    checks["carbon_rates_never_temperature_clipped"] = all(not step["temperature_clipping"]
        for run in runs.values() for step in run["chemistry_diagnostics"])
    final = records[names[-1]]
    feedback = absolute(subtract(Enclosure.point(final["HCHO_optical_depth_final"]),
                                 Enclosure.point(final["HCHO_optical_depth_initial"])))
    require(feedback.lower > exact(1e-8), "HCHO feedback is absent or at an ambiguous acceptance boundary")
    checks["HCHO_absorption_feedback_changes_during_illumination"] = True
    require(all(checks.values()), "An original chamber coupling check failed")
    expected = {"schema": archived.SCHEMA, "plan_sha256": plan["plan_sha256"], "cases": records,
        "coupling_checks": checks, "coupling_checks_passed": True,
        "time_step_relative_changes": changes, "control_relative_changes_vs_dt2p5": controls,
        "species_count": 31, "reaction_count": 89, "photolysis_channels": 19,
        "laboratory_carbon_radiation_diffusion_coupling_implemented": True,
        "full_atmosphere_photochemistry_complete": False, "convergence_established": False,
        "observational_validation": False, "limitations": plan["limitations"]}
    comparisons.report({k: v for k, v in stored_report.items() if k != "report_sha256"}, expected)
    # Also enforce exact internal arithmetic links using the archived columns.
    # Thus independently valid nearby columns cannot excuse unrelated edits of
    # their downstream cancellation-sensitive time/control diagnostics.
    def stored_column(name, gas):
        return Enclosure.point(stored_report["cases"][name]["final_columns_m2"][gas])
    linked_time = {gas: [float(relative_change(stored_column(a, gas), stored_column(b, gas),
                    absolute_difference=True).nominal) for a, b in zip(names, names[1:])] for gas in TRACKED}
    linked_controls = {name: {gas: float(relative_change(stored_column(name, gas),
                    stored_column(names[-1], gas)).nominal) for gas in TRACKED}
                for name in ("dark", "vertical_eight", "spectral_half")}
    strict_equal(stored_report["time_step_relative_changes"], linked_time, "report/time arithmetic linkage")
    strict_equal(stored_report["control_relative_changes_vs_dt2p5"], linked_controls, "report/control arithmetic linkage")
    return checks, criterion_margins


def verify(directory):
    require(sys.float_info.mant_dig == 53 and sys.float_info.radix == 2 and sys.float_info.rounds == 1,
            "This audit requires IEEE binary64 round-to-nearest")
    directory, plan, mechanism, report, runs, snapshot = load_archive(directory)
    comparisons = Comparisons()
    checks, margins = build_expected_report(plan, mechanism, runs, report, comparisons)
    # Observe the immutable original verifier, do not patch it or convert an
    # unrelated error into a portability success. The independent audit above
    # must pass before these two diagnosed exact-equality failures are recorded.
    try:
        original_result = archived.verify(directory)
        original = {"passed": True, "result": original_result, "error": None}
    except ValueError as exc:
        require(str(exc) in KNOWN_EXACT_FAILURES,
                "Original verifier failed outside the diagnosed exact comparisons: " + str(exc))
        original = {"passed": False, "result": None,
                    "error": {"type": type(exc).__name__, "message": str(exc)}}
    require(snapshot == {name: sha(safe_path(directory, name).read_bytes()) for name in snapshot},
            "Chamber archive changed during independent audit")
    strict_equal(plan["source_files_sha256"], archived.source_files(), "sources after audit")
    return {"schema": SCHEMA, "verification_passed": True,
        "archived_evidence_modified": False, "new_production_solver_calls": 0, "solver_calls": 0,
        "auditor_sha256": sha(Path(__file__).read_bytes()),
        "archive_files_sha256": snapshot, "source_files_sha256": plan["source_files_sha256"],
        "plan_sha256": plan["plan_sha256"], "archived_report_sha256": report["report_sha256"],
        "cases_verified": len(runs), "arithmetic_fields_verified": len(comparisons.arithmetic),
        "archived_exact_verifier": original,
        "coupling_checks": checks, "coupling_checks_passed": True,
        "acceptance_criteria": plan["criteria"], "strict_lower_bounds_on_acceptance_margins": margins,
        "full_atmosphere_photochemistry_complete": False, "convergence_established": False,
        "observational_validation": False, "rigorous_physical_error_bound": False,
        "roundoff_policy": {
            "unit_roundoff": "2^-53", "dot_operation_count": "2*n",
            "gamma_n": "n*u/(1-n*u)",
            "dot_absolute_allowance": "inherited_error + gamma(2*n)*(sum_abs_nominal_products + inherited_error) + 2*n*2^-1075/(1-2*n*u)",
            "element_column_structure": "per-layer 31-species matrix reduction, followed by cell-width dot product",
            "elementary_operations": "Exact rational interval propagation; monotone binary64 rounding of interval endpoints",
            "acceptance_guard": "upper enclosure endpoint must be strictly below the original threshold; touching/straddling is rejected",
            "scope": "Binary64 reduction roundoff only; no allowance for solver, discretization or physical error",
        },
        "arithmetic_field_enclosures": comparisons.arithmetic,
        "runtime": {"python": platform.python_version(), "numpy": archived.np.__version__,
            "scipy": archived.scipy.__version__, "requested_openblas_coretype": os.environ.get("OPENBLAS_CORETYPE"),
            "OPENBLAS_NUM_THREADS": os.environ.get("OPENBLAS_NUM_THREADS"), "OMP_NUM_THREADS": os.environ.get("OMP_NUM_THREADS")},
        "limitations": report["limitations"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("verify",))
    parser.add_argument("--directory", required=True, type=Path)
    args = parser.parse_args(argv)
    print(json.dumps(verify(args.directory), sort_keys=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
