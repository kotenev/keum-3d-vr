"""Independent, standard-library-only audit of a completed time/height campaign.

No campaign, convergence, budget or physics module is imported. Raw stored
fields are integrated again; equal-ratio orders use the closed log2 formula.
Common-cell ozone differences additionally use 80-digit Decimal summation of
binary64 layer products. This verifies retained evidence and reported arithmetic,
not the atmospheric model or a new scientific acceptance criterion.
"""
from __future__ import annotations

import argparse
from decimal import Decimal, localcontext
import gzip
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import sys


SCHEMA = "keum.independent-time-height-audit.v1"
ROOT = Path(__file__).resolve().parents[1]
EXPECTED_POLICY = {
    "relative_tolerance": 0.05, "order_spread_relative_tolerance": 0.25,
    "order_search_minimum": 0.001, "order_search_maximum": 10.0,
    "minimum_refinement_ratio": 1.1, "relative_difference_noise_floor": 1e-8,
    "roundoff_ulps": 64, "gci_safety_factor": 1.25,
    "minimum_levels_for_conditional_gate": 4, "raw_metric_relative_tolerance": 1e-10,
}
METRICS = ("surface_direct_W_m2", "surface_diffuse_W_m2", "O3_column_m2",
           "O1D_column_m2", "red_6300_R")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return sha(json.dumps(value, sort_keys=True, separators=(",", ":"),
                          allow_nan=False).encode())


def strict_json(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, "Duplicate JSON key: " + key)
            result[key] = value
        return result
    def reject_constant(value):
        raise ValueError("Nonfinite JSON constant: " + value)
    def finite_float(value):
        number = float(value)
        require(math.isfinite(number), "Nonfinite JSON float")
        return number
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=reject_constant,
                      parse_float=finite_float)


def safe_path(root, relative):
    root = Path(root).absolute()
    require(isinstance(relative, str) and relative, "Missing evidence path")
    path = PurePosixPath(relative)
    require(path.as_posix() == relative and not path.is_absolute()
            and ".." not in path.parts and "\\" not in relative, "Unsafe evidence path")
    target = root.joinpath(*path.parts)
    require(not any(p.is_symlink() for p in (target, *target.parents)), "Evidence symlink rejected")
    require(target.is_file() and target.resolve().is_relative_to(root.resolve()),
            "Missing or escaping evidence: " + relative)
    return target


class Inputs:
    def __init__(self):
        self.files = {}

    def read(self, root, relative, namespace):
        path = safe_path(root, relative)
        raw = path.read_bytes()
        key = namespace + "/" + relative
        digest = sha(raw)
        if key in self.files:
            require(self.files[key][1] == digest, "Evidence changed during audit: " + key)
        self.files[key] = (path, digest)
        return raw

    def json(self, root, relative, namespace):
        return strict_json(self.read(root, relative, namespace))

    def unchanged(self):
        for label, (path, digest) in self.files.items():
            require(not any(p.is_symlink() for p in (path, *path.parents))
                    and path.is_file() and sha(path.read_bytes()) == digest,
                    "Evidence changed during audit: " + label)


def number(value, name, *, nonnegative=True):
    require(type(value) in (float, int) and math.isfinite(value)
            and (not nonnegative or value >= 0), "Invalid numerical value: " + name)
    return float(value)


def vector(value, length, name, *, nonnegative=True):
    require(isinstance(value, list) and len(value) == length, "Invalid vector shape: " + name)
    return [number(v, name, nonnegative=nonnegative) for v in value]


def grid(value, name):
    require(isinstance(value, list) and len(value) >= 2, "Invalid grid: " + name)
    result = vector(value, len(value), name)
    require(all(a < b for a, b in zip(result, result[1:])), "Non-increasing grid: " + name)
    return result


def derived_close(actual, expected, name):
    """Arithmetic-only allowance for independent log/Decimal evaluation.

    No scientific difference floor, order-consistency threshold or GCI gate is
    changed. Raw fsum metrics are checked exactly in audit(), not with this rule.
    """
    actual = number(actual, name, nonnegative=False)
    expected = number(expected, name, nonnegative=False)
    allowance = 256 * sys.float_info.epsilon * max(abs(actual), abs(expected))
    allowance = max(allowance, 8 * max(math.ulp(actual), math.ulp(expected)))
    require(abs(actual - expected) <= allowance, "Independent arithmetic differs: " + name)


def decimal_sum_float_terms(terms):
    with localcontext() as context:
        context.prec = 80
        return float(sum((Decimal.from_float(float(v)) for v in terms), Decimal(0)))


def raw_metrics(result):
    """Reintegrate five functionals without stored scalar/history shortcuts."""
    edges = grid(result["grid"]["z_edges_m"], "heights")
    waves = grid(result["grid"]["wavelengths_nm"], "wavelengths")
    widths = [b - a for a, b in zip(edges, edges[1:])]
    species = {}
    for gas in ("O3", "O1D"):
        species[gas] = vector(result["concentrations_m3"][gas], len(widths), gas)
    initial = vector(result["initial_concentrations_m3"]["O3"], len(widths), "initial O3")
    metrics = {}
    for field, metric in (("direct_down_flux_W_m2_nm", METRICS[0]),
                          ("diffuse_down_flux_W_m2_nm", METRICS[1])):
        samples = vector(result["radiation"][field][0], len(waves), metric)
        metrics[metric] = math.fsum((waves[i+1] - waves[i]) *
                                    (samples[i] + samples[i+1]) / 2
                                    for i in range(len(waves) - 1))
    for gas in ("O3", "O1D"):
        metrics[gas + "_column_m2"] = math.fsum(n * dz for n, dz in zip(species[gas], widths))
    lines = [line for line in result["emission_lines"] if line.get("name") == "A_6300"]
    require(len(lines) == 1, "Exactly one A_6300 raw emission field is required")
    photons = vector(lines[0]["photons_m3_s"], len(widths), "A_6300 photons")
    metrics["red_6300_R"] = math.fsum(n * dz for n, dz in zip(photons, widths)) / 1e10
    with localcontext() as context:
        context.prec = 80
        decimal_column = sum((Decimal.from_float(n) * Decimal.from_float(dz)
                              for n, dz in zip(species["O3"], widths)), Decimal(0))
    decimal_as_float = float(decimal_column)
    # Forward rounding bound for this positive dot product, separate from gates.
    k = len(widths) + 2
    allowance = k * sys.float_info.epsilon / (1 - k * sys.float_info.epsilon) * decimal_as_float
    require(abs(metrics["O3_column_m2"] - decimal_as_float) <= allowance,
            "O3 fsum integral differs from independent Decimal products")
    field = {"edges": edges, "initial": initial, "final": species["O3"]}
    diagnostic = {"decimal_precision": 80, "decimal_O3_column_m2": str(decimal_column),
                  "fsum_minus_decimal_rounded_m2": metrics["O3_column_m2"] - decimal_as_float,
                  "positive_dot_rounding_allowance_m2": allowance}
    return metrics, field, diagnostic


def verify_result_identity(result, parameters, plan, name):
    require(result.get("schema") == "keum.atmosphere-experiment.v2"
            and result.get("status") == "completed", "Incomplete result: " + name)
    require(result.get("parameters") == parameters, "Result parameters differ: " + name)
    require(result.get("source_binding") == plan["source_binding"], "Result physics binding differs: " + name)
    require(result.get("runtime") == plan["runtime"], "Result runtime differs: " + name)
    require(result.get("diagnostics", {}).get("source_unchanged_during_run") is True,
            "Result reported changed source: " + name)
    steps = math.ceil(parameters["duration_s"] / parameters["coupling_step_s"])
    times = [min(i * parameters["coupling_step_s"], parameters["duration_s"]) for i in range(steps + 1)]
    require([frame["time_s"] for frame in result["history"]] == times
            and len(result["diagnostics"]["chemistry_steps"]) == steps, "Temporal history differs: " + name)


def load_result(inputs, directory, plan, previous, previous_plan, name):
    if name in plan["reused_inputs"]:
        provenance = plan["reused_inputs"][name]
        receipt = inputs.json(previous, provenance["receipt"], "previous")
        blob = inputs.read(previous, provenance["result"], "previous")
        require(receipt["task"] == provenance["original_task"]
                and receipt["plan_sha256"] == provenance["original_plan_sha256"] == previous_plan["plan_sha256"],
                "Reused receipt identity differs")
        require(sha(blob) == provenance["compressed_sha256"]
                and receipt["result_sha256"] == provenance["result_sha256"], "Reused provenance differs")
        origin = "verified_previous_execution"
    else:
        receipt = inputs.json(directory, f"receipts/{name}.json", "campaign")
        require(receipt["task"] == name and receipt["plan_sha256"] == plan["plan_sha256"]
                and receipt["origin"] == "new_execution", "New receipt identity differs")
        parts = receipt["parts"]
        require(isinstance(parts, list) and parts, "Missing raw result parts")
        chunks = []
        for index, part in enumerate(parts, 1):
            relative = f"results/{name}.json.gz.part{index:03d}"
            require(part["path"] == relative, "Result parts reordered or path changed")
            chunk = inputs.read(directory, relative, "campaign")
            require(type(part["bytes"]) is int and len(chunk) == part["bytes"]
                    and sha(chunk) == part["sha256"] and 0 < len(chunk) <= plan["result_part_bytes"]
                    and (index == len(parts) or len(chunk) == plan["result_part_bytes"]), "Result part hash/size differs")
            chunks.append(chunk)
        actual_parts = {p.relative_to(directory).as_posix() for p in (directory / "results").glob(name + ".json.gz.part*")}
        require(actual_parts == {part["path"] for part in parts}, "Unexpected result part inventory")
        blob = b"".join(chunks)
        origin = "new_execution"
    require(receipt.get("status") == "completed"
            and receipt["source_binding_sha256"] == plan["source_binding"]["sha256"], "Receipt status/source differs")
    require(type(receipt["compressed_bytes"]) is int and len(blob) == receipt["compressed_bytes"]
            and sha(blob) == receipt["compressed_sha256"], "Compressed result identity differs")
    raw = gzip.decompress(blob)
    require(type(receipt["result_bytes"]) is int and len(raw) == receipt["result_bytes"]
            and sha(raw) == receipt["result_sha256"], "Raw result identity differs")
    result = strict_json(raw)
    verify_result_identity(result, plan["tasks"][name], plan, name)
    return result, receipt, origin


def check_sequence(values, reported, policy, label):
    """Closed-form independent check for four equally refined parameter points."""
    require(len(values) == 4 and reported["refinements"] == [1, 2, 4, 8], "Unexpected sequence levels")
    require(reported["values"] == values, "Sequence values differ: " + label)
    gaps = [a - b for a, b in zip(values, values[1:])]
    scale = max(abs(v) for v in values)
    floor = max(policy["relative_difference_noise_floor"] * scale,
                policy["roundoff_ulps"] * math.ulp(scale))
    require(reported["coarse_minus_fine_differences"] == gaps
            and reported["difference_noise_floor"] == floor, "Sequence differences/floor differ")
    reason = None
    if scale == 0:
        reason = "zero_sequence_does_not_identify_order"
    elif any(abs(d) <= floor for d in gaps):
        reason = "differences_unresolved_above_declared_noise_floor"
    elif any(math.copysign(1, d) != math.copysign(1, gaps[0]) for d in gaps[1:]):
        reason = "oscillatory_sequence"
    if reason:
        require(reported["reason"] == reason and reported["triplets"] == []
                and reported["conditional_convergence_gate_passed"] is False, "Unresolved sequence mislabeled")
        return {"orders_log2": [], "reason": reason, "reported_gate_consistent": True}
    orders = []
    gci = None
    for index in range(2):
        ratio = abs(gaps[index] / gaps[index+1])
        order = math.log2(ratio)
        reason = ("no_positive_observed_order" if order <= 0 else
                  "no_root_in_declared_order_interval" if not policy["order_search_minimum"] <= order <= policy["order_search_maximum"] else None)
        row = reported["triplets"][index]
        if reason:
            require(row["observed_order"] is None and row["reason"] == reason
                    and reported["reason"] == reason and reported["conditional_convergence_gate_passed"] is False,
                    "Unidentified observed order mislabeled")
            return {"orders_log2": orders + [None], "reason": reason, "reported_gate_consistent": True}
        derived_close(row["observed_order"], order, label + " observed order")
        orders.append(order)
        fine, middle = values[index+2], values[index+1]
        correction = (fine - middle) / (2**order - 1)
        gci = policy["gci_safety_factor"] * abs(correction) / abs(fine)
        derived_close(row["estimate"]["gci_relative"], gci, label + " GCI")
        derived_close(row["estimate"]["extrapolated_zero_spacing_value"], fine + correction,
                      label + " Richardson limit")
    spread = (max(orders) - min(orders)) / max(orders)
    derived_close(reported["order_spread_relative"], spread, label + " order spread")
    expected_gate = spread <= policy["order_spread_relative_tolerance"] and gci <= policy["relative_tolerance"]
    require(reported["conditional_convergence_gate_passed"] is expected_gate, "Reported conditional gate differs")
    return {"orders_log2": orders, "order_spread_relative": spread,
            "gci_relative": gci, "reported_gate_consistent": True}


def ozone_cell_check(coarse, fine, common, reported, label):
    require(reported["common_edges_m"] == common and reported["comparison"] == "coarse minus fine",
            "Common-grid identity differs")
    require(coarse["edges"][0] == fine["edges"][0] == common[0]
            and coarse["edges"][-1] == fine["edges"][-1] == common[-1]
            and set(common).issubset(coarse["edges"]) and set(coarse["edges"]).issubset(fine["edges"]),
            "Ozone grids are not exactly nested")
    output = {}
    for field in ("initial", "final", "change_from_initial"):
        projected = []
        for item in (coarse, fine):
            density = (item[field] if field != "change_from_initial" else
                       [a - b for a, b in zip(item["final"], item["initial"])])
            positions = {z: i for i, z in enumerate(item["edges"])}
            groups = []
            for left, right in zip(common, common[1:]):
                groups.append([density[i] * (item["edges"][i+1] - item["edges"][i])
                               for i in range(positions[left], positions[right])])
            projected.append(groups)
        a_groups, b_groups = projected
        a_columns = [decimal_sum_float_terms(group) for group in a_groups]
        b_columns = [decimal_sum_float_terms(group) for group in b_groups]
        signed = [decimal_sum_float_terms(a + [-v for v in b]) for a, b in zip(a_groups, b_groups)]
        net = decimal_sum_float_terms(signed)
        l1 = decimal_sum_float_terms([abs(v) for v in signed])
        expected = {"coarse_cell_columns_m2": a_columns, "fine_cell_columns_m2": b_columns,
                    "signed_coarse_minus_fine_m2": signed, "net_signed_difference_m2": net,
                    "absolute_net_difference_m2": abs(net), "l1_cell_difference_m2": l1,
                    "cancellation_ratio_l1_over_abs_net": l1 / abs(net) if net else None,
                    "retained_fraction_abs_net_over_l1": abs(net) / l1 if l1 else None}
        require(set(reported[field]) == set(expected), "Ozone budget field inventory differs")
        for key, values in expected.items():
            actual = reported[field][key]
            if values is None:
                require(actual is None, "Zero-denominator ozone diagnostic mislabeled")
            elif isinstance(values, list):
                require(len(actual) == len(values), "Ozone cell array shape differs")
                for index, (x, y) in enumerate(zip(actual, values)):
                    derived_close(x, y, f"{label}.{field}.{key}[{index}]")
            else:
                derived_close(actual, values, f"{label}.{field}.{key}")
        output[field] = expected
    return output


def audit(directory):
    directory = Path(directory).absolute()
    inputs = Inputs()
    inputs.read(ROOT, Path(__file__).relative_to(ROOT).as_posix(), "implementation")
    plan = inputs.json(directory, "plan.json", "campaign")
    report = inputs.json(directory, "report.json", "campaign")
    require(plan["schema"] == report["schema"] == "keum.atmosphere-time-height.v1", "Unexpected campaign schema")
    require(plan["plan_sha256"] == canonical({k: v for k, v in plan.items() if k != "plan_sha256"}), "Frozen plan digest differs")
    require(report["plan_sha256"] == plan["plan_sha256"] and report["status"] == "completed"
            and report["report_sha256"] == canonical({k: v for k, v in report.items() if k != "report_sha256"}),
            "Stored report identity differs")
    policy = plan["policy"]["original_conditional_policy"]
    require(policy == EXPECTED_POLICY, "Original scientific thresholds changed")
    require((report["new_coupled_runs"], report["reused_coupled_runs"], report["total_parameter_points"]) == (6, 6, 12)
            and len(plan["tasks"]) == 12 and len(plan["new_tasks"]) == len(plan["reused_inputs"]) == 6,
            "Campaign inventory differs")
    require(set(plan["new_tasks"]).isdisjoint(plan["reused_inputs"])
            and set(plan["new_tasks"]) | set(plan["reused_inputs"]) == set(plan["tasks"]),
            "New and reused task inventories do not partition the campaign")
    require(report["runtime"] == plan["runtime"], "Report runtime differs from frozen runtime")
    for key in ("historical_results_replaced", "archived_code_executed", "full_multidimensional_convergence_established",
                "asymptotic_convergence_established", "observational_validation", "rigorous_error_bound"):
        require(report[key] is False, "Scientific scope was overstated: " + key)
    binding = plan["source_binding"]
    require(binding["sha256"] == canonical(binding["files_sha256"])
            and report["source_binding_sha256"] == binding["sha256"], "Physics manifest identity differs")
    for path, digest in binding["files_sha256"].items():
        require(sha(inputs.read(ROOT, path, "implementation")) == digest, "Physics bytes changed: " + path)
    for path, digest in plan["analysis_sources"].items():
        require(sha(inputs.read(ROOT, path, "implementation")) == digest, "Executed analysis differs from current bytes")
        require(sha(inputs.read(directory / "executed-analysis-sources", path, "executed-analysis")) == digest,
                "Archived analysis bytes changed")
    archive = directory / "executed-analysis-sources"
    require(not any(p.is_symlink() for p in archive.rglob("*"))
            and {p.relative_to(archive).as_posix() for p in archive.rglob("*") if p.is_file()} == set(plan["analysis_sources"]),
            "Archived analysis source inventory differs")
    safe_path(ROOT, plan["previous_evidence_relative_path"] + "/plan.json")
    previous = ROOT / plan["previous_evidence_relative_path"]
    for path, digest in plan["previous_input_sha256"].items():
        require(sha(inputs.read(previous, path, "previous")) == digest, "Previous evidence bytes changed")
    previous_plan = inputs.json(previous, "plan.json", "previous")
    require(previous_plan["plan_sha256"] == canonical({k: v for k, v in previous_plan.items() if k != "plan_sha256"}),
            "Previous plan digest differs")
    previous_audit_raw = inputs.read(directory, "previous-verification.json", "campaign")
    require(sha(previous_audit_raw) == plan["previous_audit_sha256"], "Previous audit bytes changed")
    previous_audit = strict_json(previous_audit_raw)
    require(previous_audit["verification_sha256"] == plan["previous_verification_sha256"]
            and previous_audit["verification_sha256"] == canonical({k: v for k, v in previous_audit.items() if k != "verification_sha256"})
            and previous_audit["execution_plan_sha256"] == previous_plan["plan_sha256"]
            and previous_audit["verification_passed"] is True and previous_audit["new_solver_calls"] == 0
            and previous_audit["archived_code_executed"] is False, "Previous audit identity differs")
    require(all(previous_audit["input_files_sha256"].get("followup/" + path) == digest
                for path, digest in plan["previous_input_sha256"].items()), "Previous audit manifest differs")
    metrics, fields, decimal_checks, origins, point_names = {}, {}, {}, {}, {}
    for name, parameters in plan["tasks"].items():
        require(plan["task_sha256"][name] == canonical(parameters), "Task parameter hash differs")
        result, receipt, origin = load_result(inputs, directory, plan, previous, previous_plan, name)
        metrics[name], fields[name], decimal_checks[name] = raw_metrics(result)
        origins[name] = origin
        provenance = report["receipt_provenance"][name]
        require(provenance["origin"] == origin, "Reported result origin differs")
        if origin == "verified_previous_execution":
            require(provenance["provenance"] == plan["reused_inputs"][name], "Reported reused provenance differs")
        else:
            require(provenance == {key: receipt[key] for key in (
                "origin", "compressed_sha256", "compressed_bytes", "result_sha256", "result_bytes", "parts")},
                "Reported new result provenance differs")
        for metric in METRICS:
            require(metrics[name][metric] == report["summaries"][name]["metrics"][metric]
                    == receipt["summary"]["metrics"][metric], "Raw functional differs from stored summary: " + name + "/" + metric)
        require(len(fields[name]["edges"]) - 1 == 19 * parameters["vertical_refinement"]
                and len(result["grid"]["wavelengths_nm"]) == 1201, "Declared experiment grid size differs")
        point = (parameters["vertical_refinement"], parameters["coupling_step_s"])
        require(point not in point_names, "Repeated parameter point")
        point_names[point] = name
        del result
    expected_points = {(r, dt) for r in (1, 2) for dt in (5, 2.5)} | {(r, dt) for r in (4, 8) for dt in (20, 10, 5, 2.5)}
    require(set(point_names) == expected_points, "Unexpected time-height parameter matrix")
    independent_sequences = {}
    for kind, selection in (("height_analysis", (("dt5", [(r, 5) for r in (1, 2, 4, 8)]),
                                                ("dt2.5", [(r, 2.5) for r in (1, 2, 4, 8)]))),
                            ("temporal_analysis", (("r4", [(4, dt) for dt in (20, 10, 5, 2.5)]),
                                                   ("r8", [(8, dt) for dt in (20, 10, 5, 2.5)])))):
        independent_sequences[kind] = {}
        for label, points in selection:
            rows = {}
            for metric in METRICS:
                values = [metrics[point_names[point]][metric] for point in points]
                rows[metric] = check_sequence(values, report[kind][label][metric], policy, kind + "/" + label + "/" + metric)
            independent_sequences[kind][label] = rows
            flag_name = ("conditional_height_gate_passed_by_dt" if kind == "height_analysis" else
                         "conditional_temporal_gate_passed_by_grid")
            require(report[flag_name][label] is all(report[kind][label][metric]["conditional_convergence_gate_passed"]
                                                  for metric in METRICS), "Reported aggregate gate differs")
    # Signed O3 interaction: independent Decimal sums of the four stored totals.
    interaction = report["signed_spatial_temporal_interaction"]["O3_column_m2"]
    differences = {}
    for dt in (20, 10, 5, 2.5):
        a, b = [metrics[point_names[(r, dt)]]["O3_column_m2"] for r in (4, 8)]
        differences[dt] = decimal_sum_float_terms([a, -b])
        require(interaction["signed_r4_minus_r8_by_step"][f"{dt:g}"] == differences[dt], "Signed O3 spatial gap differs")
    checks = [(20, 10, interaction["adjacent_time_refinements"][0]),
              (10, 5, interaction["adjacent_time_refinements"][1]),
              (5, 2.5, interaction["adjacent_time_refinements"][2]),
              (20, 2.5, interaction["full_dt20_to2p5"])]
    independent_differential = []
    for coarse_dt, fine_dt, row in checks:
        a, b = [metrics[point_names[(r, coarse_dt)]]["O3_column_m2"] for r in (4, 8)]
        c, d = [metrics[point_names[(r, fine_dt)]]["O3_column_m2"] for r in (4, 8)]
        shift_a, shift_b = decimal_sum_float_terms([c, -a]), decimal_sum_float_terms([d, -b])
        delta = decimal_sum_float_terms([differences[fine_dt], -differences[coarse_dt]])
        shift_difference = decimal_sum_float_terms([shift_a, -shift_b])
        expected = {"signed_gap_at_coarse_dt": differences[coarse_dt], "signed_gap_at_fine_dt": differences[fine_dt],
                    "coarse_grid_temporal_change": shift_a, "fine_grid_temporal_change": shift_b,
                    "difference_of_differences": delta, "grid_shift_difference": shift_difference,
                    "absolute_differential_change": abs(delta),
                    "compensated_four_value_difference": decimal_sum_float_terms([c, -d, -a, b]),
                    "floating_point_identity_residual": decimal_sum_float_terms([delta, -shift_difference])}
        for key, value in expected.items():
            derived_close(row[key], value, "O3 temporal interaction/" + key)
        independent_differential.append({"coarse_dt_s": coarse_dt, "fine_dt_s": fine_dt, **expected})
    common = fields[point_names[(1, 2.5)]]["edges"]
    independent_cells = {}
    for dt in (5, 2.5):
        key = f"dt{dt:g}"
        independent_cells[key] = {}
        for a, b in ((1, 2), (2, 4), (4, 8)):
            pair = f"r{a}_minus_r{b}"
            independent_cells[key][pair] = ozone_cell_check(fields[point_names[(a, dt)]],
                fields[point_names[(b, dt)]], common, report["common_grid_ozone_budgets"][key][pair], key + "/" + pair)
    inputs.unchanged()
    result = {"schema": SCHEMA, "status": "verified", "verification_passed": True,
        "plan_sha256": plan["plan_sha256"], "report_sha256": report["report_sha256"],
        "verified_new_results": 6, "verified_reused_results": 6, "verified_raw_metrics": len(metrics) * len(METRICS),
        "verified_parameter_sequences": 20, "result_origins": origins, "independent_metrics": metrics,
        "decimal_O3_checks": decimal_checks, "independent_order_checks": independent_sequences,
        "independent_O3_temporal_interaction": independent_differential, "independent_O3_common_cell_budgets": independent_cells,
        "input_files_sha256": {label: digest for label, (_, digest) in inputs.files.items()},
        "numerical_comparison_policy": "Raw fsum functionals exactly equal stored values. Independent logarithm/Decimal-derived quantities use at most max(256*binary64_epsilon*scale,8*ULP); scientific thresholds are unchanged.",
        "new_solver_calls": 0, "archived_code_executed": False, "scientific_passes_created": False,
        "full_multidimensional_convergence_established": False, "observational_validation": False,
        "rigorous_error_bound": False,
        "scope": "Independent arithmetic and provenance audit of completed stored results; no new model-validation or convergence claim."}
    result["verification_sha256"] = canonical(result)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--output", type=Path, help="Default: <directory>/validation/independent-audit.json; exclusive creation")
    args = parser.parse_args(argv)
    destination = args.output or args.directory / "validation/independent-audit.json"
    require(not destination.exists(), "Audit output already exists; choose a separate output")
    result = audit(args.directory)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({key: result[key] for key in ("status", "verified_new_results", "verified_reused_results",
                     "verified_raw_metrics", "verified_parameter_sequences", "verification_sha256")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
