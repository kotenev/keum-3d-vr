"""Package the executed v2 calculation without changing any source result bytes.

Existing output files must be identical. The historical archive and its plain
inputs/results are verified against their original manifest before packaging.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import sys
import zipfile

BUNDLE = Path(__file__).resolve().parent
BASE = BUNDLE.parent
ROOT = BUNDLE.parents[2]
sys.path.insert(0, str(ROOT))
from labs.concave.advanced.coupled import source_binding
from research_tools.atmosphere_surfrad import compare_par, parse_surfrad


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def write_new_or_identical(path, raw):
    if path.exists():
        if path.read_bytes() != raw:
            raise RuntimeError(f"refusing to alter existing archive or result: {path.name}")
    else:
        with path.open("xb") as handle:
            handle.write(raw)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calculation", type=Path, required=True)
    args = parser.parse_args(argv)
    result_dir = args.calculation.resolve()
    if not result_dir.is_relative_to(ROOT/"build"):
        raise ValueError("results must originate from build/")
    replan = json.loads((BUNDLE/"recalculation-plan.json").read_bytes())
    before = source_binding()
    if before != replan["expected_source_binding"]:
        raise ValueError("source identity changed between planned execution and packaging")
    historical_manifest = json.loads((BASE/"calculation-manifest.json").read_bytes())
    old_archive_raw = (BASE/"calculation.zip").read_bytes()
    if sha(old_archive_raw) != historical_manifest["archive"]["sha256"]:
        raise ValueError("historical archive changed")
    with zipfile.ZipFile(io.BytesIO(old_archive_raw)) as archive:
        if archive.testzip() is not None:
            raise ValueError("historical archive CRC failure")
        for item in historical_manifest["members"]:
            raw = archive.read(item["path"])
            if sha(raw) != item["sha256"] or len(raw) != item["bytes"]:
                raise ValueError("historical archive member changed")
            plain = BASE/item["path"]
            if plain.exists() and plain.read_bytes() != raw:
                raise ValueError("historical plain input, result or log changed")
    execution = json.loads((result_dir/"execution.json").read_bytes())
    snapshot = json.loads((result_dir/"snapshot.json").read_bytes())
    comparison = json.loads((result_dir/"comparison.json").read_bytes())
    physical = json.loads((result_dir/"physical-equivalence.json").read_bytes())
    plan = json.loads((BUNDLE/"plan.json").read_bytes())
    raw = (BASE/"noaa-surfrad/bon20173.dat").read_bytes()
    daily = parse_surfrad(raw, source_uri=plan["source"]["uri"],
                          expected_sha256=plan["source"]["sha256"])
    if compare_par(daily, snapshot, plan) != comparison:
        raise ValueError("PAR comparison differs from replay of the saved inputs")
    if (execution["status"] != "completed" or
            snapshot["source_binding"] != before or
            execution["source_binding_before"] != before or
            execution["source_binding_after"] != before):
        raise ValueError("completed calculation source checks did not pass")
    members = {}
    for name in ("snapshot.json", "comparison.json", "execution-start.json", "execution.json", "physical-equivalence.json"):
        members[name] = (result_dir/name).read_bytes()
    for name in ("snapshot.stdout.log", "snapshot.stderr.log"):
        members[name] = (result_dir.parent/name).read_bytes()
    for name in ("plan.json", "parameters.json", "selected-observation.json", "recalculation-plan.json",
                 "run_snapshot.py", "compare_physics.py", "package_results.py"):
        members[name] = (BUNDLE/name).read_bytes()
    for name in ("noaa-surfrad/bon20173.dat", "noaa-surfrad/README_SURFRAD.txt"):
        members[name] = (BASE/name).read_bytes()
    for name in ("selection.json", "plan.json", "comparison.json", "calculation-manifest.json"):
        members["historical/"+name] = (BASE/name).read_bytes()
    archive_buffer = io.BytesIO()
    with zipfile.ZipFile(archive_buffer, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, raw in sorted(members.items()):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, raw, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    archive_raw = archive_buffer.getvalue()
    with zipfile.ZipFile(io.BytesIO(archive_raw)) as archive:
        if archive.testzip() is not None:
            raise ValueError("new archive CRC failure")
        for name, raw in members.items():
            if archive.read(name) != raw:
                raise ValueError(f"new archive member does not recover source bytes: {name}")
    after = source_binding()
    if before != after:
        raise ValueError("source identity changed during packaging")
    write_new_or_identical(BUNDLE/"calculation.zip", archive_raw)
    for name in ("comparison.json", "execution.json", "physical-equivalence.json", "snapshot.stdout.log", "snapshot.stderr.log"):
        write_new_or_identical(BUNDLE/name, members[name])
    manifest = {
        "schema": "keum.surfrad-recalculation-archive.v1",
        "status": execution["status"],
        "source_binding_sha256": before["sha256"],
        "recalculation_plan_sha256": replan["recalculation_plan_sha256"],
        "plan_sha256": plan["plan_sha256"],
        "archive": {"path": "calculation.zip", "bytes": len(archive_raw), "sha256": sha(archive_raw)},
        "members": [{"path": name, "bytes": len(raw), "sha256": sha(raw)}
                    for name, raw in sorted(members.items())],
        "historical_archive": {"path": "../calculation.zip", "bytes": len(old_archive_raw), "sha256": sha(old_archive_raw)},
        "verification": {
            "zip_crc_passed": True, "every_member_recovered_byte_for_byte": True,
            "comparison_recomputed_from_archived_inputs": True,
            "source_binding_before_after_run_and_packaging_matches_plan": True,
            "historical_archive_members_and_plain_inputs_results_logs_unchanged": True,
            "old_result_retagged": False,
        },
        "physical_equivalence": {
            "excluded_JSON_pointers": physical["excluded_JSON_pointers"],
            "all_remaining_content_exactly_equal": physical["all_remaining_content_exactly_equal"],
            "compared_scalar_count": physical["compared_scalar_count"],
            "unexpected_difference_count": physical["unexpected_difference_count"],
            "old_normalized_canonical_sha256": physical["old_normalized_canonical_sha256"],
            "new_normalized_canonical_sha256": physical["new_normalized_canonical_sha256"],
        },
        "observation_comparison": comparison["comparison"],
        "observational_validation": comparison["observational_validation"],
        "scientific_gate_passed": comparison["scientific_gate_passed"],
        "wall_seconds": execution["wall_seconds"],
    }
    write_new_or_identical(BUNDLE/"calculation-manifest.json",
                           (json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False)+"\n").encode())
    print(json.dumps({"archive": manifest["archive"], "physical_equivalence": manifest["physical_equivalence"],
                      "observation_comparison": manifest["observation_comparison"]}, indent=2))


if __name__ == "__main__":
    main()
