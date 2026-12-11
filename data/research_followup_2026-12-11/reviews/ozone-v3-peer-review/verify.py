"""Reproduce the already reviewed v3 negative branches and scope guards.

This peer-review harness builds its own report fixtures in memory. It imports
the production scalar analyzer to obtain the report being checked, but runs no
atmospheric solver. The independently implemented Decimal auditor verifies
that report. These synthetic checks do not constitute scientific validation.
"""
from __future__ import annotations

import argparse
import copy
from datetime import datetime, timezone
from decimal import Decimal, localcontext
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from labs.concave.advanced import coupled
from research_tools import atmosphere_convergence as convergence
from research_tools import independent_ozone_knot_audit as independent

CAMPAIGN = ROOT / "data/research_followup_2026-12-11/ozone-knot-aligned"
REVIEWED_SHA256 = {
    "research_tools/independent_ozone_knot_audit.py": "6b433e0c43300acccc18bf52acb5ca4e373a92872cae7cdaebf7384053ed849e",
    "research_tools/test_atmosphere_knot_aligned.py": "7e1a966f783231b5644022968070a305eb681c521f5a137d2c817ecc4eb24590",
    "data/research_followup_2026-12-11/ozone-knot-aligned/plan.json": "475761d1fd2d6bb19f0dddc190337cc67a446db225de2de6aaec4bbe42f1d4e7",
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def require(value, message):
    if not value:
        raise ValueError(message)


def rehash(report):
    report["report_sha256"] = independent.canonical(
        {key: value for key, value in report.items() if key != "report_sha256"})


def fixture(values):
    columns = {f"r{level}_height": Decimal.from_float(float(value))
               for level, value in zip((1, 2, 3, 4), values)}
    for level in (3, 4):
        for role in ("time-control", "ode-control"):
            columns[f"r{level}_{role}"] = columns[f"r{level}_height"]
    analysis = convergence.analyze_sequence([1, 2, 3, 4], list(values))
    nominal = columns["r3_height"] - columns["r4_height"]
    controls = {role: {"relative_change": 0., "passed": True}
                for role in ("time-control", "ode-control")}
    report = {
        "status": "completed", "historical_negative_result_preserved": True,
        "full_multidimensional_convergence_established": False,
        "observational_validation": False, "rigorous_error_bound": False,
        "independent_decimal_columns_m2": {key: str(value) for key, value in columns.items()},
        "metrics": {key: {"O3_column_m2": float(value)} for key, value in columns.items()},
        "height_analysis": {"O3_column_m2": analysis},
        "ozone_conditional_height_gate_passed": analysis["conditional_convergence_gate_passed"],
        "sensitivity_controls": {
            role: {"nominal_spatial_difference_m2": str(nominal),
                   "controlled_spatial_difference_m2": str(nominal),
                   "relative_change": 0., "limit": .1, "passed": True,
                   "rigorous_error_bound": False}
            for role in controls},
    }
    rehash(report)
    return report, columns, controls


def rejected(report, columns, controls):
    rehash(report)
    try:
        independent.check_report_scalar(report, columns, convergence.POLICY, controls)
    except ValueError as exc:
        return str(exc)
    raise ValueError("An altered report was incorrectly accepted")


def run():
    for path, digest in REVIEWED_SHA256.items():
        require(sha(ROOT / path) == digest, "Reviewed input changed: " + path)
    plan_raw = (CAMPAIGN / "plan.json").read_bytes()
    plan = json.loads(plan_raw)
    require(all(sha(ROOT / path) == digest for path, digest in plan["sources_sha256"].items()),
            "Campaign solver/analyzer source changed")
    require(plan["physical_sources"] == coupled.source_binding(), "Physical source changed")
    require(plan["policy"] == convergence.POLICY, "Scientific policy changed")
    previous_seal = json.loads((CAMPAIGN / "independent-implementation-seal-v2.json").read_bytes())
    require(hashlib.sha256(plan_raw).hexdigest() == previous_seal["plan_file_sha256"],
            "Campaign plan changed")
    archived_seals = {}
    for version in ("", "-v2"):
        seal_path = CAMPAIGN / f"independent-implementation-seal{version}.json"
        seal = json.loads(seal_path.read_bytes())
        for name, digest in seal["sources_sha256"].items():
            require(sha(CAMPAIGN / f"independent-executed-sources{version}" / name) == digest,
                    "Retained independent source archive changed")
        archived_seals[seal_path.relative_to(ROOT).as_posix()] = sha(seal_path)
    print("UNCHANGED: campaign solver/analyzer sources, physical sources, policy, plan, v1/v2 archives")

    negative_cases = []
    scope_cases = []
    prefix_cases = []
    with localcontext() as context:
        context.prec = 80
        for label, values in (
            ("no-positive", [4., 3., 2., 1.]),
            ("partial", [104., 101., 100.5, 100.]),
            ("outside-order", [100 + 1 / level**12 for level in (1, 2, 3, 4)]),
            ("negative-limit", [-.01 + 2 / level**2 for level in (1, 2, 3, 4)]),
            ("noise", [100., 100. + 1e-10, 100. + 2e-10, 100. + 3e-10]),
            ("oscillation", [101., 100.2, 100.4, 100.1]),
        ):
            report, columns, controls = fixture(values)
            result = independent.check_report_scalar(report, columns, convergence.POLICY, controls)
            require(result["gate_passed"] is False, "Honest negative case passed the scientific gate")
            negative_cases.append({"case": label, "values": values, "accepted": True,
                                   "gate_passed": False, "reason": result["reason"],
                                   "diagnostic_triplet_count": len(result["diagnostic_triplets"])})
            print("HONEST NEGATIVE ACCEPTED", label, result["reason"], len(result["diagnostic_triplets"]))

        positive_values = [100 + 2 / level**2 for level in (1, 2, 3, 4)]
        valid, columns, controls = fixture(positive_values)
        positive = independent.check_report_scalar(valid, columns, convergence.POLICY, controls)
        require(positive["gate_passed"] is True, "Manufactured p=2 positive control rejected")
        for target, key, value in (
            ("top", "observational_validation", True),
            ("top", "full_multidimensional_convergence_established", True),
            ("top", "rigorous_error_bound", True),
            ("scalar", "asymptotic_convergence_established", True),
            ("scalar", "observational_validation", True),
            ("scalar", "rigorous_error_bound", True),
            ("scalar", "solver_noise_empirically_quantified", True),
            ("scalar", "status", "physically_validated"),
            ("scalar", "reason", "physical_validation_completed"),
            ("control", "rigorous_error_bound", True),
            ("estimate", "interpretation", "Rigorous physical bound"),
        ):
            changed = copy.deepcopy(valid)
            node = (changed if target == "top" else
                    changed["height_analysis"]["O3_column_m2"] if target == "scalar" else
                    changed["sensitivity_controls"]["time-control"] if target == "control" else
                    changed["height_analysis"]["O3_column_m2"]["triplets"][0]["estimate"])
            node[key] = value
            error = rejected(changed, columns, controls)
            scope_cases.append({"target": target, "field": key, "value": value,
                                "rejected_after_rehash": True, "error": error})
            print("TAMPER REJECTED", target, key)

        report, columns, controls = fixture([104., 101., 100.5, 100.])
        for kind in ("remove-good-prefix", "fake-failed-estimate", "fake-failed-order",
                     "change-stop-reason", "change-earned-prefix"):
            changed = copy.deepcopy(report)
            scalar = changed["height_analysis"]["O3_column_m2"]
            if kind == "remove-good-prefix":
                scalar["triplets"] = scalar["triplets"][1:]
            elif kind == "fake-failed-estimate":
                scalar["triplets"][-1]["estimate"] = copy.deepcopy(scalar["triplets"][0]["estimate"])
            elif kind == "fake-failed-order":
                scalar["triplets"][-1]["observed_order"] = 2.
            elif kind == "change-stop-reason":
                scalar["triplets"][-1]["reason"] = "no_root_in_declared_order_interval"
            else:
                scalar["triplets"][0]["observed_order"] += .01
            error = rejected(changed, columns, controls)
            prefix_cases.append({"case": kind, "rejected_after_rehash": True, "error": error})
            print("PREFIX TAMPER REJECTED", kind)

    result = {
        "schema": "keum.ozone-v3-peer-review.v1", "status": "passed",
        "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
        "reviewed_input_sha256": REVIEWED_SHA256,
        "harness_sha256": sha(Path(__file__)),
        "campaign_source_sha256": plan["sources_sha256"],
        "physical_source_binding_sha256": plan["physical_sources"]["sha256"],
        "retained_independent_seals_sha256": archived_seals,
        "scientific_policy": plan["policy"],
        "campaign_sources_plan_policy_and_archives_unchanged": True,
        "honest_negative_cases": negative_cases,
        "positive_control": {"values": positive_values, "gate_passed": True,
                             "observed_orders": positive["observed_orders"]},
        "scope_mutations": scope_cases, "prefix_mutations": prefix_cases,
        "counts": {"accepted_honest_negative_cases": len(negative_cases),
                   "accepted_positive_controls": 1,
                   "rejected_scope_mutations": len(scope_cases),
                   "rejected_prefix_mutations": len(prefix_cases)},
        "production_solver_executed": False, "source_files_modified": False,
        "scientific_thresholds_changed": False,
        "observational_validation": False, "human_review_claimed": False,
        "scope": "Recorded rerun of the already executed peer-review harness; no expanded test set. Synthetic audit branches and report scope only, not physical accuracy or observational validation.",
    }
    print("REVIEW PASSED; no source files edited and no solver executed")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    result = run()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


if __name__ == "__main__":
    main()
