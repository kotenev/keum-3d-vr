"""Standard-library verification of append-only ozone recovery receipts.

No solver or numerical package is imported. Raw JSON and gzip hashes are checked
as streams. Numerical-field validation is provided separately by the registered
independent ozone refinement audit; this module verifies execution provenance.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def local(directory, relative):
    path = (Path(directory) / relative).resolve()
    require(path.is_relative_to(Path(directory).resolve()) and path.is_file(),
            "Missing or external recovery evidence: " + relative)
    return path


def unpacked_sha(path):
    digest, size = hashlib.sha256(), 0
    with gzip.open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def audit(directory):
    directory = Path(directory).resolve()
    plan_path = local(directory, "plan.json")
    plan = json.loads(plan_path.read_bytes())
    canonical = json.dumps({k: v for k, v in plan.items() if k != "plan_sha256"},
                           sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                           allow_nan=False).encode()
    require(hashlib.sha256(canonical).hexdigest() == plan["plan_sha256"], "Campaign plan digest differs")
    for relative, expected in plan["sources_sha256"].items():
        require(sha(local(directory / "executed-sources", relative)) == expected,
                "Frozen campaign source archive differs")
    required = {name for name, row in plan["tasks"].items() if row["role"] != "backend-equivalence"}
    attempts, completed = [], {}
    for metadata_path in sorted((directory / "attempts").glob("*/*/metadata.json")):
        attempt = metadata_path.parent
        metadata = json.loads(metadata_path.read_bytes())
        name, attempt_id = metadata["task"], metadata["attempt_id"]
        require(name in plan["tasks"] and name == attempt.parent.name and attempt_id == attempt.name,
                "Attempt directory identity differs")
        require(metadata["schema"] == "keum.ozone-recovery-attempt.v1" and
                metadata["plan_sha256"] == plan["plan_sha256"] and
                metadata["parameters"] == plan["tasks"][name]["parameters"] and
                metadata["physical_sources"] == plan["physical_sources"] and
                metadata["campaign_sources_sha256"] == plan["sources_sha256"],
                "Recovery attempt binding differs from the frozen plan")
        require(metadata["historical_progress_untouched"] is True and
                metadata["restarts_original_initial_value_problem"] is True and
                metadata["resumes_partial_physical_state"] is False, "Recovery scope flags differ")
        runner = attempt / "runner.py"
        if runner.exists():
            require(sha(runner) == metadata["runner_sha256"], "Archived recovery runner changed")
        outcome_path = attempt / "outcome.json"
        row = {"task": name, "attempt": attempt.relative_to(directory).as_posix(),
               "metadata_sha256": sha(metadata_path), "runner_sha256": metadata["runner_sha256"]}
        if not outcome_path.exists():
            row["status"] = "interrupted-without-outcome"
            attempts.append(row)
            continue
        outcome = json.loads(outcome_path.read_bytes())
        require(outcome["task"] == name and outcome["attempt_id"] == attempt_id and
                outcome["schema"] == metadata["schema"], "Attempt outcome identity differs")
        row.update(status=outcome["status"], outcome_sha256=sha(outcome_path))
        require(row["status"] in {"completed", "failed"}, "Unknown attempt outcome")
        if row["status"] == "completed":
            require(runner.is_file() and name not in completed, "Missing runner or duplicate successful execution")
            final_receipt_path = local(directory, "receipts/" + name + ".json")
            staged_receipt_path = local(attempt, "completed-receipt.json")
            require(final_receipt_path.read_bytes() == staged_receipt_path.read_bytes(), "Published receipt differs")
            require(sha(final_receipt_path) == outcome["published_receipt_sha256"], "Published receipt hash differs")
            receipt = json.loads(final_receipt_path.read_bytes())
            require(receipt["task"] == name and receipt["plan_sha256"] == plan["plan_sha256"] and
                    receipt["parameters"] == plan["tasks"][name]["parameters"] and
                    receipt["source_unchanged_during_run"] is True, "Final receipt binding differs")
            require(receipt["result_path"] == "results/" + name + ".json.gz", "Unexpected final payload path")
            final_payload = local(directory, receipt["result_path"])
            staged_payload = local(attempt, "result.json.gz")
            compressed = sha(final_payload)
            require(compressed == receipt["compressed_sha256"] == outcome["compressed_sha256"] == sha(staged_payload),
                    "Published or staged gzip payload changed")
            raw_digest, raw_size = unpacked_sha(final_payload)
            require(raw_digest == receipt["result_sha256"] == outcome["result_sha256"] and
                    raw_size == outcome["uncompressed_bytes"] and
                    final_payload.stat().st_size == outcome["compressed_bytes"], "Decoded result integrity differs")
            row.update(receipt_sha256=sha(final_receipt_path), result_sha256=raw_digest,
                       compressed_sha256=compressed, uncompressed_bytes=raw_size,
                       compressed_bytes=final_payload.stat().st_size)
            completed[name] = row
        attempts.append(row)
    require(required.issubset(completed), "Missing successful recovery receipts: " + ", ".join(sorted(required - set(completed))))
    require(not list((directory / "recovery-locks").glob("*.lock")), "Unresolved recovery execution locks remain")
    return {"schema": "keum.independent-ozone-recovery-audit.v1", "audit_source_sha256": sha(Path(__file__)),
            "campaign_plan_file_sha256": sha(plan_path), "campaign_plan_sha256": plan["plan_sha256"],
            "completed_recovery_tasks": sorted(completed), "required_recovery_tasks": sorted(required),
            "attempts": attempts, "all_required_recovery_tasks_verified": True,
            "solver_calls": 0, "numpy_scipy_or_solver_imports": False,
            "physical_or_numerical_parameters_changed": False,
            "scope": "Execution and byte integrity; numerical-field audit is separate"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    report = audit(args.directory)
    if args.output:
        raw = (json.dumps(report, indent=2, allow_nan=False) + "\n").encode()
        if args.output.exists():
            require(args.output.read_bytes() == raw, "Stored recovery audit differs")
        else:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("xb") as stream:
                stream.write(raw)
    print(json.dumps({key: report[key] for key in ("all_required_recovery_tasks_verified",
                     "completed_recovery_tasks", "solver_calls", "numpy_scipy_or_solver_imports")}, indent=2))


if __name__ == "__main__":
    main()
