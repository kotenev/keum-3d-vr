"""Supplementary signed ozone-change and empirical sensitivity diagnostics.

This changes the diagnostic quantity, never the existing total-column gate.
The requested C(20 s)-C(0) is retained with its sign. If every level has the
same sign, a single sign reversal makes it admissible to the unchanged
nonnegative-metric GCI implementation. Reported decimal stability under two
tested perturbations is not a bound or a count of physically accurate digits.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from decimal import Decimal, localcontext
import hashlib
import json
import math
from pathlib import Path

from research_tools import atmosphere_convergence as convergence
from research_tools import atmosphere_knot_aligned as campaign
from research_tools import independent_ozone_knot_audit as independent

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "keum.supplementary-ozone-change.v1"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def shared_rounded_digits(left, right, cap=15):
    """Count identical rounded scientific-notation values up to cap digits."""
    if left == right:
        return cap
    common = 0
    for digits in range(1,cap+1):
        if format(left,f".{digits-1}E") != format(right,f".{digits-1}E"):
            break
        common = digits
    return common


def prepare(directory, destination):
    directory, destination = Path(directory), Path(destination)
    campaign.read_plan(directory)
    plan = {"schema":SCHEMA,"created_at_utc":datetime.now(timezone.utc).isoformat(),
        "campaign_path":directory.relative_to(ROOT).as_posix(),
        "campaign_plan_file_sha256":sha(directory/"plan.json"),
        "source_sha256":sha(Path(__file__)),
        "receipts_present_at_supplementary_design":sorted(p.name for p in (directory/"receipts").glob("*.json")),
        "diagnostic_quantity":"Signed C_O3(20 s)-C_O3(0 s); one fixed sign normalization for a same-sign sequence only.",
        "interpretation":"The total-column criterion remains unchanged and is reported independently. A smaller relative noise floor for a different quantity is not evidence that the total-column gate passed.",
        "height_levels":[1,2,3,4],"policy":dict(convergence.POLICY),
        "sensitivity":"At refinements3 and4 compare nominal,dt/2,rtol/10 in both total column and signed change. Report absolute/relative shifts and common rounded significant digits up to15.",
        "independent_analysis":"Decimal integration of raw binary64 fields and direct unequal-grid power-ratio equation.",
        "digit_scope":"Digits unchanged under these two perturbations only; no rigorous numerical/physical bound, observational validation or full accuracy claim."}
    campaign.write_new(destination/"plan.json",plan)
    campaign.write_new(destination/"executed-source.py",Path(__file__).read_bytes())
    return plan


def analyze(destination):
    destination = Path(destination)
    plan = json.loads((destination/"plan.json").read_bytes())
    campaign.require(plan["schema"] == SCHEMA and plan["source_sha256"] == sha(Path(__file__)),"Supplementary implementation changed")
    campaign.require(sha(destination/"executed-source.py") == plan["source_sha256"],"Supplementary archived source changed")
    directory = ROOT/plan["campaign_path"]
    campaign.require(sha(directory/"plan.json") == plan["campaign_plan_file_sha256"],"Campaign plan changed")
    physical_plan = campaign.read_plan(directory)
    campaign.require(plan["height_levels"] == [1,2,3,4] and plan["policy"] == physical_plan["policy"],"Diagnostic selection/policy changed")
    rows = {}
    for name in physical_plan["tasks"]:
        result = campaign.load(directory,name)
        edges = result["grid"]["z_edges_m"]
        initial = independent.column(edges,result["initial_concentrations_m3"]["O3"])
        final = independent.column(edges,result["concentrations_m3"]["O3"])
        rows[name] = {"initial":initial,"final":final,"change":final-initial,
            "receipt_file_sha256":sha(directory/"receipts"/f"{name}.json")}
    changes = [rows[f"r{r}_height"]["change"] for r in plan["height_levels"]]
    sign = 1 if all(v > 0 for v in changes) else (-1 if all(v < 0 for v in changes) else None)
    if sign is None:
        production = {"conditional_convergence_gate_passed":False,"reason":"mixed_or_zero_change_signs"}
        independent_result = {"gate_passed":False,"reason":"mixed_or_zero_change_signs"}
    else:
        positive = [sign*v for v in changes]
        production = convergence.analyze_sequence(plan["height_levels"],[float(v) for v in positive])
        independent_result = independent.diagnose(plan["height_levels"],positive,plan["policy"])
        campaign.require(production["conditional_convergence_gate_passed"] == independent_result["gate_passed"],"Independent change gate disagrees")
    sensitivity = {}
    for r in (3,4):
        baseline = rows[f"r{r}_height"]
        result = {}
        for kind in ("time-control","ode-control"):
            controlled = rows[f"r{r}_{kind}"]
            metrics = {}
            for label,key in (("total_column","final"),("signed_change","change")):
                shift = abs(controlled[key]-baseline[key])
                relative = shift/abs(baseline[key]) if baseline[key] else None
                metrics[label] = {"absolute_shift_m2":str(shift),
                    "relative_shift":None if relative is None else float(relative),
                    "decimal_sensitivity_order_minus_log10":-math.log10(float(relative)) if relative else None,
                    "common_rounded_significant_digits":shared_rounded_digits(baseline[key],controlled[key]),
                    "digit_count_cap":15,"rigorous_error_bound":False}
            result[kind] = metrics
        sensitivity[f"r{r}"] = result
    original = json.loads((directory/"report.json").read_bytes())
    report = {"schema":SCHEMA,"plan_file_sha256":sha(destination/"plan.json"),
        "campaign_report_file_sha256":sha(directory/"report.json"),
        "rows":{name:{"C0_m2":str(v["initial"]),"C20_m2":str(v["final"]),
            "signed_C20_minus_C0_m2":str(v["change"]),"receipt_file_sha256":v["receipt_file_sha256"]}
                for name,v in rows.items()},
        "sign_normalization":sign,"normalized_quantity":"ozone_loss_C0_minus_C20" if sign == -1 else "ozone_gain_C20_minus_C0",
        "change_analysis":production,"independent_change_analysis":independent_result,
        "tested_sensitivity":sensitivity,
        "original_total_column_gate_passed":original["ozone_conditional_height_gate_passed"],
        "supplementary_change_gate_passed":production["conditional_convergence_gate_passed"],
        "historical_negative_result_preserved":True,"total_column_gate_replaced":False,
        "interpretation":plan["interpretation"],"digit_scope":plan["digit_scope"],
        "full_multidimensional_convergence_established":False,"observational_validation":False,
        "rigorous_error_bound":False}
    report["report_sha256"] = campaign.canonical(report)
    return report


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command",choices=["prepare","analyze","verify"])
    parser.add_argument("--directory",type=Path)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args(argv)
    with localcontext() as context:
        context.prec=80
        if args.command == "prepare":
            campaign.require(args.directory is not None,"Campaign directory required")
            result=prepare(args.directory.resolve(),args.output)
        else:
            result=analyze(args.output)
            if args.command == "analyze":
                campaign.write_new(args.output/"report.json",result)
            else:
                campaign.require(json.loads((args.output/"report.json").read_bytes()) == result,"Supplementary report changed")
    print(json.dumps({"schema":result["schema"],"output":str(args.output),
        "supplementary_change_gate_passed":result.get("supplementary_change_gate_passed"),
        "original_total_column_gate_passed":result.get("original_total_column_gate_passed")}))


if __name__=="__main__":
    main()
