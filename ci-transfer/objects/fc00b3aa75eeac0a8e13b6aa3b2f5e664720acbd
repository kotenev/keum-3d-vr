"""Independent numerical review: no atmospheric source files are modified.

Decimal antiderivatives provide a reference independently of the production
logarithmic-mean implementation. Synthetic profiles exercise constant limits,
large contrasts, internal native knots, and off-knot cell boundaries.
"""
from __future__ import annotations

import argparse
from decimal import Decimal, localcontext
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from labs.concave.advanced import column_profiles, coupled, photodata, settings
from research_tools import atmosphere_convergence
from research_tools.atmosphere_spectral_diagnostics import strict_json

REVIEW_SOURCES = (
    "labs/concave/advanced/column_profiles.py", "labs/concave/advanced/photodata.py",
    "labs/concave/advanced/settings.py", "labs/concave/advanced/coupled.py",
    "research_tools/atmosphere_convergence.py", "research_tools/atmosphere_observations.py",
    "research_tools/atmosphere_spectral_diagnostics.py", "research_tools/review_vertical_projection.py",
)


def canonical(value):
    return hashlib.sha256(json.dumps(settings.json_ready(value), sort_keys=True,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def source_hashes():
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in REVIEW_SOURCES}


def dec(value):
    return Decimal.from_float(float(value))


def reference_integral(native, values, lower, upper):
    """70-digit integration of each log-linear source segment."""
    with localcontext() as context:
        context.prec = 70
        total = Decimal(0)
        for left, right, fleft, fright in zip(native[:-1], native[1:], values[:-1], values[1:]):
            a, b = max(float(left), float(lower)), min(float(right), float(upper))
            if a >= b:
                continue
            x, y = dec(left), dec(right)
            f, g = dec(fleft), dec(fright)
            k = (g.ln() - f.ln()) / (y - x)
            if k == 0:
                total += f * (dec(b) - dec(a))
            else:
                total += f * ((k * (dec(b) - x)).exp() - (k * (dec(a) - x)).exp()) / k
        return total


def relative_error(actual, expected):
    return abs(float(actual) - float(expected)) / max(abs(float(expected)), 1e-300)


def profile_probe(name, native, values, edges):
    got = column_profiles.log_linear_cell_means(native, values, edges)
    wanted = np.array([float(reference_integral(native, values, a, b) / (dec(b) - dec(a)))
                       for a, b in zip(edges[:-1], edges[1:])])
    error = max(relative_error(a, b) for a, b in zip(got, wanted))
    return {"name": name, "cell_means": got.tolist(), "reference_cell_means": wanted.tolist(),
            "max_relative_error": error, "passed": error < 2e-13}


def run(*, execution_plan=None):
    """Return independent probe evidence, binding sources before and after it."""
    reviewed_sources = source_hashes()
    physics_binding = coupled.source_binding()
    plan_evidence = None
    if execution_plan is not None:
        execution_plan = Path(execution_plan).resolve()
        plan_bytes = execution_plan.read_bytes()
        plan = strict_json(plan_bytes)
        if (plan.get("schema") != "keum.atmosphere-vertical-followup.v1"
                or plan.get("plan_sha256") != canonical({k: v for k, v in plan.items() if k != "plan_sha256"})):
            raise ValueError("Execution plan identity or digest changed")
        if plan["source_binding"] != physics_binding:
            raise ValueError("Current physics does not match the frozen execution plan")
        if plan["policy"]["conditional_height_policy"] != atmosphere_convergence.POLICY:
            raise ValueError("Original convergence criteria changed")
        for name in ("research_tools/atmosphere_convergence.py", "research_tools/atmosphere_spectral_diagnostics.py"):
            if reviewed_sources[name] != plan["analysis_sources"][name]:
                raise ValueError("Convergence/parser source differs from the frozen execution plan: " + name)
        plan_evidence = {"path": (execution_plan.relative_to(ROOT).as_posix()
                                  if execution_plan.is_relative_to(ROOT) else str(execution_plan)),
                         "file_sha256": hashlib.sha256(plan_bytes).hexdigest(),
                         "plan_sha256": plan["plan_sha256"]}
    probes = [
        profile_probe("constant_very_large_density", [0., 1., 3.], [1e25, 1e25, 1e25], [0., .3, 2.7, 3.]),
        profile_probe("near_constant_density", [0., 4.], [1e25, 1e25 * (1 + 1e-12)], [0., .001, 3.5, 4.]),
        profile_probe("large_contrast_both_directions", [0., 1., 2.], [1e-200, 1e200, 1e-200], [0., .05, .75, 1.25, 2.]),
        profile_probe("nonmonotone_multiple_knots_non_aligned_cells",
                      [0., 1., 2.3, 5., 8., 10.], [2e20, 1e20, 4e20, 2e20, 3e20, .5e20],
                      [.2, 1.7, 7.1, 9.7]),
    ]
    native = np.array([0., .2, 1.3, 2., 4., 7.])
    values = np.array([8e25, 1e22, 6e23, 1e10, 5e15, 2e20])
    coarse = np.array([.1, 1., 2.8, 6.8])
    coarse_means = column_profiles.log_linear_cell_means(native, values, coarse)
    errors = []
    for r in [2, 4, 8, 13]:
        fine = np.r_[np.concatenate([np.linspace(a, b, r + 1)[:-1] for a, b in zip(coarse[:-1], coarse[1:])]), coarse[-1]]
        means = column_profiles.log_linear_cell_means(native, values, fine)
        restricted = (means * np.diff(fine)).reshape(-1, r).sum(axis=1) / np.diff(coarse)
        errors.append({"refinement": r, "max_relative_error": max(relative_error(a, b) for a, b in zip(restricted, coarse_means))})
    probes.append({"name": "local_coarse_fine_integral_commutation", "results": errors,
                   "passed": all(row["max_relative_error"] < 2e-13 for row in errors)})

    edges = np.array([550., 551., 1000., 2100., 7777., 16000., 100000.])
    H = 1200.
    means = column_profiles.normalized_exponential_cell_means(edges, H)
    errors = []
    with localcontext() as context:
        context.prec = 70
        denominator = (-dec(edges[0]) / dec(H)).exp() - (-dec(edges[-1]) / dec(H)).exp()
        for a, b, mean in zip(edges[:-1], edges[1:], means):
            integral = ((-dec(a) / dec(H)).exp() - (-dec(b) / dec(H)).exp()) / denominator
            errors.append(relative_error(mean * (b - a), integral))
    shifted = column_profiles.normalized_exponential_cell_means(edges - 1e6, H)
    probes.append({"name": "analytic_aerosol_partial_columns_and_offset_invariance",
                   "column_integral": float(means @ np.diff(edges)),
                   "max_partial_column_relative_error": max(errors),
                   "offset_shift_max_relative_error": max(relative_error(a, b) for a, b in zip(means, shifted)),
                   "passed": max(errors) < 2e-13 and np.allclose(means, shifted, rtol=2e-13, atol=0.)
                             and abs(float(means @ np.diff(edges)) - 1.) < 1e-14})

    rejected = []
    for name, native, values, target in [
        ("zero_native_value", [0., 1.], [1., 0.], [0., 1.]),
        ("negative_native_value", [0., 1.], [1., -1.], [0., 1.]),
        ("outside_support", [0., 1.], [1., 2.], [0., 1.1]),
        ("nonascending_native", [0., 0.], [1., 2.], [0., 1.]),
    ]:
        try:
            column_profiles.log_linear_cell_means(native, values, target)
        except ValueError:
            rejected.append(name)
    probes.append({"name": "declared_domain_rejections", "rejected_cases": rejected, "passed": len(rejected) == 4})

    raw = json.loads((ROOT / "labs/concave/advanced/data/atmosphere_reference.json").read_text())
    native = raw["altitude_m"]
    results = []
    for r in [1, 2, 4, 8]:
        edges = settings.Experiment(vertical_refinement=r).grids()[0]
        ref = photodata.reference_atmosphere(edges, vertical_profile_policy="conservative")
        initial = ref["concentrations_m3"]
        quantities = {"air": (raw["air_number_density_m3"], ref["air_number_density_m3"]),
                      **{gas: (vals, initial[gas]) for gas, vals in raw["concentrations_m3"].items()}}
        column_errors = {}
        for name, (source, means) in quantities.items():
            expected = reference_integral(native, source, edges[0], edges[-1])
            column_errors[name] = relative_error(np.dot(means, np.diff(edges)), expected)
        mixture_closure = np.max(np.abs(sum(initial.values()) - ref["air_number_density_m3"]) / ref["air_number_density_m3"])
        results.append({"refinement": r, "column_errors": column_errors, "mixture_closure_relative": float(mixture_closure)})
    probes.append({"name": "afgl_columns_independent_decimal_reference", "results": results,
                   "passed": all(max(row["column_errors"].values()) < 2e-13 and row["mixture_closure_relative"] < 1e-14 for row in results)})

    # These probes exercise the unchanged policy and cannot relax it.
    p2 = atmosphere_convergence.analyze_sequence([1, 2, 4, 8], [2. + h * h for h in [1., .5, .25, .125]])
    nonmonotone = atmosphere_convergence.analyze_sequence([1, 2, 4, 8], [2.04, 1.99, 2.005, 1.999])
    above_gci = atmosphere_convergence.analyze_sequence([1, 2, 4, 8], [1. + 10 * h for h in [1., .5, .25, .125]])
    probes.append({"name": "unchanged_gate_counterexamples", "manufactured_p2_pass": p2["conditional_convergence_gate_passed"],
                   "nonmonotone_rejected": not nonmonotone["conditional_convergence_gate_passed"],
                   "nonmonotone_reason": nonmonotone["reason"],
                   "large_gci_rejected": not above_gci["conditional_convergence_gate_passed"],
                   "large_gci_percent": above_gci["finest_estimate"]["gci_percent"],
                   "passed": p2["conditional_convergence_gate_passed"] and not nonmonotone["conditional_convergence_gate_passed"]
                             and not above_gci["conditional_convergence_gate_passed"]})

    if reviewed_sources != source_hashes() or physics_binding != coupled.source_binding():
        raise ValueError("Reviewed sources changed during independent probes")
    if plan_evidence is not None and hashlib.sha256(execution_plan.read_bytes()).hexdigest() != plan_evidence["file_sha256"]:
        raise ValueError("Execution plan changed during independent probes")
    report = {"schema": "keum.independent-conservative-projection-review.v1",
              "reviewed_files_sha256": reviewed_sources,
              "physics_source_binding": physics_binding,
              "execution_plan": plan_evidence,
              "sources_unchanged_during_review": True,
              "new_solver_calls": 0,
              "all_passed": all(row["passed"] for row in probes), "probes": probes,
              "scope": "Independent profile projection and policy probes; no coupled atmospheric or observational validation claim"}
    report["report_sha256"] = canonical(report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New report path; existing files are never replaced")
    parser.add_argument("--execution-plan", type=Path, help="Require the frozen plan's physics and convergence source hashes")
    args = parser.parse_args(argv)
    output = args.output
    if output.exists() or output.is_symlink():
        raise FileExistsError("Refusing to overwrite an existing report: " + str(output))
    report = run(execution_plan=args.execution_plan)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("xb") as stream:
        stream.write((json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode())
    print(json.dumps({"all_passed": report["all_passed"], "probes": len(report["probes"]), "output": str(output)}, indent=2))
    if not report["all_passed"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
