"""Standard-library audit of aligned O3 evidence and unequal-ratio GCI.

No solver, production grid constructor or production convergence analyzer is
imported. Eight full compressed field exports, their fixed plan and exact
binary64 values are checked. The independent Decimal calculations are evidence
about archived values, not an external observation or strict physical bound.
"""
from __future__ import annotations

import argparse
from decimal import Decimal, localcontext
import gzip
import hashlib
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT_MATH_RELATIVE_TOLERANCE = 1e-10


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return sha(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                          allow_nan=False).encode())


def number(value):
    require(type(value) in (float, int) and math.isfinite(value), "Nonfinite/non-numeric field")
    return Decimal.from_float(float(value))


def column(edges, values):
    require(len(edges) == len(values)+1, "Field/grid shape differs")
    e = [number(v) for v in edges]
    n = [number(v) for v in values]
    require(all(b > a for a,b in zip(e,e[1:])) and all(v >= 0 for v in n), "Nonphysical profile")
    return sum((v*(b-a) for a,b,v in zip(e,e[1:],n)), Decimal(0))


def independent_order(refinements, values):
    """Solve direct h**p difference equation independently of production logs."""
    require(len(refinements) == len(values) == 3, "A triplet is required")
    h = [Decimal(1)/Decimal(r) for r in refinements]
    differences = [a-b for a,b in zip(values, values[1:])]
    require(differences[0]*differences[1] > 0, "Oscillatory or zero differences")
    observed = differences[0]/differences[1]
    def ratio(p):
        powers = [(p*v.ln()).exp() for v in h]
        return (powers[0]-powers[1])/(powers[1]-powers[2])
    lower, upper = Decimal("0.001"), Decimal(10)
    require(ratio(lower) <= observed <= ratio(upper), "No positive order in declared range")
    for _ in range(120):
        midpoint = (lower+upper)/2
        if ratio(midpoint) < observed:
            lower = midpoint
        else:
            upper = midpoint
    return (lower+upper)/2


def diagnose(refinements, values, policy):
    scale = max(abs(v) for v in values)
    floor = max(number(policy["relative_difference_noise_floor"])*scale,
                number(policy["roundoff_ulps"])*number(math.ulp(float(scale))))
    differences = [a-b for a,b in zip(values,values[1:])]
    resolved = all(abs(v) > floor for v in differences)
    monotonic = all(differences[0]*v > 0 for v in differences)
    output = {"decimal_columns_m2": [str(v) for v in values],
        "decimal_spatial_differences_m2": [str(v) for v in differences],
        "difference_noise_floor_m2": str(floor), "differences_resolved": resolved,
        "monotonic": monotonic, "observed_orders": [], "order_spread_relative": None,
        "conditional_gci_relative": None, "gate_passed": False}
    if not resolved or not monotonic:
        return output
    try:
        orders = [independent_order(refinements[i:i+3],values[i:i+3]) for i in range(len(values)-2)]
    except ValueError:
        return output
    spread = (max(orders)-min(orders))/max(orders)
    ratio = Decimal(refinements[-1])/Decimal(refinements[-2])
    correction = abs((values[-1]-values[-2])/((orders[-1]*ratio.ln()).exp()-1))
    gci = number(policy["gci_safety_factor"])*correction/abs(values[-1])
    output.update({"observed_orders": [float(v) for v in orders],
        "order_spread_relative": float(spread), "conditional_gci_relative": float(gci),
        "gate_passed": len(values) >= policy["minimum_levels_for_conditional_gate"] and
            spread <= number(policy["order_spread_relative_tolerance"]) and
            gci <= number(policy["relative_tolerance"])})
    return output


def near(actual, expected, label, *, mathematical=False, absolute_allowance=0.):
    actual = float(number(actual))
    expected = float(expected) if isinstance(expected,Decimal) else float(number(expected))
    require(math.isfinite(expected), "Nonfinite expectation")
    # Integral comparisons allow 64 binary64 ulps, matching the inherited
    # arithmetic policy. For log/exp/bisection-derived fields, an additional
    # 1e-10 relative allowance covers algebraically equivalent evaluation of
    # the production log-difference and independent direct-power equations.
    # These are report-reproduction allowances, never scientific gate margins.
    allowance = absolute_allowance+64*max(math.ulp(actual),math.ulp(expected))
    if mathematical:
        allowance += REPORT_MATH_RELATIVE_TOLERANCE*max(abs(actual),abs(expected))
    require(abs(actual-expected) <= allowance, "Report numeric mismatch: "+label)


def check_report_scalar(report, columns, policy, control_results):
    """Check every reported total-O3 scalar, including self-hash and estimates.

    The source-integral route gives exact Decimal columns. After those columns
    validate the report's rounded metric inputs, a second independent route
    analyzes the actual rounded inputs supplied to the production estimator.
    This distinguishes integration roundoff from estimator algebra roundoff.
    """
    require(report.get("report_sha256") == canonical({k:v for k,v in report.items()
            if k != "report_sha256"}), "Report canonical self-hash differs")
    require(set(report["independent_decimal_columns_m2"]) == set(columns), "Missing Decimal column fields")
    for name,value in columns.items():
        require(Decimal(report["independent_decimal_columns_m2"][name]) == value,
                "Report Decimal column differs: "+name)
        near(report["metrics"][name]["O3_column_m2"],value,name+" O3 column")
    scalar = report["height_analysis"]["O3_column_m2"]
    levels = [1,2,3,4]
    values = [number(report["metrics"][f"r{r}_height"]["O3_column_m2"]) for r in levels]
    require(scalar["refinements"] == levels, "Report refinements changed")
    require(scalar["values"] == [report["metrics"][f"r{r}_height"]["O3_column_m2"] for r in levels],
            "Report height inputs differ from its verified metrics")
    require(scalar["normalized_spacing"] == [1/r for r in levels], "Report spacings changed")
    expected = diagnose(levels,values,policy)
    for i,(a,b) in enumerate(zip(values,values[1:])):
        near(scalar["coarse_minus_fine_differences"][i],a-b,"spatial difference")
    require(len(scalar["coarse_minus_fine_differences"]) == 3, "Wrong difference count")
    near(scalar["difference_noise_floor"],Decimal(expected["difference_noise_floor_m2"]),"noise floor")
    require(scalar["conditional_convergence_gate_passed"] == expected["gate_passed"], "Report scalar gate differs")
    require(report["ozone_conditional_height_gate_passed"] == expected["gate_passed"], "Report top-level scalar gate differs")
    if expected["observed_orders"]:
        require(len(scalar["triplets"]) == 2, "Wrong triplet count")
        for i,row in enumerate(scalar["triplets"]):
            require(row["refinements"] == levels[i:i+3] and row["reason"] is None, "Report triplet identity differs")
            order = independent_order(levels[i:i+3],values[i:i+3])
            near(row["observed_order"],order,"observed order",mathematical=True)
            ratio = Decimal(levels[i+2])/Decimal(levels[i+1])
            correction = (values[i+2]-values[i+1])/((order*ratio.ln()).exp()-1)
            absolute = abs(correction)
            gci_abs = number(policy["gci_safety_factor"])*absolute
            gci_rel = gci_abs/abs(values[i+2])
            estimate = row["estimate"]
            for key,number_value in {
                "extrapolated_zero_spacing_value":values[i+2]+correction,
                "signed_correction_to_finest":correction,
                "absolute_discretization_error_estimate":absolute,
                "gci_absolute":gci_abs,"gci_relative":gci_rel,"gci_percent":100*gci_rel,
                "fine_pair_refinement_ratio":ratio}.items():
                near(estimate[key],number_value,key,mathematical=key not in (
                    "extrapolated_zero_spacing_value","fine_pair_refinement_ratio"))
            require(estimate["within_relative_tolerance"] == (gci_rel <= number(policy["relative_tolerance"])), "GCI decision differs")
        # A near-zero spread is a subtraction of two rounded order estimates.
        # Propagate their 1e-10 relative reproduction allowances to a 2e-10
        # absolute spread allowance; the scientific .25 decision is exact.
        near(scalar["order_spread_relative"],expected["order_spread_relative"],"order spread",
             mathematical=True,absolute_allowance=2*REPORT_MATH_RELATIVE_TOLERANCE)
        require(scalar["order_consistency_passed"] == (expected["order_spread_relative"] <= policy["order_spread_relative_tolerance"]), "Order-spread decision differs")
        require(scalar["finest_estimate"] == scalar["triplets"][-1]["estimate"], "Finest estimate differs")
    else:
        require(scalar["triplets"] == [] and scalar["finest_estimate"] is None
                and scalar["order_spread_relative"] is None and scalar["order_consistency_passed"] is False,
                "Unresolved sequence carries an unearned estimate")
    require(set(report["sensitivity_controls"]) == set(control_results), "Control inventory differs")
    nominal = columns["r3_height"]-columns["r4_height"]
    for role,expected_control in control_results.items():
        actual = report["sensitivity_controls"][role]
        pair = columns[f"r3_{role}"]-columns[f"r4_{role}"]
        require(Decimal(actual["nominal_spatial_difference_m2"]) == nominal and
                Decimal(actual["controlled_spatial_difference_m2"]) == pair, "Control Decimal differences changed")
        if expected_control["relative_change"] is None:
            require(actual["relative_change"] is None,"Undefined control reported as a number")
        else:
            near(actual["relative_change"],expected_control["relative_change"],"control relative change",mathematical=True)
        require(actual["limit"] == .1 and actual["passed"] == expected_control["passed"], "Control gate changed")
    return expected


def verify_independent_seals(directory, plan_raw):
    """Validate immutable earlier sources and the explicit current revision."""
    first_path = directory/"independent-implementation-seal.json"
    first_raw = first_path.read_bytes()
    first = json.loads(first_raw)
    require(first["plan_file_sha256"] == sha(plan_raw), "Initial independent seal has wrong plan")
    for name,digest in first["sources_sha256"].items():
        require(sha((directory/"independent-executed-sources"/name).read_bytes()) == digest,
                "Originally sealed independent source changed")
    revision_raw = (directory/"independent-implementation-seal-v2.json").read_bytes()
    revision = json.loads(revision_raw)
    require(revision["previous_seal_sha256"] == sha(first_raw) and
            revision["plan_file_sha256"] == sha(plan_raw), "Independent revision binding differs")
    own = Path(__file__).relative_to(ROOT).as_posix()
    require(revision["sources_sha256"][own] == sha(Path(__file__).read_bytes()), "Current auditor differs from declared revision")
    for name,digest in revision["sources_sha256"].items():
        require(sha((directory/"independent-executed-sources-v2"/name).read_bytes()) == digest,
                "Revised independent source archive changed")
    return {"initial_seal_sha256":sha(first_raw), "revision_seal_sha256":sha(revision_raw)}


def audit(directory):
    directory = Path(directory).resolve()
    plan_raw = (directory/"plan.json").read_bytes()
    plan = json.loads(plan_raw)
    require(plan["schema"] == "keum.ozone-knot-aligned.v1", "Unknown plan")
    require(plan["plan_sha256"] == canonical({k:v for k,v in plan.items() if k != "plan_sha256"}), "Plan digest differs")
    seals = verify_independent_seals(directory,plan_raw)
    historical_raw = (ROOT/plan["historical_plan_path"]).read_bytes()
    require(sha(historical_raw) == plan["historical_plan_file_sha256"], "Historical plan changed")
    historical = json.loads(historical_raw)
    require(plan["policy"] == historical["policy"], "Scientific acceptance criteria changed")
    require(plan["height_levels"] == [1,2,3,4], "Resolution selection changed")
    require(plan["policy"]["order_spread_relative_tolerance"] == .25 and
            plan["policy"]["relative_difference_noise_floor"] == 1e-8 and
            plan["control_contamination_limit_fraction"] == .1, "Declared thresholds changed")
    expected_names = {f"r{r}_height" for r in (1,2,3,4)} | {
        f"r{r}_{kind}" for r in (3,4) for kind in ("time-control","ode-control")}
    require(set(plan["tasks"]) == expected_names, "Incomplete or extended task selection")
    require({p.stem for p in (directory/"receipts").glob("*.json")} == expected_names, "Every declared task receipt is required")
    for relative,digest in plan["sources_sha256"].items():
        require(sha((directory/"executed-sources"/relative).read_bytes()) == digest,
                "Executed source archive changed")
    require(plan["physical_sources"] == historical["physical_sources"], "Physical sources changed")
    base = historical["tasks"]["r16_height"]["parameters"]
    columns, initial_columns, input_hashes = {}, {}, {}
    for name in sorted(expected_names):
        receipt_raw = (directory/"receipts"/f"{name}.json").read_bytes()
        receipt = json.loads(receipt_raw)
        require(receipt["task"] == name and receipt["plan_sha256"] == plan["plan_sha256"], "Receipt task/plan differs")
        require(receipt["parameters"] == plan["tasks"][name], "Receipt parameters differ")
        params = dict(receipt["parameters"])
        require(params.pop("vertical_grid_policy") == "afgl_and_temperature_knots_v1", "Wrong grid family")
        level = params["vertical_refinement"]
        require(name.startswith(f"r{level}_"), "Task refinement differs")
        expected = {**base, "vertical_refinement": level}
        if name.endswith("time-control"):
            expected["coupling_step_s"] = 1.25
        elif name.endswith("ode-control"):
            expected["chemistry_rtol"] = 1e-9
        require(params == expected, "Unplanned physics/numerics changed")
        parts = []
        for i,part in enumerate(receipt["parts"]):
            require(part["path"] == f"results/{name}.json.gz.part{i:03d}", "Part order/path differs")
            raw = (directory/part["path"]).read_bytes()
            require(sha(raw) == part["sha256"] and len(raw) == part["bytes"], "Part hash/size differs")
            parts.append(raw)
        packed = b"".join(parts)
        require(len(packed) == receipt["compressed_bytes"] and sha(packed) == receipt["compressed_sha256"], "Compressed payload differs")
        raw = gzip.decompress(packed)
        require(sha(raw) == receipt["result_sha256"], "Full field payload differs")
        result = json.loads(raw)
        require(result["source_binding"] == plan["physical_sources"] and
                result["parameters"] == receipt["parameters"], "Full field identity differs")
        require(result["diagnostics"]["source_unchanged_during_run"] is True and
                receipt["source_unchanged_during_run"] is True, "Sources changed during run")
        edges = result["grid"]["z_edges_m"]
        require(len(edges)-1 == plan["cell_counts"][name] == 140*level, "Wrong actual resolution")
        require(edges[::level] == plan["base_edges_m"], "Base interval boundaries differ")
        for i,(a,b) in enumerate(zip(plan["base_edges_m"],plan["base_edges_m"][1:])):
            for k in range(level+1):
                require(math.isclose(edges[i*level+k], a+(b-a)*k/level, rel_tol=0, abs_tol=1e-9), "Nonuniform refinement")
        require(result["history"][0]["time_s"] == 0 and result["history"][-1]["time_s"] == 20,
                "Duration differs")
        actual = column(edges,result["concentrations_m3"]["O3"])
        require(math.isclose(float(actual),result["history"][-1]["species_columns_m2"]["O3"],rel_tol=1e-14), "History column differs")
        columns[name] = actual
        initial_columns[name] = column(edges,result["initial_concentrations_m3"]["O3"])
        input_hashes[name] = {"receipt_sha256":sha(receipt_raw), "payload_sha256":sha(raw)}
        del result,raw,packed,parts
    initial_range = max(initial_columns.values())-min(initial_columns.values())
    require(abs(initial_range)/max(initial_columns.values()) < Decimal("2e-14"), "Initial column changed with grid")
    scalar = diagnose([1,2,3,4],[columns[f"r{r}_height"] for r in (1,2,3,4)],plan["policy"])
    controls = {}
    nominal = columns["r3_height"]-columns["r4_height"]
    for role in ("time-control","ode-control"):
        pair = columns[f"r3_{role}"]-columns[f"r4_{role}"]
        change = abs(pair-nominal)/abs(nominal) if nominal else None
        controls[role] = {"relative_change":None if change is None else float(change),
            "passed":change is not None and change <= Decimal("0.1")}
    report_raw = (directory/"report.json").read_bytes()
    report = json.loads(report_raw)
    require(report["plan_sha256"] == plan["plan_sha256"] and report["completed_runs"] == 8,
            "Production report identity differs")
    report_scalar = check_report_scalar(report,columns,plan["policy"],controls)
    require(report["ozone_conditional_height_gate_passed"] == scalar["gate_passed"], "Independent scalar gate disagrees")
    combined = scalar["gate_passed"] and all(row["passed"] for row in controls.values())
    require(report["ozone_height_and_controls_passed"] == combined, "Independent combined gate disagrees")
    return {"schema":"keum.independent-ozone-knot-audit.v2", "status":"verified",
        "plan_file_sha256":sha(plan_raw), "report_file_sha256":sha(report_raw),
        "auditor_sha256":sha(Path(__file__).read_bytes()), "inputs":input_hashes,
        "independent_source_seals":seals,
        "report_math_relative_tolerance":REPORT_MATH_RELATIVE_TOLERANCE,
        "report_scalar_analysis_from_validated_rounded_inputs":report_scalar,
        "initial_column_relative_spread":float(initial_range/max(initial_columns.values())),
        "independent_scalar_analysis":scalar, "independent_sensitivity_controls":controls,
        "ozone_height_and_controls_passed":combined, "historical_negative_result_preserved":True,
        "scientific_thresholds_unchanged":True, "solver_executed":False,
        "observational_validation":False, "full_multidimensional_convergence_established":False}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--check",action="store_true")
    args=parser.parse_args(argv)
    with localcontext() as context:
        context.prec=80
        result=audit(args.directory)
    if args.check:
        require(json.loads(args.output.read_bytes()) == result,"Stored independent audit differs")
    else:
        args.output.parent.mkdir(parents=True,exist_ok=True)
        with args.output.open("x") as stream:
            json.dump(result,stream,indent=2,allow_nan=False)
            stream.write("\n")
    print(json.dumps({key:result[key] for key in ("status","ozone_height_and_controls_passed","scientific_thresholds_unchanged")}))


if __name__=="__main__":
    main()
