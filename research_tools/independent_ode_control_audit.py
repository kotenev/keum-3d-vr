"""Standard-library audit of chemistry-tolerance controls from stored fields.

No campaign, convergence, chemistry or radiation implementation is imported.
The audit reuses only the independently written file reader and raw-field
integrator from independent_time_height_audit. Four-value differences are also
computed with 80-digit Decimal arithmetic. No model is executed by this module.
"""
from __future__ import annotations

import argparse
from decimal import Decimal, localcontext
import gzip
import json
from pathlib import Path

from . import independent_time_height_audit as independent


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "keum.independent-ode-control-audit.v1"
CAMPAIGN_SCHEMA = "keum.atmosphere-ode-controls.v1"
BASELINE_RELATIVE = "data/atmosphere_time_height_2026-12-09"
LEVELS = (4, 8)
require, sha, canonical = independent.require, independent.sha, independent.canonical


def load_parts(inputs, directory, plan, name, namespace):
    receipt = inputs.json(directory, f"receipts/{name}.json", namespace)
    require(receipt.get("status") == "completed" and receipt.get("origin") == "new_execution"
            and receipt.get("task") == name and receipt.get("plan_sha256") == plan["plan_sha256"]
            and receipt.get("source_binding_sha256") == plan["source_binding"]["sha256"],
            "Receipt identity or status differs: " + name)
    require(isinstance(receipt.get("parts"), list) and receipt["parts"], "Missing result parts")
    chunks = []
    for index, part in enumerate(receipt["parts"], 1):
        relative = f"results/{name}.json.gz.part{index:03d}"
        require(part["path"] == relative, "Result parts reordered")
        raw = inputs.read(directory, relative, namespace)
        require(type(part["bytes"]) is int and len(raw) == part["bytes"]
                and sha(raw) == part["sha256"] and 0 < len(raw) <= plan["result_part_bytes"]
                and (index == len(receipt["parts"]) or len(raw) == plan["result_part_bytes"]),
                "Result part hash or size differs: " + relative)
        chunks.append(raw)
    inventory = {p.relative_to(directory).as_posix()
                 for p in (directory / "results").glob(name + ".json.gz.part*")}
    require(inventory == {part["path"] for part in receipt["parts"]}, "Result part inventory differs")
    blob = b"".join(chunks)
    require(len(blob) == receipt["compressed_bytes"] and sha(blob) == receipt["compressed_sha256"],
            "Compressed result identity differs")
    raw = gzip.decompress(blob)
    require(len(raw) == receipt["result_bytes"] and sha(raw) == receipt["result_sha256"],
            "Raw result identity differs")
    result = independent.strict_json(raw)
    independent.verify_result_identity(result, plan["tasks"][name], plan, name)
    return result, receipt


def check_interaction(values, reported):
    require(len(values) == 4, "Four metric values are required")
    a, b, c, d = [independent.number(v, "metric") for v in values]
    gap_nominal, gap_tight = a - b, c - d
    coarse_shift, fine_shift = c - a, d - b
    gap_shift = gap_tight - gap_nominal
    with localcontext() as context:
        context.prec = 80
        exact = (Decimal.from_float(c) - Decimal.from_float(d)
                 - Decimal.from_float(a) + Decimal.from_float(b))
    exact_rounded = float(exact)
    denominator = abs(gap_nominal)
    relative = lambda value: abs(value) / denominator if denominator else None
    expected = {
        "signed_spatial_gap_nominal": gap_nominal,
        "signed_spatial_gap_tight": gap_tight,
        "coarse_grid_tolerance_shift": coarse_shift,
        "fine_grid_tolerance_shift": fine_shift,
        "spatial_gap_shift": gap_shift,
        "compensated_four_value_difference": exact_rounded,
        "floating_point_identity_residual": gap_shift - (coarse_shift - fine_shift),
        "absolute_nominal_spatial_gap": denominator,
        "coarse_shift_over_nominal_spatial_gap": relative(coarse_shift),
        "fine_shift_over_nominal_spatial_gap": relative(fine_shift),
        "gap_shift_over_nominal_spatial_gap": relative(gap_shift),
        "rigorous_error_bound": False, "convergence_established": False}
    require(set(reported) == set(expected), "Interaction report field inventory differs")
    for key, value in expected.items():
        if value is None or isinstance(value, bool):
            require(reported[key] is value, "Interaction scope or undefined denominator differs: " + key)
        else:
            require(type(reported[key]) in (float, int) and reported[key] == value,
                    "Independent interaction arithmetic differs: " + key)
    return {"decimal_precision": 80, "exact_difference_of_binary64_inputs": str(exact),
            "rounded_exact_difference": exact_rounded,
            "nested_subtraction_minus_exact_rounded": gap_shift - exact_rounded,
            "reported_arithmetic_consistent": True, "rigorous_error_bound": False}


def checked_identity(value, hash_key, message):
    require(value.get(hash_key) == canonical({k: v for k, v in value.items() if k != hash_key}), message)


def audit(directory):
    directory = Path(directory).absolute()
    inputs = independent.Inputs()
    for implementation in (__file__, independent.__file__):
        inputs.read(ROOT, Path(implementation).relative_to(ROOT).as_posix(), "auditor")
    plan = inputs.json(directory, "plan.json", "controls")
    report = inputs.json(directory, "report.json", "controls")
    require(plan.get("schema") == report.get("schema") == CAMPAIGN_SCHEMA, "Unexpected campaign schema")
    checked_identity(plan, "plan_sha256", "Plan digest differs")
    checked_identity(report, "report_sha256", "Report digest differs")
    require(report.get("status") == "completed" and report.get("plan_sha256") == plan["plan_sha256"],
            "Incomplete or unrelated report")
    require(plan["baseline_evidence_relative_path"] == BASELINE_RELATIVE, "Baseline location differs")
    baseline = ROOT / BASELINE_RELATIVE
    baseline_plan = inputs.json(baseline, "plan.json", "baseline")
    baseline_report = inputs.json(baseline, "report.json", "baseline")
    checked_identity(baseline_plan, "plan_sha256", "Baseline plan digest differs")
    checked_identity(baseline_report, "report_sha256", "Baseline report digest differs")
    require(baseline_plan["plan_sha256"] == plan["baseline_plan_sha256"]
            == baseline_report["plan_sha256"], "Baseline plan linkage differs")
    require(plan["runtime"] == baseline_plan["runtime"] == report["runtime"], "Frozen runtime differs")
    require(plan["source_binding"] == baseline_plan["source_binding"], "Physics changed between tolerance pairs")
    binding = plan["source_binding"]
    require(binding["sha256"] == canonical(binding["files_sha256"])
            == report["source_binding_sha256"], "Physics manifest hash differs")
    for relative, digest in binding["files_sha256"].items():
        require(sha(inputs.read(ROOT, relative, "implementation")) == digest, "Physics bytes changed")
    archive = directory / "executed-analysis-sources"
    require(not any(p.is_symlink() for p in archive.rglob("*"))
            and {p.relative_to(archive).as_posix() for p in archive.rglob("*") if p.is_file()}
            == set(plan["analysis_sources"]), "Archived analysis inventory differs")
    for relative, digest in plan["analysis_sources"].items():
        require(sha(inputs.read(ROOT, relative, "implementation")) == digest
                and sha(inputs.read(archive, relative, "executed-analysis")) == digest,
                "Executed analysis bytes differ")
    policy = plan["policy"]
    require(policy == report["policy"] and policy["levels"] == [4, 8]
            and policy["coupling_step_s"] == 2.5 and policy["baseline_chemistry_rtol"] == 1e-7
            and policy["tight_chemistry_rtol"] == 1e-8
            and policy["absolute_chemistry_tolerance_m3"] == .01
            and policy["new_acceptance_threshold"] is None, "Tolerance policy changed")
    for key in ("historical_results_replaced", "full_multidimensional_convergence_established",
                "observational_validation", "rigorous_error_bound"):
        require(policy[key] is False and report[key] is False, "Unsupported scientific claim: " + key)
    require(report["archived_code_executed"] is False, "Archived executable claim changed")
    require((report["new_coupled_runs"], report["reused_coupled_runs"], report["total_parameter_points"])
            == (2, 2, 4), "Execution count differs")
    names = [f"r{level}_dt2p5_rtol1e8" for level in LEVELS]
    require(set(plan["tasks"]) == set(names) and set(plan["task_sha256"]) == set(names)
            and plan["new_tasks"] == names and plan["reused_inputs"] == {}, "Task inventory differs")
    require(plan["execution_environment"] == {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"}
            and plan["result_part_bytes"] == baseline_plan["result_part_bytes"], "Execution environment differs")
    verification_raw = inputs.read(directory, "baseline-verification.json", "controls")
    require(sha(verification_raw) == plan["baseline_verification_sha256"], "Baseline verification bytes differ")
    verification = independent.strict_json(verification_raw)
    require(verification["verification_passed"] is True and verification["new_solver_calls"] == 0
            and verification["plan_sha256"] == baseline_plan["plan_sha256"], "Baseline verification identity differs")

    metrics, fields, decimal_metrics = {}, {}, {}
    expected_baseline_paths = {"plan.json", "report.json"}
    new_input_hashes = {}
    for level in LEVELS:
        nominal_name, tight_name = f"r{level}_dt2p5", f"r{level}_dt2p5_rtol1e8"
        nominal_parameters = baseline_plan["tasks"][nominal_name]
        require(nominal_parameters["coupling_step_s"] == 2.5
                and nominal_parameters["chemistry_rtol"] == 1e-7, "Nominal parameters changed")
        require(plan["tasks"][tight_name] == {**nominal_parameters, "chemistry_rtol": 1e-8}
                and plan["task_sha256"][tight_name] == canonical(plan["tasks"][tight_name]),
                "More than chemistry rtol changed")
        nominal, nominal_receipt = load_parts(inputs, baseline, baseline_plan, nominal_name, "baseline")
        tight, tight_receipt = load_parts(inputs, directory, plan, tight_name, "controls")
        expected_baseline_paths.add(f"receipts/{nominal_name}.json")
        expected_baseline_paths.update(part["path"] for part in nominal_receipt["parts"])
        new_input_hashes[f"receipts/{tight_name}.json"] = inputs.files[f"controls/receipts/{tight_name}.json"][1]
        new_input_hashes.update({part["path"]: part["sha256"] for part in tight_receipt["parts"]})
        for field in ("grid", "background", "initial_concentrations_m3"):
            require(nominal[field] == tight[field], "Tolerance pair changed grid/background/initial fields")
        for kind, value in (("nominal", nominal), ("tight", tight)):
            label = f"r{level}/{kind}"
            metric, field, decimal = independent.raw_metrics(value)
            require(metric == report["summaries"][f"r{level}"][kind]["metrics"],
                    "Raw field integral differs from reported metrics: " + label)
            metrics[label], fields[label], decimal_metrics[label] = metric, field, decimal
    require(set(plan["baseline_input_sha256"]) == expected_baseline_paths, "Baseline input inventory differs")
    for relative, digest in plan["baseline_input_sha256"].items():
        require(sha(inputs.read(baseline, relative, "baseline")) == digest, "Baseline input bytes differ")
    require(report["input_files_sha256"] == new_input_hashes, "Report input manifest differs")
    require(set(report["tolerance_spatial_interaction"]) == set(independent.METRICS), "Metric inventory differs")
    interaction = {}
    for metric in independent.METRICS:
        interaction[metric] = check_interaction(
            [metrics[label][metric] for label in ("r4/nominal", "r8/nominal", "r4/tight", "r8/tight")],
            report["tolerance_spatial_interaction"][metric])
    common = fields["r4/nominal"]["edges"][::4]
    ozone = {f"r{level}": independent.ozone_cell_check(
        fields[f"r{level}/nominal"], fields[f"r{level}/tight"], common,
        report["ozone_nominal_minus_tight_common_cell_budgets"][f"r{level}"], f"r{level}")
        for level in LEVELS}
    inputs.unchanged()
    result = {"schema": SCHEMA, "verification_passed": True, "new_solver_calls": 0,
              "archived_code_executed": False, "checked_parameter_points": 4,
              "plan_sha256": plan["plan_sha256"], "report_sha256": report["report_sha256"],
              "raw_metrics": metrics, "decimal_column_checks": decimal_metrics,
              "decimal_tolerance_interaction": interaction,
              "ozone_nominal_minus_tight_common_cell_checks": ozone,
              "input_files_sha256": {name: digest for name, (_, digest) in sorted(inputs.files.items())},
              "full_multidimensional_convergence_established": False,
              "observational_validation": False, "rigorous_error_bound": False}
    result["audit_sha256"] = canonical(result)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    result = audit(args.directory)
    payload = json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n"
    if args.output is None:
        print(payload, end="")
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x") as stream:
            stream.write(payload)
        print(json.dumps({"verification_passed": True, "new_solver_calls": 0,
                          "output": str(args.output), "audit_sha256": result["audit_sha256"]}))


if __name__ == "__main__":
    main()
