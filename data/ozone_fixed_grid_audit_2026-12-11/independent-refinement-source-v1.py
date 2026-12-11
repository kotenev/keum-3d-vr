"""Independent, standard-library ozone refinement and fixed-grid profile audit.

The diagnostic policy was registered before fine-grid result receipts existed.
It projects every solution to the SAME 76 cells. Decimal arithmetic checks
cancellation in stored binary64 fields. This is a conservative common-grid
diagnostic, not a proof of convergence inside each common cell.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from decimal import Decimal, localcontext
import gc
import gzip
import hashlib
import json
import math
from pathlib import Path

from . import independent_ozone_backend_audit as backend_audit

ROOT = Path(__file__).resolve().parents[1]
LEVELS = [4, 8, 16, 32]
SCHEMA = "keum.independent-ozone-refinement-audit.v1"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def encoded(value):
    return (json.dumps(value, indent=2, allow_nan=False) + "\n").encode()


def write_new(path, value):
    path = Path(path)
    raw = value if isinstance(value, bytes) else encoded(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        require(path.read_bytes() == raw, "existing independent evidence differs: " + str(path))
    else:
        with path.open("xb") as stream:
            stream.write(raw)


def canonical(value):
    return sha(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                          allow_nan=False).encode())


def local_file(directory, name):
    path = (directory / name).resolve()
    require(path.is_relative_to(directory.resolve()) and path.is_file(), "missing or external evidence path")
    return path


def read_plan(directory):
    directory = Path(directory)
    raw = (directory / "plan.json").read_bytes()
    plan = json.loads(raw)
    require(plan["schema"] == "keum.fixed-common-grid-ozone-audit-plan.v1", "unknown fixed-grid audit plan")
    require(plan["height_refinements"] == LEVELS and plan["common_cells"] == 76,
            "predeclared common-grid resolution changed")
    require(plan["definition"]["order_spread_relative_tolerance"] == .25 and
            plan["definition"]["relative_difference_noise_floor"] == 1e-8,
            "predeclared diagnostic thresholds changed")
    campaign = ROOT / plan["campaign_path"]
    campaign_raw = (campaign / "plan.json").read_bytes()
    require(sha(campaign_raw) == plan["campaign_plan_sha256"], "original campaign plan changed")
    physical_plan = json.loads(campaign_raw)
    require(physical_plan["plan_sha256"] == canonical({k: v for k, v in physical_plan.items() if k != "plan_sha256"}),
            "original campaign canonical plan digest changed")
    for path, digest in physical_plan["sources_sha256"].items():
        require(sha(local_file(campaign / "executed-sources", path).read_bytes()) == digest,
                "archived campaign source bytes changed")
    return plan, physical_plan, campaign, sha(raw)


def seal(directory):
    directory = Path(directory)
    _, _, campaign, plan_sha = read_plan(directory)
    sources = {path.relative_to(ROOT).as_posix(): sha(path.read_bytes())
               for path in (Path(__file__), Path(backend_audit.__file__))}
    target = directory / "implementation.json"
    if target.exists():
        current = json.loads(target.read_bytes())
        require(current["sources_sha256"] == sources and current["plan_sha256"] == plan_sha,
                "sealed implementation or policy changed")
        return current
    completed = sorted(p.name for p in (campaign / "receipts").glob("*.json"))
    receipt = {"schema": SCHEMA, "sealed_at_utc": datetime.now(timezone.utc).isoformat(),
               "plan_sha256": plan_sha, "sources_sha256": sources,
               "receipts_present_at_implementation_seal": completed,
               "policy_was_registered_before_fine_receipts": True,
               "implementation_sealed_before_fine_receipts": not any("r16_" in n or "r32_" in n for n in completed)}
    for relative in sources:
        write_new(directory / "executed-sources" / relative, (ROOT / relative).read_bytes())
    write_new(target, receipt)
    return receipt


def compact_result(result):
    metrics = backend_audit.metrics(result)
    summary = result["history"][-1]
    expected = {"surface_direct_W_m2": summary["surface_direct_W_m2"],
                "surface_diffuse_W_m2": summary["surface_diffuse_W_m2"],
                "O3_column_m2": summary["species_columns_m2"]["O3"],
                "O1D_column_m2": summary["species_columns_m2"]["O1D"],
                "red_6300_R": summary["emission_lines"]["A_6300"]["vertical_R"]}
    for key, value in metrics.items():
        require(math.isclose(value, expected[key], rel_tol=1e-10, abs_tol=64 * math.ulp(value)),
                "history disagrees with independently integrated physical fields")
    return {"parameters": result["parameters"], "source_binding": result["source_binding"],
            "edges": result["grid"]["z_edges_m"], "O3": result["concentrations_m3"]["O3"],
            "initial_O3": result["initial_concentrations_m3"]["O3"], "metrics": metrics,
            "backend": result.get("execution_backend")}


def load_old(level, campaign_plan):
    matches = [row for row in campaign_plan["upstream"] if row["task"] == f"r{level}_dt2p5_rtol1e8"]
    require(len(matches) == 1, "missing unique original resolution")
    provenance = matches[0]
    directory = ROOT / provenance["directory"]
    receipt_raw = local_file(directory, "receipts/" + provenance["task"] + ".json").read_bytes()
    require(sha(receipt_raw) == provenance["receipt_file_sha256"], "original receipt changed")
    receipt = json.loads(receipt_raw)
    parts = []
    for part in receipt["parts"]:
        raw = local_file(directory, part["path"]).read_bytes()
        require(sha(raw) == part["sha256"] and len(raw) == part["bytes"], "original payload part changed")
        parts.append(raw)
    packed = b"".join(parts)
    require(sha(packed) == receipt["compressed_sha256"], "original compressed payload changed")
    raw = gzip.decompress(packed)
    require(sha(raw) == receipt["result_sha256"] == provenance["result_sha256"], "original payload changed")
    result = json.loads(raw)
    require(result["source_binding"] == campaign_plan["physical_sources"], "original physical source differs")
    return compact_result(result), {"receipt_sha256": sha(receipt_raw), "result_sha256": sha(raw)}


def load_new(campaign, plan, name):
    receipt_raw = local_file(campaign, "receipts/" + name + ".json").read_bytes()
    receipt = json.loads(receipt_raw)
    require(receipt["task"] == name and receipt["plan_sha256"] == plan["plan_sha256"], "new receipt identity differs")
    require(receipt["parameters"] == plan["tasks"][name]["parameters"], "new task parameters differ")
    packed = local_file(campaign, receipt["result_path"]).read_bytes()
    require(sha(packed) == receipt["compressed_sha256"], "new compressed payload changed")
    raw = gzip.decompress(packed)
    require(sha(raw) == receipt["result_sha256"], "new decompressed payload changed")
    result = json.loads(raw)
    require(result["parameters"] == receipt["parameters"] and result["source_binding"] == plan["physical_sources"],
            "new physical parameters or source differ")
    require(result["execution_backend"]["source_sha256"] == plan["sources_sha256"]["research_tools/atmosphere_batched_radiation.py"],
            "executed backend differs")
    require(receipt["source_unchanged_during_run"] and result["diagnostics"]["source_unchanged_during_run"],
            "physical source changed during execution")
    return compact_result(result), {"receipt_sha256": sha(receipt_raw), "result_sha256": sha(raw)}


def common_columns(edges, density, common):
    require(len(edges) == len(density) + 1 and len(common) >= 2, "invalid profile shape")
    require(all(math.isfinite(x) for x in [*edges, *density, *common]) and all(x >= 0 for x in density),
            "nonphysical profile")
    require(all(b > a for a, b in zip(edges, edges[1:])) and all(b > a for a, b in zip(common, common[1:])),
            "nonincreasing vertical grid")
    require(edges[0] == common[0] and edges[-1] == common[-1], "profile domain differs")
    output = []
    with localcontext() as context:
        context.prec = 80
        for lower, upper in zip(common, common[1:]):
            pieces = []
            for left, right, number in zip(edges, edges[1:], density):
                low, high = max(left, lower), min(right, upper)
                if high > low:
                    pieces.append(Decimal.from_float(float(number)) *
                                  (Decimal.from_float(float(high)) - Decimal.from_float(float(low))))
            output.append(sum(pieces, Decimal(0)))
    return output


def fixed_profile_analysis(columns, policy):
    pairs = []
    with localcontext() as context:
        context.prec = 80
        for coarse, fine in zip(LEVELS, LEVELS[1:]):
            differences = [a - b for a, b in zip(columns[coarse], columns[fine])]
            l1 = sum(map(abs, differences), Decimal(0))
            net = sum(differences, Decimal(0))
            scale = sum(columns[fine], Decimal(0))
            require(scale > 0, "zero ozone column cannot normalize the norm")
            pairs.append({"refinements": [coarse, fine], "common_cell_differences_m2": list(map(float, differences)),
                          "L1_column_difference_m2": float(l1), "signed_column_difference_m2": float(net),
                          "relative_L1": float(l1 / scale),
                          "retained_net_fraction": float(abs(net) / l1) if l1 else None})
    resolved = all(row["relative_L1"] > policy["relative_difference_noise_floor"] for row in pairs)
    values = [row["L1_column_difference_m2"] for row in pairs]
    orders = [math.log2(a / b) for a, b in zip(values, values[1:])] if all(v > 0 for v in values) else []
    positive = len(orders) == 2 and min(orders) > policy["minimum_observed_order"]
    spread = (max(orders) - min(orders)) / max(orders) if positive else None
    consistent = spread is not None and spread <= policy["order_spread_relative_tolerance"]
    return {"pairs": pairs, "observed_orders": orders, "order_spread_relative": spread,
            "above_declared_noise_floor": resolved, "positive_orders": positive,
            "order_consistency_passed": consistent,
            "conditional_fixed_grid_profile_diagnostic_passed": resolved and positive and consistent,
            "within_common_cell_cancellation_resolved": False, "full_profile_norm": False}


def scalar_convergence(values, policy):
    """Independent equal-ratio formulas; no campaign convergence code imported."""
    differences = [a - b for a, b in zip(values, values[1:])]
    scale = max(map(abs, values))
    noise = max(policy["relative_difference_noise_floor"] * scale, policy["roundoff_ulps"] * math.ulp(scale))
    result = {"values": values, "differences": differences, "difference_noise_floor": noise,
              "orders": [], "order_spread_relative": None, "finest_GCI_relative": None,
              "conditional_gate_passed": False}
    if (any(v < 0 for v in values) or not scale or any(abs(d) <= noise for d in differences) or
            any(math.copysign(1, d) != math.copysign(1, differences[0]) for d in differences)):
        return result
    orders = [math.log2(abs(a / b)) for a, b in zip(differences, differences[1:])]
    result["orders"] = orders
    if not all(policy["order_search_minimum"] <= p <= policy["order_search_maximum"] for p in orders):
        return result
    spread = (max(orders) - min(orders)) / max(orders)
    correction = (values[-1] - values[-2]) / math.expm1(orders[-1] * math.log(2))
    extrapolated = values[-1] + correction
    if extrapolated < 0 or abs(values[-1]) <= noise:
        return result
    gci = policy["gci_safety_factor"] * abs(correction) / abs(values[-1])
    result.update(order_spread_relative=spread, finest_GCI_relative=gci,
                  conditional_gate_passed=spread <= policy["order_spread_relative_tolerance"] and gci <= policy["relative_tolerance"])
    return result


def analyze(directory):
    directory = Path(directory)
    fixed_plan, campaign_plan, campaign, fixed_plan_sha = read_plan(directory)
    implementation = seal(directory)
    # Require the completed campaign report so independent agreement is an
    # explicit check, rather than a flag synthesized before all tasks finish.
    campaign_report_raw = (campaign / "report.json").read_bytes()
    campaign_report = json.loads(campaign_report_raw)
    require(campaign_report["plan_sha256"] == campaign_plan["plan_sha256"], "campaign report identity differs")
    inputs, results = {}, {}
    for level in (4, 8):
        results[f"r{level}_height"], inputs[f"r{level}_height"] = load_old(level, campaign_plan)
        gc.collect()
    for name in campaign_plan["tasks"]:
        results[name], inputs[name] = load_new(campaign, campaign_plan, name)
        gc.collect()
    series = {level: results[f"r{level}_height"] for level in LEVELS}
    common = fixed_plan["common_edges_m"]
    require(series[4]["edges"] == common, "common grid differs from archived r4 grid")
    common_columns_by_level = {level: common_columns(row["edges"], row["O3"], common) for level, row in series.items()}
    profiles = fixed_profile_analysis(common_columns_by_level, fixed_plan["definition"])
    columns = {key: scalar_convergence([series[r]["metrics"][key] for r in LEVELS], campaign_plan["policy"])
               for key in series[4]["metrics"]}
    for key, independent in columns.items():
        original = campaign_report["height_analysis"][key]
        require(independent["conditional_gate_passed"] == original["conditional_convergence_gate_passed"],
                "independent scalar convergence status differs: " + key)
        if independent["order_spread_relative"] is not None:
            require(math.isclose(independent["order_spread_relative"], original["order_spread_relative"], rel_tol=1e-9, abs_tol=1e-10),
                    "independent order spread differs: " + key)
        if independent["finest_GCI_relative"] is not None:
            require(math.isclose(independent["finest_GCI_relative"], original["finest_estimate"]["gci_relative"], rel_tol=1e-9, abs_tol=1e-12),
                    "independent GCI differs: " + key)
    base = series[16]["metrics"]["O3_column_m2"] - series[32]["metrics"]["O3_column_m2"]
    controls = {}
    for kind in ("time-control", "ode-control"):
        delta = results[f"r16_{kind}"]["metrics"]["O3_column_m2"] - results[f"r32_{kind}"]["metrics"]["O3_column_m2"]
        sensitivity = abs(delta - base) / abs(base) if base else None
        passed = sensitivity is not None and sensitivity <= campaign_plan["control_contamination_limit_fraction"]
        original = campaign_report["sensitivity_controls"][kind]
        require(passed == original["below_declared_contamination_limit"] and
                (sensitivity is None or math.isclose(sensitivity, original["change_in_spatial_difference_relative"], rel_tol=1e-8, abs_tol=1e-10)),
                "independent sensitivity differs: " + kind)
        controls[kind] = {"spatial_difference_m2": delta, "relative_change": sensitivity,
                          "below_declared_contamination_limit": passed}
    backend = backend_audit.audit(campaign)
    require(backend["all_compared_fields_passed"], "backend equivalence failed")
    return {"schema": SCHEMA, "fixed_policy_sha256": fixed_plan_sha,
            "implementation_sha256": sha((directory / "implementation.json").read_bytes()),
            "campaign_report_sha256": sha(campaign_report_raw), "input_provenance": inputs,
            "original_scalar_gates_independently_reproduced": True, "scalar_convergence": columns,
            "fixed_common_grid_cells": 76, "fixed_common_grid_profile_analysis": profiles,
            "sensitivity_controls": controls, "backend_fields_checked": backend["numeric_values_compared"],
            "backend_equivalence_passed": backend["all_compared_fields_passed"],
            "ozone_supported_by_fixed_grid_diagnostic_and_controls": columns["O3_column_m2"]["conditional_gate_passed"] and
                profiles["conditional_fixed_grid_profile_diagnostic_passed"] and all(row["below_declared_contamination_limit"] for row in controls.values()),
            "policy_registration_before_fine_receipts": True,
            "implementation_registration_before_fine_receipts": implementation["implementation_sealed_before_fine_receipts"],
            "new_solver_calls": 0, "numpy_scipy_or_physics_solver_imports": False,
            "observational_validation": False, "full_multidimensional_convergence_established": False,
            "limitations": ["Same 76 common cells for every pair; within-cell cancellation remains possible.",
                            "Observed orders and GCI are conditional leading-error diagnostics, not rigorous bounds.",
                            "Time/ODE controls quantify sensitivity of the spatial difference, not total physical error."]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("seal", "analyze", "verify"))
    parser.add_argument("--directory", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.command == "seal":
        result = seal(args.directory)
    else:
        result = analyze(args.directory)
        target = args.directory / "report.json"
        if args.command == "analyze":
            write_new(target, result)
        else:
            require(json.loads(target.read_bytes()) == result, "stored independent report differs")
        result = {key: result[key] for key in ("original_scalar_gates_independently_reproduced",
                  "ozone_supported_by_fixed_grid_diagnostic_and_controls", "fixed_common_grid_profile_analysis")}
        result["fixed_common_grid_profile_analysis"].pop("pairs")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
