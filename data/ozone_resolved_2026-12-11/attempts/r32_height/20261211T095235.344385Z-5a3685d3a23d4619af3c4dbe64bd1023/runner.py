"""Resume the frozen ozone campaign without replacing earlier evidence.

Each new execution has its own immutable attempt directory. The physical plan,
solver, numerical settings and registered analysis policy are unchanged. JSON is
encoded incrementally into gzip so publication does not allocate another whole
uncompressed result. Exclusive task locks prevent two writers for one receipt.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import time
import uuid

from research_tools import atmosphere_ozone_resolved as campaign

SCHEMA = "keum.ozone-recovery-attempt.v1"
ENCODING_BUFFER_CHARS = 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def file_sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_new(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(value, indent=2, allow_nan=False) + "\n").encode()
    with path.open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    return raw


def stream_result(path, result):
    """Return the hashes of precisely the emitted raw JSON and gzip bytes."""
    path = Path(path)
    digest = hashlib.sha256()
    encoder = json.JSONEncoder(sort_keys=True, separators=(",", ":"), allow_nan=False)
    raw_size = 0
    with path.open("xb") as target:
        with gzip.GzipFile(filename="", mode="wb", fileobj=target,
                           compresslevel=6, mtime=0) as packed:
            pieces, size = [], 0
            for piece in encoder.iterencode(result):
                pieces.append(piece)
                size += len(piece)
                if size >= ENCODING_BUFFER_CHARS:
                    raw = "".join(pieces).encode("utf-8")
                    digest.update(raw)
                    packed.write(raw)
                    raw_size += len(raw)
                    pieces, size = [], 0
            if pieces:
                raw = "".join(pieces).encode("utf-8")
                digest.update(raw)
                packed.write(raw)
                raw_size += len(raw)
        target.flush()
        os.fsync(target.fileno())
    return {"result_sha256": digest.hexdigest(), "compressed_sha256": file_sha(path),
            "uncompressed_bytes": raw_size, "compressed_bytes": path.stat().st_size}


def execute(directory, name):
    directory = Path(directory).resolve()
    plan = campaign.read_plan(directory)
    require(name in plan["tasks"] and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name),
            "Unknown or unsafe task name")
    receipt_path = directory / "receipts" / (name + ".json")
    if receipt_path.exists():
        campaign.load(directory, name)
        return {"task": name, "status": "verified-existing"}
    require(all(os.environ.get(key) == value for key, value in plan["thread_environment"].items()),
            "Thread environment differs from the frozen plan")
    runner_source = Path(__file__).read_bytes()
    runner_sha = hashlib.sha256(runner_source).hexdigest()
    attempt_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ") + "-" + uuid.uuid4().hex
    attempt = directory / "attempts" / name / attempt_id
    lock = directory / "recovery-locks" / (name + ".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock_metadata = {"task": name, "attempt_id": attempt_id, "pid": os.getpid(),
                     "runner_sha256": runner_sha, "plan_sha256": plan["plan_sha256"]}
    try:
        lock_raw = write_new(lock, lock_metadata)
    except FileExistsError as exc:
        raise RuntimeError("Another execution or an unresolved interrupted lock exists for " + name) from exc
    started = time.monotonic()
    try:
        # A receipt may have appeared after the first check and before locking.
        if receipt_path.exists():
            campaign.load(directory, name)
            return {"task": name, "status": "verified-existing"}
        result_path = directory / "results" / (name + ".json.gz")
        require(not result_path.exists(), "Unreceipted final payload exists; preserve and inspect it before retrying")
        attempt.mkdir(parents=True, exist_ok=False)
        metadata = {"schema": SCHEMA, **lock_metadata,
                    "started_at_utc": datetime.now(timezone.utc).isoformat(),
                    "parameters": plan["tasks"][name]["parameters"],
                    "physical_sources": plan["physical_sources"],
                    "campaign_sources_sha256": plan["sources_sha256"],
                    "historical_progress_untouched": True,
                    "restarts_original_initial_value_problem": True,
                    "resumes_partial_physical_state": False}
        write_new(attempt / "metadata.json", metadata)
        with (attempt / "runner.py").open("xb") as stream:
            stream.write(runner_source)
        with (attempt / "progress.jsonl").open("x") as progress_stream:
            def progress(event):
                progress_stream.write(json.dumps({"elapsed_seconds": time.monotonic() - started,
                                                  **event}, allow_nan=False) + "\n")
                progress_stream.flush()
            result = campaign.backend.run_experiment(plan["tasks"][name]["parameters"], progress=progress)
        require(campaign.read_plan(directory) == plan, "Plan or bound implementation changed during execution")
        require(hashlib.sha256(Path(__file__).read_bytes()).hexdigest() == runner_sha,
                "Recovery implementation changed during execution")
        require(result["parameters"] == plan["tasks"][name]["parameters"] and
                result["source_binding"] == plan["physical_sources"], "Result identity differs from the plan")
        require(result["diagnostics"]["source_unchanged_during_run"], "Physical sources changed during execution")
        backend = result["execution_backend"]
        require(backend["source_sha256"] == plan["sources_sha256"]["research_tools/atmosphere_grouped_radiation.py"] and
                backend["batched_kernel_sha256"] == plan["sources_sha256"]["research_tools/atmosphere_batched_radiation.py"],
                "Executed backend differs from the frozen sources")
        staged = attempt / "result.json.gz"
        hashes = stream_result(staged, result)
        del result
        receipt = {"task": name, "parameters": plan["tasks"][name]["parameters"],
                   "plan_sha256": plan["plan_sha256"],
                   "compressed_sha256": hashes["compressed_sha256"], "result_sha256": hashes["result_sha256"],
                   "result_path": result_path.relative_to(directory).as_posix(),
                   "elapsed_seconds": time.monotonic() - started,
                   "completed_at_utc": datetime.now(timezone.utc).isoformat(),
                   "source_unchanged_during_run": True}
        staged_receipt = attempt / "completed-receipt.json"
        write_new(staged_receipt, receipt)
        require(campaign.read_plan(directory) == plan, "Plan changed before publication")
        result_path.parent.mkdir(exist_ok=True)
        receipt_path.parent.mkdir(exist_ok=True)
        # Hard links publish complete files atomically and fail if the target
        # exists. Neither an earlier result nor a registered receipt is replaced.
        os.link(staged, result_path)
        os.link(staged_receipt, receipt_path)
        write_new(attempt / "outcome.json", {"schema": SCHEMA, "task": name,
                  "status": "completed", "attempt_id": attempt_id, **hashes,
                  "elapsed_seconds": time.monotonic() - started,
                  "published_receipt_sha256": file_sha(receipt_path)})
        return {**receipt, "status": "completed", "recovery_attempt": attempt.relative_to(directory).as_posix()}
    except BaseException as exc:
        if attempt.exists() and not (attempt / "outcome.json").exists():
            try:
                write_new(attempt / "outcome.json", {"schema": SCHEMA, "task": name,
                          "status": "failed", "attempt_id": attempt_id,
                          "type": type(exc).__name__, "error": str(exc),
                          "elapsed_seconds": time.monotonic() - started})
            except OSError:
                pass
        raise
    finally:
        if lock.exists() and lock.read_bytes() == lock_raw:
            lock.unlink()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--tasks", nargs="+")
    args = parser.parse_args(argv)
    plan = campaign.read_plan(args.directory)
    for name in args.tasks or list(plan["tasks"]):
        print(json.dumps(execute(args.directory, name), allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
