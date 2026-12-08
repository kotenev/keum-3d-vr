"""Compare the historical and newly executed snapshots under a frozen contract.

Only the two predeclared JSON pointers are excluded. No numerical tolerance,
retagging, correction, field insertion or source/result mutation occurs.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
import zipfile

BUNDLE = Path(__file__).resolve().parent
EXCLUDED = ["/source_binding", "/diagnostics/elapsed_wall_s"]


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode()


def escape(key):
    return str(key).replace("~", "~0").replace("/", "~1")


def summary(value):
    if isinstance(value, (dict, list)):
        return {"type": type(value).__name__, "length": len(value),
                "canonical_sha256": sha(canonical(value))}
    return value


def differences(old, new, path=""):
    if type(old) is not type(new):
        return [{"path": path, "kind": "type_changed", "old": summary(old), "new": summary(new)}]
    if isinstance(old, dict):
        result = []
        for key in sorted(old.keys() | new.keys()):
            child = path+"/"+escape(key)
            if key not in old:
                result.append({"path": child, "kind": "added", "new": summary(new[key])})
            elif key not in new:
                result.append({"path": child, "kind": "removed", "old": summary(old[key])})
            else:
                result.extend(differences(old[key], new[key], child))
        return result
    if isinstance(old, list):
        if len(old) != len(new):
            return [{"path": path, "kind": "array_length_changed", "old": summary(old), "new": summary(new)}]
        result = []
        for index, (a, b) in enumerate(zip(old, new)):
            result.extend(differences(a, b, path+"/"+str(index)))
        return result
    if old != new:
        return [{"path": path, "kind": "value_changed", "old": old, "new": new}]
    return []


def remove_declared_fields(value):
    normalized = copy.deepcopy(value)
    del normalized["source_binding"]
    del normalized["diagnostics"]["elapsed_wall_s"]
    return normalized


def scalar_count(value):
    if isinstance(value, dict):
        return sum(scalar_count(v) for v in value.values())
    if isinstance(value, list):
        return sum(scalar_count(v) for v in value)
    return 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--new-snapshot", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    plan_raw = (BUNDLE/"recalculation-plan.json").read_bytes()
    plan = json.loads(plan_raw)
    if plan["recalculation_plan_sha256"] != sha(canonical({
        k: v for k, v in plan.items() if k != "recalculation_plan_sha256"
    })):
        raise ValueError("recalculation plan hash mismatch")
    if plan["comparison_contract"]["excluded_JSON_pointers"] != EXCLUDED:
        raise ValueError("comparison exclusions differ from the fixed contract")
    archive_path = BUNDLE/plan["original_result"]["archive_relative_path"]
    archive_raw = archive_path.read_bytes()
    if sha(archive_raw) != plan["original_result"]["archive_sha256"]:
        raise ValueError("historical archive bytes changed")
    with zipfile.ZipFile(archive_path) as archive:
        if archive.testzip() is not None:
            raise ValueError("historical archive CRC failure")
        old_raw = archive.read(plan["original_result"]["snapshot_member"])
    if sha(old_raw) != plan["original_result"]["snapshot_sha256"]:
        raise ValueError("historical snapshot bytes changed")
    new_raw = args.new_snapshot.read_bytes()
    old, new = json.loads(old_raw), json.loads(new_raw)
    if new["source_binding"] != plan["expected_source_binding"]:
        raise ValueError("new snapshot source identity differs from its pre-execution plan")
    if old["source_binding"]["sha256"] != plan["original_result"]["source_binding_sha256"]:
        raise ValueError("historical snapshot source identity differs from the preserved original")
    normalized_old, normalized_new = map(remove_declared_fields, (old, new))
    unexpected = differences(normalized_old, normalized_new)
    all_changes = differences(old, new)
    before_sha, after_sha = sha(canonical(normalized_old)), sha(canonical(normalized_new))
    equal = not unexpected and before_sha == after_sha
    report = {
        "schema": "keum.surfrad-snapshot-physical-equivalence.v1",
        "recalculation_plan_sha256": plan["recalculation_plan_sha256"],
        "recalculation_plan_file_sha256": sha(plan_raw),
        "old_snapshot_file_sha256": sha(old_raw),
        "new_snapshot_file_sha256": sha(new_raw),
        "old_source_binding_sha256": old["source_binding"]["sha256"],
        "new_source_binding_sha256": new["source_binding"]["sha256"],
        "excluded_JSON_pointers": EXCLUDED,
        "exclusion_reasons": plan["comparison_contract"]["exclusion_reasons"],
        "comparison_mode": "exact_canonical_JSON_and_recursive_type_value_equality",
        "floating_point_tolerance": 0,
        "old_normalized_canonical_sha256": before_sha,
        "new_normalized_canonical_sha256": after_sha,
        "compared_scalar_count": scalar_count(normalized_old),
        "all_remaining_content_exactly_equal": equal,
        "all_changed_JSON_values": all_changes,
        "unexpected_difference_count": len(unexpected),
        "unexpected_differences": unexpected,
        "original_snapshot_and_archive_bytes_unchanged": True,
        "old_result_retagged": False,
        "original_parameters_match_new": old["parameters"] == new["parameters"],
        "runtime_versions_compared_without_exclusion": True,
        "observational_validation": False,
    }
    encoded = (json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)+"\n").encode()
    if args.output.exists():
        if args.output.read_bytes() != encoded:
            raise ValueError("refusing to alter an existing equivalence report")
    else:
        with args.output.open("xb") as handle:
            handle.write(encoded)
    print(json.dumps({
        "all_remaining_content_exactly_equal": equal,
        "compared_scalar_count": report["compared_scalar_count"],
        "unexpected_difference_count": len(unexpected),
        "normalized_canonical_sha256": before_sha if equal else None,
        "excluded_JSON_pointers": EXCLUDED,
    }, indent=2))
    return 0 if equal else 1


if __name__ == "__main__":
    raise SystemExit(main())
