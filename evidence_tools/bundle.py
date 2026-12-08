"""Audit a complete CI bundle against its recorded GitHub objects and Git commit.

Hashes establish byte integrity and consistency with retained API observations;
they do not independently authenticate GitHub, a person, a headset, or a claim.
Model responses are replayed by code exported from the evaluated commit, with
network and child processes disabled in that replay. No new inference occurs.
An intact failed evaluation remains failed. This module is deliberately outside
the directories bound by the model's implementation freeze.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import gzip
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PACKAGE = ROOT / "data/selector_v5_ci_2026-12-06"
SCHEMA = "keum.ci-evidence-bundle.v1"
MAX_ARCHIVE_BYTES = 128 * 1024 * 1024
MAX_MEMBER_BYTES = 32 * 1024 * 1024
# The v10 evaluated Git tree is 323 MiB because prior evidence is retained.
# Bound the complete tree independently of each ZIP/member; never drop old
# files from the exact-commit replay to fit the earlier 256 MiB budget.
MAX_SNAPSHOT_BYTES = 512 * 1024 * 1024
MODEL_SUITES = {"bilingual_2026_12_04", "isolated_2026_12_06"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def strict_json(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, "Duplicate JSON key")
            result[key] = value
        return result

    def finite(value):
        if isinstance(value, float):
            require(math.isfinite(value), "Nonfinite JSON number")
        elif isinstance(value, dict):
            for item in value.values():
                finite(item)
        elif isinstance(value, list):
            for item in value:
                finite(item)

    value = json.loads(raw, object_pairs_hook=unique)
    finite(value)
    return value


def read(path):
    return strict_json(Path(path).read_bytes())


def safe_path(root, name):
    require(isinstance(name, str) and bool(name), "Empty evidence path")
    value = PurePosixPath(name)
    require(bool(value.parts) and value.as_posix() == name and not value.is_absolute() and
            ".." not in value.parts and "\\" not in name and ":" not in name,
            "Unsafe evidence path")
    root = Path(root).resolve()
    path = root / name
    require(path.resolve().is_relative_to(root) and
            not any(part.is_symlink() for part in (path, *path.parents) if part != root),
            "Evidence path is a symlink or escapes its root")
    return path


def file_inventory(package):
    """Reject symlink directories too; Path.rglob alone does not descend into them."""
    package = Path(package).resolve()
    result = {}
    for folder, directories, filenames in os.walk(package, followlinks=False):
        for name in directories:
            require(not (Path(folder) / name).is_symlink(), "Symlink evidence directory")
        for name in filenames:
            path = Path(folder) / name
            relative = path.relative_to(package).as_posix()
            safe_path(package, relative)
            require(path.is_file(), "Nonregular evidence file")
            if relative != "bundle.json":
                result[relative] = sha(path.read_bytes())
    return result


def archive_members(path):
    """Read bounded regular ZIP members; verify every CRC without extracting."""
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        require(len(entries) <= 20000 and sum(item.file_size for item in entries) <= MAX_ARCHIVE_BYTES,
                "Excessive ZIP contents")
        require(len({item.filename for item in entries}) == len(entries), "Duplicate ZIP member")
        result = {}
        for item in entries:
            name = PurePosixPath(item.filename)
            require(bool(name.parts) and name.as_posix() == item.filename and
                    not name.is_absolute() and ".." not in name.parts and
                    "\\" not in item.filename and ":" not in item.filename and
                    not item.is_dir() and not stat.S_ISLNK(item.external_attr >> 16) and
                    item.file_size <= MAX_MEMBER_BYTES, "Unsafe or excessive ZIP member")
            data = archive.read(item)
            if item.filename.endswith(".json"):
                strict_json(data)
            result[item.filename] = data
        return result


def git_bytes(repository, *args, input_data=None):
    # Never consult replacement objects or a caller's Git directory override.
    env = {key: value for key, value in os.environ.items()
           if not key.startswith("GIT_")}
    return subprocess.check_output(["git", "--no-replace-objects", *args],
                                   cwd=repository, env=env, timeout=60, input=input_data)


def timestamp(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(result.tzinfo is not None, "CI timestamps require explicit timezones")
    return result


def parse_commit_object(raw, commit):
    require(hashlib.sha1(b"commit " + str(len(raw)).encode() + b"\0" + raw).hexdigest() == commit,
            "Git commit bytes differ from their immutable object ID")
    header = raw.split(b"\n\n", 1)[0].splitlines()
    trees = [line[5:].decode("ascii") for line in header if line.startswith(b"tree ")]
    parents = [line[7:].decode("ascii") for line in header if line.startswith(b"parent ")]
    require(len(trees) == 1, "Invalid Git commit tree")
    return trees[0], parents


def commit_object(repository, commit):
    return parse_commit_object(git_bytes(repository, "cat-file", "commit", commit), commit)


def verify_source(package, source, bundle):
    run = read(safe_path(package, source["run"]))
    require(run["repository"]["full_name"] == bundle["repository"] and
            run["id"] == source["run_id"] and run["head_sha"] == bundle["head_sha"] and
            run["run_attempt"] == source["run_attempt"] and run["path"] == source["workflow_path"] and
            run["status"] == "completed" and run["conclusion"] == source["conclusion"],
            "Run provenance or recorded conclusion differs: " + source["name"])
    require(run["conclusion"] in {"success", "failure", "cancelled", "timed_out"},
            "Unsupported terminal workflow conclusion")
    jobs_payload = read(safe_path(package, source["jobs"]))
    jobs = jobs_payload["jobs"]
    require(jobs and len({job["id"] for job in jobs}) == len(jobs) and
            jobs_payload.get("total_count", len(jobs)) == len(jobs), "Incomplete or duplicate jobs")
    for job in jobs:
        require(job["run_id"] == run["id"] and job["status"] == "completed" and
                job.get("head_sha", bundle["head_sha"]) == bundle["head_sha"] and
                job.get("run_attempt", source["run_attempt"]) == source["run_attempt"],
                "Job belongs to a different run, attempt or commit")
        require(run["conclusion"] != "success" or job["conclusion"] in {"success", "skipped"},
                "Successful run contradicts a failed job")
    log_results = []
    for log in source.get("logs", []):
        require(log["job_id"] in {job["id"] for job in jobs}, "Log refers to another job")
        with gzip.open(safe_path(package, log["path"]), "rb") as handle:
            raw = handle.read(16 * 1024 * 1024 + 1)
        require(len(raw) <= 16 * 1024 * 1024 and len(raw) == log["size_bytes"] and
                sha(raw) == log["sha256"], "Decoded source log differs")
        require(bundle["checkout_sha"].encode() in raw, "Checkout commit absent from source log")
        summaries = [int(value) for value in re.findall(rb"Ran (\d+) tests? in [0-9.]+s", raw)]
        log_results.append({"job_id": log["job_id"], "path": log["path"],
                            "observed_unittest_counts": summaries})
    retained, artifacts = {}, []
    for spec in source.get("artifacts", []):
        metadata = read(safe_path(package, spec["metadata"]))
        metadata = metadata["artifacts"] if "artifacts" in metadata else [metadata]
        found = [item for item in metadata if item["id"] == spec["id"]]
        require(len(found) == 1, "Missing or repeated source artifact")
        item = found[0]
        require(item["workflow_run"]["id"] == run["id"] and
                item["workflow_run"]["head_sha"] == bundle["head_sha"] and
                item["size_in_bytes"] == spec["size_bytes"] and
                item["digest"] == "sha256:" + spec["sha256"], "Artifact metadata differs")
        # A re-run keeps its run ID and head SHA; those alone cannot bind an
        # artifact to an attempt. Check the original creation time against a
        # completed job interval in the observed attempt whenever available.
        intervals = [(timestamp(job["started_at"]), timestamp(job["completed_at"]))
                     for job in jobs if job.get("started_at") and job.get("completed_at")]
        attempt_time_verified = bool(intervals) and bool(item.get("created_at"))
        if attempt_time_verified:
            created = timestamp(item["created_at"])
            require(any(start <= created <= end for start, end in intervals),
                    "Artifact was not created during the recorded job attempt")
        path = safe_path(package, spec["path"])
        require(path.stat().st_size == spec["size_bytes"] and sha(path.read_bytes()) == spec["sha256"],
                "Original artifact bytes differ from recorded GitHub metadata")
        members = archive_members(path)
        for local, member in spec["retained_members"].items():
            require(member in members and safe_path(package, local).read_bytes() == members[member],
                    "Retained member differs from original artifact")
            require(local not in retained, "A retained file is attributed to multiple artifacts")
            retained[local] = spec["id"]
        extensions = {}
        for name in members:
            suffix = PurePosixPath(name).suffix or "(none)"
            extensions[suffix] = extensions.get(suffix, 0) + 1
        artifacts.append({"id": spec["id"], "sha256": spec["sha256"],
                          "member_count": len(members), "member_extensions": extensions,
                          "artifact_attempt_time_verified": attempt_time_verified,
                          "complete_archive_reverified": True})
    return {"run_id": run["id"], "run_attempt": run["run_attempt"],
            "workflow_conclusion": run["conclusion"], "url": run["html_url"],
            "full_job_identity_available": all("head_sha" in job and "run_attempt" in job for job in jobs),
            "job_conclusions": {str(job["id"]): job["conclusion"] for job in jobs},
            "logs": log_results, "artifacts": artifacts}, retained


def snapshot_commit(repository, commit, destination):
    """Materialize Git blobs directly, ignoring archive attributes and worktree.

    ``git archive`` applies export-ignore/export-subst, including local
    .git/info/attributes. Reading the tree and each blob avoids that mutable
    input. Blob object IDs, sizes and complete membership are checked before
    writing any executable source.
    """
    destination.mkdir()
    tree = git_bytes(repository, "ls-tree", "-rz", "--full-tree", commit)
    entries, seen = [], set()
    for row in tree.split(b"\0"):
        if not row:
            continue
        header, name_bytes = row.split(b"\t", 1)
        mode, kind, object_id = header.decode("ascii").split()
        name = name_bytes.decode("utf-8")
        require(mode in {"100644", "100755"} and kind == "blob" and name not in seen,
                "Duplicate or nonregular committed snapshot entry")
        safe_path(destination, name)
        seen.add(name)
        entries.append((name, object_id))
    require(len(entries) <= 20000, "Excessive committed snapshot")
    request = "".join(object_id + "\n" for _, object_id in entries).encode()
    headers = git_bytes(repository, "cat-file", "--batch-check", input_data=request).decode().splitlines()
    require(len(headers) == len(entries), "Incomplete Git blob metadata")
    total = 0
    for (name, object_id), header in zip(entries, headers):
        actual_id, kind, size = header.split()
        require(actual_id == object_id and kind == "blob", "Git blob metadata differs")
        total += int(size)
    require(total <= MAX_SNAPSHOT_BYTES, "Excessive committed snapshot bytes")
    output = git_bytes(repository, "cat-file", "--batch", input_data=request)
    offset = 0
    for (name, object_id), expected_header in zip(entries, headers):
        end = output.index(b"\n", offset)
        require(output[offset:end].decode() == expected_header, "Git blob stream header differs")
        size = int(expected_header.rsplit(" ", 1)[1])
        raw = output[end + 1:end + 1 + size]
        require(len(raw) == size and output[end + 1 + size:end + 2 + size] == b"\n" and
                hashlib.sha1(b"blob " + str(size).encode() + b"\0" + raw).hexdigest() == object_id,
                "Git blob bytes differ from their immutable object ID")
        path = safe_path(destination, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        offset = end + 2 + size
    require(offset == len(output), "Unexpected trailing Git blob stream")
    return destination


REPLAY_PROGRAM = r'''
import hashlib, inspect, json, os, pathlib, sys
base, package, tasks_path, output = map(pathlib.Path, sys.argv[1:])
sys.path.insert(0, str(base))
sys.path.insert(0, str(base / "concept_engine"))
def deny_execution(event, args):
    if event.startswith("socket.") or event in {"subprocess.Popen", "os.system", "os.posix_spawn", "os.posix_spawnp",
                                               "os.fork", "os.forkpty", "os.exec"}:
        raise RuntimeError("Network and child processes forbidden during recorded-response replay")
sys.addaudithook(deny_execution)
for key in list(os.environ):
    if key.startswith("KEUM_"):
        del os.environ[key]
read = lambda path: json.loads(path.read_bytes())
sha = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
def require(condition, message):
    if not condition:
        raise ValueError(message)
tasks = read(tasks_path)
results = {}
for task in tasks:
    kind = task["kind"]
    if kind == "rag":
        from validation import current_rag
        current_rag.verify(base)
        report, observed = read(package / task["path"]), read(package / task["observed_metadata"])
        contract = current_rag.suite_contract(task["suite"], root=base)
        result = current_rag.audit_report(report, contract, observed,
                                         package / task["observed_metadata"], root=base)
        summary = read(package / task["summary"])
        if hasattr(current_rag, "audit_run_runtime"):
            require("runtime_directory" in task, "Runtime-bound RAG run requires its original runtime directory")
            current_rag.audit_run_runtime(summary, package / task["runtime_directory"])
        require(summary["recorded_response_audit"] == result and summary["audit_error"] is None and
                summary["process_exit_code"] == (0 if result["gates_passed"] else 1) and
                summary["checkout_sha"] == task["expected_checkout"] and
                summary["independent_holdout"] is False and summary["independent_human_validation"] is False and
                summary["new_model_inference"] is True,
                "Model run summary differs from captured responses or source checkout")
        result.update(independent_holdout=False, independent_human_validation=False)
    elif kind == "integration":
        from knowledge_service import evaluation_acceptance
        from evaluate_selection import model_identity
        observed = read(package / task["observed_metadata"])
        directory = package / task["directory"]
        for filename, _, _, _ in evaluation_acceptance.SUITES.values():
            report = read(directory / filename)
            require(report["model_identity"] == model_identity(observed, report["model"]),
                    "Integration model identity differs from captured runtime metadata")
        if "runtime_dir" in inspect.signature(evaluation_acceptance.assess).parameters:
            require("runtime_directory" in task, "Runtime-bound integration requires its original runtime directory")
            result = evaluation_acceptance.assess(directory, root=base,
                                                  runtime_dir=package / task["runtime_directory"])
        else:
            result = evaluation_acceptance.assess(directory, root=base)
        require(not result["execution_failures"], "Integration replay integrity failure: " + str(result["execution_failures"]))
        recorded = read(package / task["acceptance"])
        require(all(recorded.get(key) == value for key, value in result.items() if key != "observed_at_utc"),
                "Recorded integration acceptance differs from exact-commit replay")
        result.pop("observed_at_utc", None)
    elif kind == "lean":
        from validation import formal_proofs
        report = read(package / task["path"])
        coverage = read(package / task["coverage"])
        expected = formal_proofs.validate_manifest(base, coverage)
        for key in ("theorem_count", "registered_claim_count", "coverage_counts", "files_sha256",
                    "toolchain", "mathlib_commit", "coverage_manifest_sha256"):
            require(report[key] == expected[key], "Lean source binding differs: " + key)
        axioms = formal_proofs.parse_axioms((package / task["axioms"]).read_text(), coverage["declarations"])
        require(report["kernel_checked"] is True and report["status"] == "kernel_checked" and
                report["transitive_axioms"] == axioms and report["empirical_validation"] is False,
                "Lean kernel report or axiom audit differs")
        commands = report["commands"]
        require(len(commands) == 3 and all(row["returncode"] == 0 for row in commands), "Missing Lean command result")
        require(commands[1]["stdout_sha256"] == sha(package / task["build_log"]) and
                commands[2]["stdout_sha256"] == sha(package / task["axioms"]), "Lean command output hash differs")
        result = {"kernel_checked_at_source_run": True, "declaration_count": report["theorem_count"],
                  "registered_claim_count": report["registered_claim_count"], "coverage_counts": report["coverage_counts"],
                  "toolchain": report["toolchain"], "mathlib_commit": report["mathlib_commit"],
                  "empirical_validation": False, "new_kernel_execution": False}
    elif kind == "webxr":
        from web_support import xr_evidence
        report = read(package / task["path"])
        require(report["schema"] == "keum.webxr-emulation-smoke.v1" and report["status"] == "passed" and
                len(report["checks"]) == 12 and set(report["checks"].values()) == {"passed"} and
                report["physical_headset_tested"] is False and report["page_errors"] == report["remote_requests"] == [],
                "WebXR scenario report differs")
        audits = [xr_evidence.audit_file(package / path, root=base) for path in task["captures"]]
        require(len(audits) == 2 and all(value["status"] == "valid_capture" for value in audits),
                "XR captures do not match exact evaluated source")
        result = {"checks": report["checks"], "scenario_count": len(report["checks"]),
                  "browser_version": report["browser_version"], "emulator": report["emulator"],
                  "physical_headset_tested": False, "hardware_identity_attested": False,
                  "capture_audits": audits, "new_browser_execution": False}
    elif kind == "webxr_graph":
        from web_support.smoke_webxr_graph import audit_production_graph_report
        directory = package / task["directory"]
        require(package / task["path"] == directory / "report.json",
                "Production graph report must belong to its retained artifact directory")
        result = audit_production_graph_report(directory, root=base)
    elif kind in {"offline", "editorial"}:
        report = read(package / task["path"])
        count = 5 if kind == "offline" else 6
        require(report["status"] == "passed" and len(report["checks"]) == count and
                set(report["checks"].values()) == {"passed"} and report["page_errors"] == [],
                "Browser report has missing or failed scenarios")
        if kind == "offline":
            require(report["external_requests"] == [], "Offline browser made external requests")
            require(report["archive"]["sha256"] == sha(package / task["distribution"]), "Offline distribution differs")
        else:
            require(report["canonical_records_changed"] == report["decisions_appended"] == report["human_reviews_created"] == 0,
                    "Editorial smoke cannot manufacture human approval")
        result = {"checks": report["checks"], "scenario_count": count, "new_browser_execution": False}
    elif kind == "historical_replay":
        report = read(package / task["path"])
        require(report.get("new_model_inference") is False, "Historical replay cannot count as new inference")
        result = {"status": report.get("status"), "new_model_inference": False}
        if "original_gate_status" in report:
            result["original_gate_status"] = report["original_gate_status"]
        if "original_gate_status" in (report.get("result") or {}):
            result["original_gate_status"] = report["result"]["original_gate_status"]
        if "original_gate_status" in (report.get("original_outcome") or {}):
            result["original_gate_status"] = report["original_outcome"]["original_gate_status"]
        if "original_gate_status" in (report.get("original_result") or {}):
            result["original_gate_status"] = report["original_result"]["original_gate_status"]
    else:
        raise ValueError("Unknown report kind: " + kind)
    results[task["name"]] = result
output.write_text(json.dumps(results, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n")
'''


def replay_reports(repository, package, commit, tasks):
    if not tasks:
        return {}
    with tempfile.TemporaryDirectory(prefix="keum-ci-bundle-") as temporary:
        temporary = Path(temporary)
        base = snapshot_commit(repository, commit, temporary / "baseline")
        task_file, output = temporary / "tasks.json", temporary / "result.json"
        task_file.write_text(json.dumps(tasks, ensure_ascii=False), encoding="utf-8")
        command = [sys.executable, "-I", "-B", "-c", REPLAY_PROGRAM,
                   str(base), str(package), str(task_file), str(output)]
        process = subprocess.run(command, cwd=base, text=True, encoding="utf-8",
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=240)
        require(process.returncode == 0 and output.is_file(), "Exact-commit report replay failed: " + process.stdout[-6000:])
        return read(output)


def report_paths(report):
    result = [report["path"]] if "path" in report else []
    result.extend(report[key] for key in ("observed_metadata", "summary", "coverage", "axioms", "build_log", "distribution", "acceptance") if key in report)
    result.extend(report.get("captures", []))
    if "runtime_directory" in report:
        require(report["kind"] in {"rag", "integration"}, "Runtime evidence belongs to a model report")
        runtime_files = ("runtime-container.json", "runtime-image.json", "ollama-version.json", "runtime-audit.json")
        if report["kind"] == "integration":
            runtime_files += ("observed-model-metadata.json",)
        result.extend(report["runtime_directory"] + "/" + name for name in runtime_files)
    if report["kind"] == "integration":
        result.extend(report["directory"] + "/" + name for name in
                      ("live.json", "holdout-live.json", "challenge-live.json", "workflow-outcomes.json"))
    if report["kind"] == "webxr_graph":
        result.extend(report["directory"] + "/" + name for name in
                      ("loaded-graph.json", "production-graph-diagnostics.json", "production-graph-diagnostics-audit.json",
                       "production-graph-desktop.png", "production-graph-vr.png"))
    return result


def verify(package=DEFAULT_PACKAGE, repository=ROOT):
    package, repository = Path(package).resolve(), Path(repository).resolve()
    bundle = read(package / "bundle.json")
    require(bundle["schema"] == SCHEMA, "Unsupported bundle schema")
    require(re.fullmatch(r"[0-9a-f]{40}", bundle["head_sha"]) is not None and
            re.fullmatch(r"[0-9a-f]{40}", bundle["checkout_sha"]) is not None,
            "Complete immutable Git commit IDs are required")
    require(file_inventory(package) == bundle["files_sha256"], "Bundle file inventory or hash differs")
    head_tree, _ = commit_object(repository, bundle["head_sha"])
    require(head_tree == bundle["head_tree_sha"], "Evaluated Git source tree differs")
    checkout = read(safe_path(package, bundle["checkout_record"]))
    # GitHub's synthetic merge object is not normally fetched by git clone and
    # can disappear from the remote after the PR advances. Retain its exact raw
    # object bytes, then verify its intrinsic Git ID instead of trusting an API
    # JSON description or requiring an ephemeral object to remain fetchable.
    checkout_raw = safe_path(package, bundle["checkout_commit_object"]).read_bytes()
    checkout_tree, checkout_parents = parse_commit_object(checkout_raw, bundle["checkout_sha"])
    require(checkout["sha"] == bundle["checkout_sha"] and checkout["tree"]["sha"] == checkout_tree == head_tree and
            [parent["sha"] for parent in checkout["parents"]] == checkout_parents and
            bundle["head_sha"] in checkout_parents,
            "Recorded merge checkout is not the evaluated tree")
    sources, anchored = {}, {}
    for source in bundle["sources"]:
        require(source["name"] not in sources, "Duplicate source name")
        sources[source["name"]], members = verify_source(package, source, bundle)
        for path, artifact in members.items():
            require(path not in anchored, "Evidence member attributed to multiple runs")
            anchored[path] = (source["name"], artifact)
    names = set()
    for report in bundle["reports"]:
        require(report["name"] not in names and report["source"] in sources, "Duplicate or unknown report source")
        names.add(report["name"])
        for path in report_paths(report):
            require(path in anchored and anchored[path][0] == report["source"],
                    "Report is not bound to an original artifact of its source: " + path)
    tasks = [dict(report, expected_checkout=bundle["checkout_sha"]) for report in bundle["reports"]]
    results = replay_reports(repository, package, bundle["head_sha"], tasks)
    # Quality acceptance is derived separately from successful evidence verification.
    model_failures = [name for name, result in results.items()
                      if result.get("gates_passed") is False or result.get("accepted") is False]
    model_reports = [report for report in bundle["reports"] if report["kind"] in {"rag", "integration"}]
    rag_suites = [report.get("suite") for report in model_reports if report["kind"] == "rag"]
    complete_model_coverage = (len(rag_suites) == len(MODEL_SUITES) and set(rag_suites) == MODEL_SUITES and
                               sum(report["kind"] == "integration" for report in model_reports) == 1)
    failed_model_sources = sorted({report["source"] for report in model_reports
                                   if sources[report["source"]]["workflow_conclusion"] != "success"})
    quality = ("not_evaluated" if not model_reports else "failed" if model_failures or failed_model_sources
               else "incomplete" if not complete_model_coverage else "passed")
    return {"schema": "keum.ci-evidence-bundle-audit.v1", "status": "retained_evidence_verified",
            "head_sha": bundle["head_sha"], "head_tree_sha": head_tree,
            "checkout_sha": bundle["checkout_sha"], "sources": sources, "results": results,
            "ci_workflow_status": "passed" if all(source["workflow_conclusion"] == "success" for source in sources.values()) else "failed",
            "model_quality_status": quality,
            "complete_model_report_coverage": complete_model_coverage,
            "failed_model_sources": failed_model_sources,
            "model_quality_failures": model_failures,
            "new_model_inference": False, "new_browser_execution": False, "new_kernel_execution": False,
            "git_replacement_objects_disabled": True, "independent_human_validation": False,
            "network_and_child_process_calls_allowed_in_replay": False,
            "replay_enforcement": "Isolated Python imports and audit-hook denial of socket and standard process-creation APIs; not a native-code sandbox.",
            "scope": "Retained observed GitHub metadata and bytes, exact evaluated-commit replay; integrity is not independent source authenticity, hardware, scientific or human-review validation."}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, default=DEFAULT_PACKAGE)
    parser.add_argument("--repository", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--require-model-quality", action="store_true")
    args = parser.parse_args(argv)
    result = verify(args.package, args.repository)
    value = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if args.output:
        require(not args.output.resolve().is_relative_to(args.package.resolve()), "Keep the evidence bundle immutable")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(value, encoding="utf-8")
    print(value, end="")
    return int(args.require_model_quality and result["model_quality_status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main())
