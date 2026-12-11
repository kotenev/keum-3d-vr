"""Standard-library audit of completed original/batched ozone calculation bytes.

No numerical solver, campaign implementation or NumPy is imported. This checks
the archived pilot even after a later backend revision has been introduced.
It is a separate implementation of the comparison, not a physical validation.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORIGINAL = "data/atmosphere_followup_2026-12-11/ode-height-extension"
ORIGINAL_TASK = "r1_dt2p5_rtol1e8"
RTOL = 3e-10


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_backend_sources(execution_backend, sources):
    """Bind named backend revisions to their actually executed archived files."""
    name = execution_backend["name"]
    if name in ("batched_scalar_discrete_ordinates.v1",
                "batched_scalar_discrete_ordinates.v2_cached_geometry_and_phase"):
        path = "research_tools/atmosphere_batched_radiation.py"
    elif name == "grouped_spectral_paths.v1":
        path = "research_tools/atmosphere_grouped_radiation.py"
        require(execution_backend["batched_kernel_sha256"] ==
                sources["research_tools/atmosphere_batched_radiation.py"],
                "grouped backend's batched kernel differs from archived source")
    else:
        raise ValueError("unrecognized execution backend revision: " + name)
    require(execution_backend["source_sha256"] == sources[path],
            "executed backend differs from archived source")
    require(execution_backend["physical_algorithm_changed"] is False and
            execution_backend["independent_physical_validation"] is False,
            "execution backend scope flags differ")
    return path


def load_old(directory):
    receipt_raw = (directory / "receipts" / (ORIGINAL_TASK + ".json")).read_bytes()
    receipt = json.loads(receipt_raw)
    parts = []
    for row in receipt["parts"]:
        path = (directory / row["path"]).resolve()
        require(path.is_relative_to(directory.resolve()), "external original part path")
        raw = path.read_bytes()
        require(sha(raw) == row["sha256"] and len(raw) == row["bytes"], "original archive part changed")
        parts.append(raw)
    packed = b"".join(parts)
    require(sha(packed) == receipt["compressed_sha256"], "original compressed hash changed")
    raw = gzip.decompress(packed)
    require(sha(raw) == receipt["result_sha256"], "original decoded hash changed")
    return json.loads(raw), {"receipt_sha256": sha(receipt_raw), "result_sha256": sha(raw)}


def load_fresh(directory):
    plan_raw = (directory / "plan.json").read_bytes()
    plan = json.loads(plan_raw)
    encoded = json.dumps({k: v for k, v in plan.items() if k != "plan_sha256"},
                         sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()
    require(sha(encoded) == plan["plan_sha256"], "pilot plan digest changed")
    for name, digest in plan["sources_sha256"].items():
        require(sha((directory / "executed-sources" / name).read_bytes()) == digest,
                "archived pilot implementation changed")
    receipt_raw = (directory / "receipts/r1_backend-equivalence.json").read_bytes()
    receipt = json.loads(receipt_raw)
    require(receipt["plan_sha256"] == plan["plan_sha256"], "fresh receipt plan changed")
    path = (directory / receipt["result_path"]).resolve()
    require(path.is_relative_to(directory.resolve()), "external new result path")
    packed = path.read_bytes()
    require(sha(packed) == receipt["compressed_sha256"], "fresh compressed hash changed")
    raw = gzip.decompress(packed)
    require(sha(raw) == receipt["result_sha256"], "fresh decoded hash changed")
    result = json.loads(raw)
    require(result["parameters"] == receipt["parameters"] == plan["tasks"]["r1_backend-equivalence"]["parameters"],
            "fresh parameter binding changed")
    validate_backend_sources(result["execution_backend"], plan["sources_sha256"])
    require(result["source_binding"] == plan["physical_sources"], "physical source binding changed")
    return result, {"plan_sha256": plan["plan_sha256"], "plan_file_sha256": sha(plan_raw),
                    "receipt_sha256": sha(receipt_raw), "result_sha256": sha(raw),
                    "backend_source_sha256": result["execution_backend"]["source_sha256"]}


def pairs(left, right, path=()):
    if isinstance(left, list):
        require(isinstance(right, list) and len(left) == len(right), "array shape changed")
        for i, (a, b) in enumerate(zip(left, right)):
            yield from pairs(a, b, path + (i,))
    else:
        require(not isinstance(left, bool) and not isinstance(right, bool) and
                isinstance(left, (int, float)) and isinstance(right, (int, float)) and
                math.isfinite(left) and math.isfinite(right), "nonfinite or nonnumeric field")
        yield path, float(left), float(right)


def compare(left, right, atol):
    maximum, maximum_scaled, location, count, peak = 0., 0., [], 0, 0.
    for path, a, b in pairs(left, right):
        difference = abs(a - b)
        scale = atol + RTOL * max(abs(a), abs(b))
        scaled = difference / scale if scale else (0. if difference == 0 else math.inf)
        count += 1
        peak = max(peak, abs(a), abs(b))
        maximum = max(maximum, difference)
        if scaled > maximum_scaled:
            maximum_scaled, location = scaled, list(path)
    return {"compared_values": count, "absolute_tolerance": atol, "relative_tolerance": RTOL,
            "maximum_absolute_difference": maximum, "maximum_scaled_difference": maximum_scaled,
            "maximum_absolute_difference_over_field_peak": maximum / peak if peak else 0.,
            "worst_scaled_difference_index": location, "passed": maximum_scaled <= 1}


def metrics(result):
    edges = result["grid"]["z_edges_m"]
    waves = result["grid"]["wavelengths_nm"]
    dz = [b - a for a, b in zip(edges, edges[1:])]
    def integral(values):
        return math.fsum((b - a) * (x + y) / 2 for a, b, x, y in zip(waves, waves[1:], values, values[1:]))
    def column(species):
        return math.fsum(n * width for n, width in zip(result["concentrations_m3"][species], dz))
    red = next(item for item in result["emission_lines"] if item["name"] == "A_6300")
    return {"surface_direct_W_m2": integral(result["radiation"]["direct_down_flux_W_m2_nm"][0]),
            "surface_diffuse_W_m2": integral(result["radiation"]["diffuse_down_flux_W_m2_nm"][0]),
            "O3_column_m2": column("O3"), "O1D_column_m2": column("O1D"),
            "red_6300_R": math.fsum(v * width for v, width in zip(red["photons_m3_s"], dz)) / 1e10}


def audit(directory):
    directory = Path(directory)
    old, old_provenance = load_old(ROOT / ORIGINAL)
    fresh, new_provenance = load_fresh(directory)
    require(old["parameters"] == fresh["parameters"], "physical or numerical parameters differ")
    require(old["grid"] == fresh["grid"], "grids differ")
    require(old["source_binding"] == fresh["source_binding"], "core physical source binding differs")
    require(old["initial_concentrations_m3"] == fresh["initial_concentrations_m3"], "initial fields differ")
    fields = {}
    for species, values in old["concentrations_m3"].items():
        fields["concentrations_m3/" + species] = compare(values, fresh["concentrations_m3"][species], .1)
    for key, values in old["radiation"].items():
        if isinstance(values, list):
            fields["radiation/" + key] = compare(values, fresh["radiation"][key], 1e-12)
    for key, values in old["photolysis_rates_s1"].items():
        fields["photolysis_rates_s1/" + key] = compare(values, fresh["photolysis_rates_s1"][key], 1e-15)
    require([x["name"] for x in old["emission_lines"]] == [x["name"] for x in fresh["emission_lines"]],
            "emission-line identities differ")
    for original, current in zip(old["emission_lines"], fresh["emission_lines"]):
        for key in ("photons_m3_s", "power_W_m3", "W_m3"):
            if key in original:
                fields["emission_lines/" + original["name"] + "/" + key] = compare(original[key], current[key], 1e-12)
    old_metrics, new_metrics = metrics(old), metrics(fresh)
    metric_differences = {key: {"old": value, "fresh": new_metrics[key],
                              "relative_difference": (new_metrics[key] - value) / value if value else None}
                          for key, value in old_metrics.items()}
    return {"schema": "keum.independent-ozone-backend-audit.v3", "audit_source_sha256": sha(Path(__file__).read_bytes()),
            "original_provenance": old_provenance, "fresh_provenance": new_provenance,
            "source_binding_equal": True, "parameters_equal": True, "grids_equal": True, "initial_fields_equal": True,
            "field_comparisons": fields, "independently_integrated_metrics": metric_differences,
            "all_compared_fields_passed": all(row["passed"] for row in fields.values()),
            "numeric_values_compared": sum(row["compared_values"] for row in fields.values()),
            "new_solver_calls": 0, "numpy_scipy_or_solver_imports": False,
            "executed_backend": fresh["execution_backend"]["name"],
            "scope": {"reference": "Completed original v2.2 r1 calculation",
                      "compared_backend": fresh["execution_backend"]["name"],
                      "layers": len(fresh["grid"]["z_edges_m"]) - 1,
                      "spectral_nodes": len(fresh["grid"]["wavelengths_nm"]),
                      "interpretation": "Only the executed backend revision whose exact source digest is bound in fresh_provenance is covered; no unexecuted or later revision is certified"},
            "observational_validation": False, "full_fine_grid_backend_equivalence_established": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    report = audit(args.directory)
    if args.output:
        raw = (json.dumps(report, indent=2, allow_nan=False) + "\n").encode()
        if args.output.exists():
            require(args.output.read_bytes() == raw, "existing audit differs")
        else:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("xb") as stream:
                stream.write(raw)
    print(json.dumps({key: report[key] for key in ("all_compared_fields_passed", "numeric_values_compared", "independently_integrated_metrics")}, indent=2))


if __name__ == "__main__":
    main()
