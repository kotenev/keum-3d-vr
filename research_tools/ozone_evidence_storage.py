"""Publish each ozone payload once and restore every provenance-bound location.

Large canonical results are split losslessly using large_evidence. One immutable
index binds the parts to both the canonical result and its completed recovery
attempt. Small payloads remain ordinary files. Packing never removes evidence;
restoration refuses changed existing bytes, unsafe paths and changed provenance.
Only the standard library is used; neither operation runs the physical solver.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re

from . import independent_ozone_recovery_audit as recovery
from . import large_evidence as parts


SCHEMA = "keum.ozone-evidence-storage.v1"
INDEX_NAME = "storage/payload-index.json"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def encoded(value):
    return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False,
                       allow_nan=False) + "\n").encode("utf-8")


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def checked_digest(value):
    require(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value),
            "Invalid SHA-256 digest")
    return value


def directory_path(directory):
    directory = Path(directory).absolute()
    require(directory.is_dir() and not any(p.is_symlink() for p in (directory, *directory.parents)),
            "Campaign directory is missing or contains a symlink")
    return directory


def local(directory, relative, *, existing=False):
    require(isinstance(relative, str) and relative and "\\" not in relative
            and ":" not in relative and not any(ord(c) < 32 for c in relative),
            "Unsafe campaign path")
    path = PurePosixPath(relative)
    require(not path.is_absolute() and path.as_posix() == relative
            and all(name not in ("", ".", "..") for name in path.parts),
            "Unsafe campaign path")
    return parts.safe_filesystem_path(directory / Path(*path.parts), existing=existing)


def read_object(directory, relative):
    value = parts.checked_json(local(directory, relative, existing=True).read_bytes())
    require(isinstance(value, dict), "Expected a JSON object: " + relative)
    return value


def inventory(directory):
    """Derive permitted payload paths from original receipts, without payload I/O."""
    plan = read_object(directory, "plan.json")
    canonical = json.dumps({k: v for k, v in plan.items() if k != "plan_sha256"},
                           sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                           allow_nan=False).encode()
    require(hashlib.sha256(canonical).hexdigest() == plan.get("plan_sha256"),
            "Campaign plan digest differs")
    tasks = plan.get("tasks")
    require(isinstance(tasks, dict) and tasks, "Missing campaign tasks")
    provenance = {"plan.json": parts.sha256_file(local(directory, "plan.json", existing=True))}
    for relative, expected in plan["sources_sha256"].items():
        name = "executed-sources/" + relative
        provenance[name] = parts.sha256_file(local(directory, name, existing=True))
        require(provenance[name] == checked_digest(expected), "Frozen campaign source archive differs")
    expected_receipts = {name + ".json" for name in tasks}
    require({p.name for p in (directory / "receipts").glob("*.json")} == expected_receipts,
            "All declared task receipts are required; unexpected receipts are rejected")
    payloads = {}
    for name in sorted(tasks):
        require(re.fullmatch(r"[A-Za-z0-9_-]+", name), "Unsafe campaign task name")
        receipt_path = "receipts/" + name + ".json"
        receipt = read_object(directory, receipt_path)
        canonical_path = "results/" + name + ".json.gz"
        require(receipt.get("task") == name and receipt.get("plan_sha256") == plan["plan_sha256"]
                and receipt.get("parameters") == tasks[name]["parameters"]
                and receipt.get("source_unchanged_during_run") is True
                and receipt.get("result_path") == canonical_path,
                "Canonical receipt identity differs")
        provenance[receipt_path] = parts.sha256_file(local(directory, receipt_path, existing=True))
        payloads[name] = {"task": name, "canonical_path": canonical_path,
                          "compressed_sha256": checked_digest(receipt.get("compressed_sha256")),
                          "result_sha256": checked_digest(receipt.get("result_sha256")),
                          "destinations": [canonical_path]}
    completed = set()
    for metadata_path in sorted((directory / "attempts").glob("*/*/metadata.json")):
        attempt = metadata_path.parent.relative_to(directory).as_posix()
        metadata = read_object(directory, attempt + "/metadata.json")
        name = metadata.get("task")
        require(name in tasks and attempt == "attempts/" + name + "/" + metadata.get("attempt_id", ""),
                "Recovery attempt path identity differs")
        require(metadata.get("schema") == "keum.ozone-recovery-attempt.v1"
                and metadata.get("plan_sha256") == plan["plan_sha256"]
                and metadata.get("parameters") == tasks[name]["parameters"]
                and metadata.get("physical_sources") == plan["physical_sources"]
                and metadata.get("campaign_sources_sha256") == plan["sources_sha256"]
                and metadata.get("historical_progress_untouched") is True
                and metadata.get("restarts_original_initial_value_problem") is True
                and metadata.get("resumes_partial_physical_state") is False,
                "Recovery attempt binding differs")
        for path in sorted(metadata_path.parent.iterdir()):
            if path.name != "result.json.gz":
                relative = path.relative_to(directory).as_posix()
                provenance[relative] = parts.sha256_file(local(directory, relative, existing=True))
        runner = local(directory, attempt + "/runner.py")
        if runner.exists():
            require(parts.sha256_file(runner) == checked_digest(metadata.get("runner_sha256")),
                    "Archived recovery runner changed")
        outcome_path = local(directory, attempt + "/outcome.json")
        if not outcome_path.exists():
            continue
        outcome = read_object(directory, attempt + "/outcome.json")
        require(outcome.get("schema") == metadata["schema"] and outcome.get("task") == name
                and outcome.get("attempt_id") == metadata["attempt_id"]
                and outcome.get("status") in ("completed", "failed"),
                "Recovery outcome identity differs")
        if outcome["status"] != "completed":
            continue
        require(name not in completed and runner.is_file(), "Duplicate success or missing runner")
        completed.add(name)
        receipt_path = "receipts/" + name + ".json"
        staged_receipt = local(directory, attempt + "/completed-receipt.json", existing=True)
        require(staged_receipt.read_bytes() == local(directory, receipt_path, existing=True).read_bytes()
                and provenance[receipt_path] == outcome.get("published_receipt_sha256"),
                "Completed receipt differs")
        payload = payloads[name]
        require(outcome.get("compressed_sha256") == payload["compressed_sha256"]
                and outcome.get("result_sha256") == payload["result_sha256"],
                "Completed payload hashes differ")
        for key in ("compressed_bytes", "uncompressed_bytes"):
            require(type(outcome.get(key)) is int and outcome[key] > 0, "Invalid completed payload size")
            payload[key] = outcome[key]
        payload["destinations"].append(attempt + "/result.json.gz")
    required = {name for name, row in tasks.items() if row["role"] != "backend-equivalence"}
    require(required.issubset(completed), "Missing successful recovery receipts")
    require(not list((directory / "recovery-locks").glob("*.lock")), "Unresolved recovery execution locks remain")
    claimed = {name for row in payloads.values() for name in row["destinations"]}
    unclaimed = {p.relative_to(directory).as_posix()
                 for p in (directory / "attempts").glob("*/*/result.json.gz")} - claimed
    require(not unclaimed, "Uncompleted attempt payloads need separate preservation: " + ", ".join(sorted(unclaimed)))
    return plan, dict(sorted(provenance.items())), payloads


def verify_payload(path, row):
    require(parts.sha256_file(path) == row["compressed_sha256"], "Compressed payload hash differs")
    raw_hash, raw_size = recovery.unpacked_sha(path)
    require(raw_hash == row["result_sha256"], "Uncompressed payload hash differs")
    sizes = {"compressed_bytes": path.stat().st_size, "uncompressed_bytes": raw_size}
    for key, value in sizes.items():
        require(value > 0 and (key not in row or row[key] == value), "Payload byte count differs")
    return sizes


def pack(directory, *, part_bytes=parts.DEFAULT_PART_BYTES):
    directory = directory_path(directory)
    require(type(part_bytes) is int and 1 <= part_bytes <= parts.MAXIMUM_PART_BYTES, "Invalid part-size bound")
    plan, provenance, payloads = inventory(directory)
    audit = recovery.audit(directory)
    rows = []
    for name, expected in payloads.items():
        source = local(directory, expected["canonical_path"], existing=True)
        row = {**expected, **verify_payload(source, expected)}
        if row["compressed_bytes"] > part_bytes:
            manifest_name = "storage/" + name + "-parts.json"
            manifest_path = local(directory, manifest_name)
            parts.split_file(source, manifest_path, part_bytes)
            row["storage"] = {"kind": "parts", "manifest_path": manifest_name,
                              "manifest_sha256": parts.sha256_file(manifest_path)}
        else:
            row["storage"] = {"kind": "inline"}
        rows.append(row)
    require(inventory(directory) == (plan, provenance, payloads)
            and recovery.audit(directory) == audit, "Campaign evidence changed during packing")
    index = {"schema": SCHEMA, "campaign_plan_sha256": plan["plan_sha256"],
             "part_bytes": part_bytes, "packer_source_sha256": parts.sha256_file(Path(__file__)),
             "provenance_files_sha256": provenance, "payloads": rows,
             "independent_recovery_audit_sha256": digest(audit),
             "original_bytes_changed": False, "solver_calls": 0}
    index["index_sha256"] = digest(index)
    parts.preserve_bytes(local(directory, INDEX_NAME), encoded(index))
    return {"schema": SCHEMA, "operation": "pack", "index_path": INDEX_NAME,
            "index_sha256": index["index_sha256"], "payload_count": len(rows),
            "split_payload_count": sum(row["storage"]["kind"] == "parts" for row in rows),
            "restored_locations": 0, "solver_calls": 0, "original_bytes_changed": False,
            "omittable_payload_paths": [path for row in rows for path in row["destinations"]
                                       if row["storage"]["kind"] == "parts" or path != row["canonical_path"]]}


def restore(directory):
    directory = directory_path(directory)
    index = read_object(directory, INDEX_NAME)
    required_keys = {"schema", "campaign_plan_sha256", "part_bytes", "packer_source_sha256",
                     "provenance_files_sha256", "payloads", "independent_recovery_audit_sha256",
                     "original_bytes_changed", "solver_calls", "index_sha256"}
    require(set(index) == required_keys and index["schema"] == SCHEMA, "Unknown storage index schema")
    require(checked_digest(index["index_sha256"]) == digest({k: v for k, v in index.items() if k != "index_sha256"}),
            "Storage index hash differs")
    checked_digest(index["packer_source_sha256"])
    checked_digest(index["independent_recovery_audit_sha256"])
    require(type(index["part_bytes"]) is int and 1 <= index["part_bytes"] <= parts.MAXIMUM_PART_BYTES
            and index["original_bytes_changed"] is False and type(index["solver_calls"]) is int
            and index["solver_calls"] == 0, "Invalid storage scope or part size")
    plan, provenance, payloads = inventory(directory)
    require(index["campaign_plan_sha256"] == plan["plan_sha256"]
            and index["provenance_files_sha256"] == provenance, "Storage provenance differs")
    rows = index["payloads"]
    require(isinstance(rows, list) and all(isinstance(row, dict) for row in rows)
            and [row.get("task") for row in rows] == sorted(payloads), "Payload index inventory or order differs")
    for row in rows:
        expected = payloads[row["task"]]
        require(set(row) == set(expected) | {"compressed_bytes", "uncompressed_bytes", "storage"}
                and all(row[key] == value for key, value in expected.items()),
                "Payload index differs from original receipts or destinations")
        for key in ("compressed_bytes", "uncompressed_bytes"):
            require(type(row[key]) is int and row[key] > 0, "Invalid payload size")
        storage = row["storage"]
        require(isinstance(storage, dict), "Invalid storage descriptor")
        if row["compressed_bytes"] > index["part_bytes"]:
            require(set(storage) == {"kind", "manifest_path", "manifest_sha256"}
                    and storage["kind"] == "parts"
                    and storage["manifest_path"] == "storage/" + row["task"] + "-parts.json",
                    "Invalid parts manifest path")
            manifest_path = local(directory, storage["manifest_path"], existing=True)
            require(parts.sha256_file(manifest_path) == checked_digest(storage["manifest_sha256"]),
                    "Parts manifest hash differs")
            _, manifest = parts.read_manifest(manifest_path)
            require(manifest["archive"] == {"path": Path(row["canonical_path"]).name,
                                            "bytes": row["compressed_bytes"], "sha256": row["compressed_sha256"]}
                    and manifest["maximum_part_bytes"] == index["part_bytes"], "Parts archive binding differs")
            parts.verify_parts(manifest_path)
        else:
            require(storage == {"kind": "inline"}, "Small payload must remain inline")
            verify_payload(local(directory, row["canonical_path"], existing=True), row)
        # Check every destination before publishing even the first missing file.
        for relative in row["destinations"]:
            target = local(directory, relative)
            if target.exists():
                require(target.stat().st_size == row["compressed_bytes"]
                        and parts.sha256_file(target) == row["compressed_sha256"],
                        "Existing destination differs; preserved without overwrite")
    restored = 0
    for row in rows:
        for relative in row["destinations"]:
            target = local(directory, relative)
            if target.exists():
                continue
            if row["storage"]["kind"] == "parts":
                parts.verify_parts(local(directory, row["storage"]["manifest_path"], existing=True), target)
            else:
                parts.preserve_bytes(target, local(directory, row["canonical_path"], existing=True).read_bytes())
            restored += 1
        verify_payload(local(directory, row["canonical_path"], existing=True), row)
    audit = recovery.audit(directory)
    require(digest(audit) == index["independent_recovery_audit_sha256"], "Restored recovery audit differs")
    return {"schema": SCHEMA, "operation": "restore", "index_path": INDEX_NAME,
            "index_sha256": index["index_sha256"], "payload_count": len(rows),
            "restored_locations": restored, "all_required_recovery_tasks_verified": True,
            "solver_calls": 0, "original_bytes_changed": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("pack", "restore"))
    parser.add_argument("--directory", required=True, type=Path)
    args = parser.parse_args(argv)
    result = pack(args.directory) if args.command == "pack" else restore(args.directory)
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
