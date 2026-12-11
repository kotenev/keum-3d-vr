"""Summarize already saved diagnostics; no numerical or physical replay."""
from __future__ import annotations

from collections import defaultdict
import hashlib
import json
from pathlib import Path
import struct

HERE = Path(__file__).resolve().parent
ARRAYS = ("edges", "background", "initial", "expected", "weights", "primitive_at_edges", "final")


def binary_hash(values):
    return hashlib.sha256(struct.pack("<" + str(len(values)) + "d", *values)).hexdigest()


def main():
    comparisons = json.loads((HERE / "comparisons.json").read_bytes())["variants"]
    baseline = json.loads((HERE / "default-blas-default.json").read_bytes())
    hashes = {}
    rows = []
    all_numeric_paths = set()
    for comparison in comparisons:
        name = comparison["name"]
        data = json.loads((HERE / (name + ".json")).read_bytes())
        hashes[name] = {case: {key: binary_hash(values[key]) for key in ARRAYS}
                        for case, values in data["stratified_components"].items()}
        groups = defaultdict(list)
        for item in comparison["stratified_component_differences_from_default"]:
            groups[item["path"].split("[")[0]].append(item)
        numeric = [item for item in comparison["report_differences_from_archive"]
                   if "absolute_difference" in item]
        all_numeric_paths.update(item["path"] for item in numeric)
        rows.append({"name": name, "environment": data["environment"],
                     "report_numeric_difference_count": len(numeric),
                     "stratified_rms": comparison["stratified_continuum_errors"],
                     "component_difference_groups": {
                         key: {"count": len(items),
                               "maximum_absolute_difference": max(item["absolute_difference"] for item in items),
                               "maximum_ulps_at_larger_magnitude": max(item["ulps_at_larger_magnitude"] for item in items)}
                         for key, items in groups.items()},
                     "checks_unchanged": data["recomputed_report"]["checks"] == baseline["recomputed_report"]["checks"],
                     "coarse_order_passed": data["recomputed_report"]["coarse_advection_order_check"]["passed"],
                     "negative_scientific_flags": {key: data["recomputed_report"][key] for key in (
                         "full_atmosphere_convergence_established", "observational_validation", "external_radiative_transport_validation")},
                     "archive_hashes_unchanged": data["archive_file_sha256"] == baseline["archive_file_sha256"],
                     "source_hashes_unchanged": data["source_file_sha256"] == baseline["source_file_sha256"],
                     "production_solver_calls": data["production_solver_calls"]})
    summary = {"schema": "keum.transport-numpy-dispatch-summary.v1", "diagnostic_only": True,
               "archive_modified": False, "source_modified": False, "production_solver_calls": 0,
               "array_binary_encoding": "little-endian IEEE754 binary64, shape/order preserved in corresponding per-variant JSON",
               "all_differing_numeric_report_paths": sorted(all_numeric_paths),
               "normalization_all_variants": 1e13,
               "frozen_source_sha256": baseline["source_file_sha256"],
               "archive_manifest_file_sha256": baseline["manifest_file_sha256"],
               "variants": rows}
    (HERE / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    (HERE / "binary-reference-hashes.json").write_text(json.dumps(hashes, indent=2) + "\n")
    print(json.dumps({"variants": len(rows), "all_checks_unchanged": all(row["checks_unchanged"] for row in rows),
                      "all_archive_hashes_unchanged": all(row["archive_hashes_unchanged"] for row in rows),
                      "numeric_report_paths": len(all_numeric_paths),
                      "all_edges_and_weights_invariant": all(hashes[name][case][key] == hashes["default-blas-default"][case][key]
                          for name in hashes for case in hashes[name] for key in ("edges", "weights")),
                      "production_solver_calls": 0}, indent=2))


if __name__ == "__main__":
    main()
