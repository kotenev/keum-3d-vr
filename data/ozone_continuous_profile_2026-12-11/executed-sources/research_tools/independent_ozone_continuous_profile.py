"""Prospectively registered continuous L1 audit of archived ozone profiles.

Each stored finite-volume density is a piecewise-constant function. The union
of every participating grid partitions the same altitude domain, so integrating
the absolute pointwise difference does not discard variation inside coarse
cells. This norm concerns the archived reconstruction, not an unknown exact
physical profile. The scalar and fixed-common-grid acceptance rules stay intact.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from decimal import Decimal, localcontext
import gc
import hashlib
import json
import math
from pathlib import Path

from research_tools import independent_ozone_refinement_audit as loader
from research_tools import independent_ozone_backend_audit as backend_loader

ROOT = Path(__file__).resolve().parents[1]
LEVELS = [4, 8, 16, 32]
SCHEMA = "keum.ozone-continuous-profile-audit.v1"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def canonical(value):
    return sha(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                          allow_nan=False).encode())


def write_new(path, value):
    raw = value if isinstance(value, bytes) else (json.dumps(value, indent=2, allow_nan=False) + "\n").encode()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        require(path.read_bytes() == raw, "Existing supplementary evidence differs: " + str(path))
    else:
        with path.open("xb") as stream:
            stream.write(raw)


def read_plan(directory):
    directory = Path(directory)
    raw = (directory / "plan.json").read_bytes()
    plan = json.loads(raw)
    require(plan["schema"] == "keum.ozone-continuous-profile-plan.v1" and
            plan["height_refinements"] == LEVELS, "Supplementary plan identity differs")
    campaign = ROOT / plan["campaign_path"]
    campaign_raw = (campaign / "plan.json").read_bytes()
    require(sha(campaign_raw) == plan["campaign_plan_file_sha256"], "Frozen campaign plan changed")
    physical_plan = json.loads(campaign_raw)
    require(physical_plan["plan_sha256"] == plan["campaign_plan_sha256"] ==
            canonical({k: v for k, v in physical_plan.items() if k != "plan_sha256"}),
            "Campaign canonical digest differs")
    definition = plan["definition"]
    require(definition["minimum_observed_order"] == 0. and
            definition["order_spread_relative_tolerance"] == physical_plan["policy"]["order_spread_relative_tolerance"] == .25 and
            definition["relative_difference_noise_floor"] == physical_plan["policy"]["relative_difference_noise_floor"] == 1e-8 and
            definition["control_contamination_limit_fraction"] == physical_plan["control_contamination_limit_fraction"] == .1,
            "Prospectively registered diagnostic thresholds differ")
    require(definition["replaces_scalar_or_fixed76_gate"] is False, "Supplementary scope changed")
    require(not any(name.startswith(("r16_", "r32_")) for name in plan["receipts_present_at_registration"]),
            "Supplementary policy was not recorded before fine receipts")
    for relative, digest in physical_plan["sources_sha256"].items():
        require(sha(loader.local_file(campaign / "executed-sources", relative).read_bytes()) == digest,
                "Frozen source archive changed")
    return plan, physical_plan, campaign, sha(raw)


def seal(directory):
    directory = Path(directory)
    _, _, campaign, plan_sha = read_plan(directory)
    sources = {path.relative_to(ROOT).as_posix(): sha(path.read_bytes())
               for path in (Path(__file__), Path(loader.__file__), Path(backend_loader.__file__))}
    path = directory / "implementation.json"
    if path.exists():
        value = json.loads(path.read_bytes())
        require(value["sources_sha256"] == sources and value["plan_sha256"] == plan_sha,
                "Supplementary audit implementation changed after sealing")
        for relative, digest in sources.items():
            require(sha(loader.local_file(directory / "executed-sources", relative).read_bytes()) == digest,
                    "Supplementary source archive changed")
        return value
    receipts = sorted(p.name for p in (campaign / "receipts").glob("*.json"))
    value = {"schema": SCHEMA, "sealed_at_utc": datetime.now(timezone.utc).isoformat(),
             "plan_sha256": plan_sha, "sources_sha256": sources,
             "receipts_present_at_implementation_seal": receipts,
             "implementation_sealed_before_fine_receipts": not any(n.startswith(("r16_", "r32_")) for n in receipts)}
    for relative in sources:
        write_new(directory / "executed-sources" / relative, (ROOT / relative).read_bytes())
    write_new(path, value)
    return value


def _validate_profile(profile):
    edges, values = profile["edges"], profile["values"]
    require(len(edges) == len(values) + 1 and len(values) > 0, "Invalid continuous-profile shape")
    require(all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)
                for x in [*edges, *values]), "Nonfinite or nonnumeric profile")
    require(all(b > a for a, b in zip(edges, edges[1:])) and all(x >= 0 for x in values),
            "Nonphysical profile or nonincreasing grid")
    return edges, values


def linear_combination_norm(profiles, coefficients):
    """Integrate |sum(c_i*n_i)| exactly over each union interval using Decimal."""
    require(len(profiles) == len(coefficients) and len(profiles) > 0 and
            all(type(c) is int for c in coefficients), "Invalid profile combination")
    arrays = [_validate_profile(profile) for profile in profiles]
    domain = arrays[0][0][0], arrays[0][0][-1]
    require(all((edges[0], edges[-1]) == domain for edges, _ in arrays), "Profile domains differ")
    union = sorted({edge for edges, _ in arrays for edge in edges})
    positions = [0] * len(arrays)
    intervals, signed, norm = [], Decimal(0), Decimal(0)
    component_columns = [Decimal(0)] * len(arrays)
    with localcontext() as context:
        context.prec = 80
        densities = [[Decimal.from_float(float(value)) for value in values] for _, values in arrays]
        for left, right in zip(union, union[1:]):
            width = Decimal.from_float(float(right)) - Decimal.from_float(float(left))
            value = Decimal(0)
            for i, ((edges, _), coefficient) in enumerate(zip(arrays, coefficients)):
                while edges[positions[i] + 1] <= left:
                    positions[i] += 1
                density = densities[i][positions[i]]
                value += coefficient * density
                component_columns[i] += density * width
            contribution = value * width
            norm += abs(contribution)
            signed += contribution
            intervals.append(float(value))
    return {"union_edges_m": union, "union_intervals": len(union) - 1,
            "density_combination_m3": intervals, "L1_m2": float(norm),
            "L1_decimal": str(norm), "signed_integral_m2": float(signed),
            "signed_integral_decimal": str(signed),
            "component_columns_m2": list(map(float, component_columns)),
            "within_stored_cell_reconstruction_cancellation_removed": True}


def profile(row, initial=False):
    return {"edges": row["edges"], "values": row["initial_O3" if initial else "O3"]}


def profile_analysis(series, policy, *, initial=False):
    pairs = []
    for coarse, fine in zip(LEVELS, LEVELS[1:]):
        row = linear_combination_norm([profile(series[coarse], initial), profile(series[fine], initial)], [1, -1])
        column = row["component_columns_m2"][1]
        require(column > 0, "Zero ozone column cannot normalize the profile norm")
        row.update(refinements=[coarse, fine], relative_L1=row["L1_m2"] / column)
        pairs.append(row)
    norms = [row["L1_m2"] for row in pairs]
    orders = [math.log2(a / b) for a, b in zip(norms, norms[1:])] if all(n > 0 for n in norms) else []
    positive = len(orders) == 2 and min(orders) > policy["minimum_observed_order"]
    spread = (max(orders) - min(orders)) / max(orders) if positive else None
    resolved = all(row["relative_L1"] > policy["relative_difference_noise_floor"] for row in pairs)
    consistent = spread is not None and spread <= policy["order_spread_relative_tolerance"]
    return {"pairs": pairs, "observed_orders": orders, "order_spread_relative": spread,
            "above_declared_noise_floor": resolved, "positive_orders": positive,
            "order_consistency_passed": consistent,
            "conditional_continuous_L1_diagnostic_passed": positive and resolved and consistent,
            "norm_is_continuous_L1_of_stored_piecewise_constant_profiles": True,
            "is_norm_to_exact_physical_solution": False}


def analyze(directory):
    directory = Path(directory)
    plan, physical_plan, campaign, plan_sha = read_plan(directory)
    implementation = seal(directory)
    report_raw = (campaign / "report.json").read_bytes()
    original = json.loads(report_raw)
    require(original["plan_sha256"] == physical_plan["plan_sha256"] and original["status"] == "completed",
            "Completed original campaign report is required")
    results, inputs = {}, {}
    for level in (4, 8):
        results[f"r{level}_height"], inputs[f"r{level}_height"] = loader.load_old(level, physical_plan)
        gc.collect()
    for name in physical_plan["tasks"]:
        if physical_plan["tasks"][name]["role"] != "backend-equivalence":
            results[name], inputs[name] = loader.load_new(campaign, physical_plan, name)
            gc.collect()
    series = {level: results[f"r{level}_height"] for level in LEVELS}
    policy = plan["definition"]
    final = profile_analysis(series, policy)
    initial = profile_analysis(series, policy, initial=True)
    denominator = final["pairs"][-1]["L1_m2"]
    controls = {}
    for kind in ("time-control", "ode-control"):
        quartet = [profile(results[f"r16_{kind}"]), profile(results[f"r32_{kind}"]),
                   profile(series[16]), profile(series[32])]
        difference = linear_combination_norm(quartet, [1, -1, -1, 1])
        relative = difference["L1_m2"] / denominator if denominator > 0 else None
        per_grid = {}
        for level in (16, 32):
            shift = linear_combination_norm([profile(results[f"r{level}_{kind}"]), profile(series[level])], [1, -1])
            nominal_column = shift["component_columns_m2"][1]
            shift.update(relative_to_nominal_column=shift["L1_m2"] / nominal_column,
                         relative_to_nominal_finest_spatial_L1=shift["L1_m2"] / denominator if denominator > 0 else None,
                         acceptance_threshold_applied=False)
            per_grid[str(level)] = shift
        controls[kind] = {"spatial_difference_field_change": difference,
                          "relative_to_nominal_spatial_L1": relative,
                          "below_declared_contamination_limit": relative is not None and
                              relative <= policy["control_contamination_limit_fraction"],
                          "per_grid_full_profile_sensitivity": per_grid,
                          "rigorous_error_bound": False}
    supported = final["conditional_continuous_L1_diagnostic_passed"] and all(
        row["below_declared_contamination_limit"] for row in controls.values())
    return {"schema": SCHEMA, "plan_file_sha256": plan_sha,
            "implementation_file_sha256": sha((directory / "implementation.json").read_bytes()),
            "campaign_report_sha256": sha(report_raw), "input_provenance": inputs,
            "height_refinements": LEVELS, "vertical_layers": [19 * level for level in LEVELS],
            "continuous_profile_analysis": final, "initial_continuous_profile_analysis_descriptive_only": initial,
            "sensitivity_controls": controls,
            "supplementary_continuous_profile_and_controls_passed": supported,
            "original_scalar_ozone_gate_passed": original["ozone_conditional_height_gate_passed"],
            "scalar_gate_and_supplementary_diagnostic_passed": original["ozone_conditional_height_gate_passed"] and supported,
            "replaces_original_scalar_or_fixed76_gate": False,
            "policy_registration_before_fine_receipts": True,
            "implementation_registration_before_fine_receipts": implementation["implementation_sealed_before_fine_receipts"],
            "geometry": physical_plan["tasks"]["r16_height"]["parameters"]["geometry"],
            "new_solver_calls": 0, "numpy_scipy_or_physics_solver_imports": False,
            "observational_validation": False, "full_multidimensional_convergence_established": False,
            "mathematical_convergence_proof": False, "rigorous_error_bound": False,
            "limitations": ["Continuous L1 is exact for archived piecewise-constant reconstructions, not for unobserved within-cell physical variation.",
                            "Piecewise-constant reconstruction can show first-order L1 convergence even when conservative cell averages have a higher order.",
                            "Difference-of-differences controls do not bound common temporal shifts; full per-grid shifts are reported separately.",
                            "The existing scalar/GCI and fixed76 diagnostics are preserved; this supplementary diagnostic does not replace them.",
                            "Fixed spectrum, two streams, prescribed background and short exterior-column initial-value experiment."]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("seal", "analyze", "verify"))
    parser.add_argument("--directory", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.command == "seal":
        result = seal(args.directory)
    else:
        report = analyze(args.directory)
        path = args.directory / "report.json"
        if args.command == "analyze":
            write_new(path, report)
        else:
            require(json.loads(path.read_bytes()) == report, "Saved continuous-profile report differs")
        result = {key: report[key] for key in ("supplementary_continuous_profile_and_controls_passed",
                  "original_scalar_ozone_gate_passed", "scalar_gate_and_supplementary_diagnostic_passed",
                  "policy_registration_before_fine_receipts", "implementation_registration_before_fine_receipts")}
        result["continuous_L1_orders"] = report["continuous_profile_analysis"]["observed_orders"]
        result["continuous_L1_order_spread_relative"] = report["continuous_profile_analysis"]["order_spread_relative"]
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
