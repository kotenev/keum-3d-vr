"""Audit the first frozen RAG run using its immutable baseline and captured responses.

Archive integrity and the original model gate outcome are separate results.
No inference is performed. Later exposed reruns never replace this first run.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import gzip
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import stat
import subprocess
import sys
import tempfile
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PACKAGE = ROOT / "data/isolated_rag_first_run_2026-12-06"
BASELINE_COMMIT = "552de37a0c26fb2d666c5a82ea12a2b01dc13461"
SUITE_COMMIT = "4dc86a960936f488761af7cdb80501e15675bfce"
FIRST_RUN_ID = 47672911019
WORKFLOW = ".github/workflows/frozen-rag-next.yml"
SUITE = "data/isolated_rag_2026-12-06"
INFERENCE = "build/frozen-rag/inference/"
SUITE_FILES = ("protocol.json", "author-catalog.json", "benchmark.json", "declaration.json",
               "model-metadata.json", "intake.json", "seal.json")
# Observed after the first run completed on 2026-12-06. Later exposed reruns
# cannot replace these artifact bytes or the original workflow/job failure.
ARTIFACT_ANCHOR = {
    "id": 15997124804, "size_bytes": 94477,
    "sha256": "4c85421b06e8d8814ef6c072292e63780471779e12cef1d60018375cc62e16ec",
    "workflow_conclusion": "failure", "job_conclusion": "failure",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def strict_json(data):
    def unique(pairs):
        value = {}
        for key, item in pairs:
            require(key not in value, "Duplicate JSON key")
            value[key] = item
        return value

    def invalid_constant(value):
        raise ValueError("Nonfinite JSON number: " + value)

    def finite(value):
        if isinstance(value, float):
            require(math.isfinite(value), "Nonfinite JSON number")
        elif isinstance(value, dict):
            for item in value.values():
                finite(item)
        elif isinstance(value, list):
            for item in value:
                finite(item)

    result = json.loads(data, object_pairs_hook=unique, parse_constant=invalid_constant)
    finite(result)
    return result


def read(path):
    return strict_json(Path(path).read_bytes())


def timestamp(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(result.tzinfo is not None, "Evidence timestamps require timezones")
    return result


def canonical_path(root, name):
    value = PurePosixPath(name)
    require(bool(name) and value.as_posix() == name and not value.is_absolute() and
            ".." not in value.parts and "\\" not in name, "Unsafe evidence path")
    path = root / name
    require(path.resolve().is_relative_to(root.resolve()) and not path.is_symlink(),
            "Evidence path escapes its snapshot")
    return path


def bounded_archive(path):
    """Return bounded in-memory regular files, never ZIP-extract arbitrary paths."""
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        require(len(entries) <= 100 and sum(item.file_size for item in entries) <= 64 * 1024 * 1024,
                "Excessive ZIP contents")
        require(len({item.filename for item in entries}) == len(entries), "Duplicate ZIP member")
        files = {}
        for item in entries:
            name = PurePosixPath(item.filename)
            require(name.as_posix() == item.filename and not name.is_absolute() and ".." not in name.parts and
                    "\\" not in item.filename and not stat.S_ISLNK(item.external_attr >> 16) and
                    not item.is_dir() and item.file_size <= 16 * 1024 * 1024, "Unsafe or excessive ZIP member")
            files[item.filename] = archive.read(item)  # CRC checked by zipfile.
            if item.filename.endswith(".json"):
                strict_json(files[item.filename])
        return files


def source_provenance(run, artifact, jobs):
    require(ARTIFACT_ANCHOR is not None, "First-run artifact has not yet been anchored")
    require(run["id"] == FIRST_RUN_ID and run["head_sha"] == SUITE_COMMIT and run["path"] == WORKFLOW and
            run["run_attempt"] == 1 and run["run_number"] == 1 and run["event"] == "pull_request",
            "Expected the first attempt of the original suite-publication run")
    require(run["repository"]["full_name"] == "kotenev/keum-3d-vr" and run["status"] == "completed" and
            run["conclusion"] in {"success", "failure", "cancelled", "timed_out"}, "Original run is not complete")
    require((artifact["id"], artifact["size_in_bytes"], artifact["digest"]) ==
            (ARTIFACT_ANCHOR["id"], ARTIFACT_ANCHOR["size_bytes"], "sha256:" + ARTIFACT_ANCHOR["sha256"]),
            "Original GitHub artifact identity differs")
    require(artifact["name"] == "new-isolated-author-rag-evaluation" and
            artifact["workflow_run"]["id"] == FIRST_RUN_ID and
            artifact["workflow_run"]["head_sha"] == SUITE_COMMIT, "Artifact belongs to another run or suite")
    require(len(jobs) == 1 and jobs[0]["run_id"] == FIRST_RUN_ID and jobs[0]["name"] == "frozen-evaluation" and
            jobs[0]["status"] == "completed", "Incomplete original job provenance")
    require(run["conclusion"] != "success" or jobs[0]["conclusion"] == "success",
            "Successful workflow contradicts its sole job conclusion")
    require(run["conclusion"] == ARTIFACT_ANCHOR["workflow_conclusion"] and
            jobs[0]["conclusion"] == ARTIFACT_ANCHOR["job_conclusion"],
            "Observed first workflow or job conclusion changed")
    return {"run_id": FIRST_RUN_ID, "run_attempt": 1, "publication_commit": SUITE_COMMIT,
            "workflow_conclusion": run["conclusion"], "job_conclusion": jobs[0]["conclusion"],
            "artifact_id": artifact["id"], "artifact_sha256": ARTIFACT_ANCHOR["sha256"]}


def inspect_files(files):
    suite = {name: files[SUITE + "/" + name] for name in SUITE_FILES}
    protocol, seal = strict_json(suite["protocol.json"]), strict_json(suite["seal.json"])
    require(protocol["schema"] == "keum.frozen-rag-protocol.v1" and
            protocol["baseline_commit"] == BASELINE_COMMIT and protocol["case_count"] == 60 and
            protocol["independent_human_validation"] is False, "Original frozen protocol changed")
    require(seal["schema"] == "keum.frozen-rag-seal.v1" and seal["evaluation_started"] is False and
            seal["implementer_had_seen_cases_at_seal"] is False and seal["independent_human_validation"] is False,
            "The original pre-inference seal or declared scope changed")
    expected_names = set(SUITE_FILES) - {"seal.json"}
    require(set(seal["files_sha256"]) == expected_names and
            seal["files_sha256"] == {name: sha(suite[name]) for name in expected_names} and
            seal["harness_sha256"] == protocol["harness_sha256"], "Original sealed suite bytes changed")
    require(sha(suite["author-catalog.json"]) == protocol["author_packet_sha256"], "Author packet binding changed")
    report_bytes = files.get(INFERENCE + "live.json")
    summary_bytes = files.get(INFERENCE + "summary.json")
    report = strict_json(report_bytes) if report_bytes is not None else None
    summary = strict_json(summary_bytes) if summary_bytes is not None else None
    if summary is not None:
        require(summary["schema"] == "keum.frozen-rag-run.v1" and summary["baseline_commit"] == BASELINE_COMMIT and
                summary["seal_sha256"] == sha(suite["seal.json"]) and summary["independent_human_validation"] is False,
                "Original run summary identity or seal changed")
        require(timestamp(seal["sealed_at"]) < timestamp(summary["started_at"]) <= timestamp(summary["finished_at"]),
                "Inference chronology does not follow the original seal")
        outputs = {name.removeprefix(INFERENCE): data for name, data in files.items()
                   if name.startswith(INFERENCE) and name != INFERENCE + "summary.json"}
        require(summary["files_sha256"] == {name: sha(data) for name, data in outputs.items()},
                "Captured inference output binding differs")
        require(type(summary["exit_code"]) is int and summary["status"] in {"passed", "failed"},
                "Unsupported inference exit status")
        if report is not None:
            require(summary["case_count"] == report["case_count"] and summary["raw_model"] == report["selection_quality"] and
                    summary["pipeline"] == report["end_to_end_quality"] and summary["retrieval"] == report["retrieval"] and
                    summary["gate_failures"] == report["gate_failures"], "Summary differs from complete model report")
            expected_status = "passed" if summary["exit_code"] == 0 and report["gates_passed"] is True else "failed"
            require(summary["status"] == expected_status, "Inference summary overstates its result")
        else:
            require(summary["status"] == "failed", "Missing live report cannot certify successful inference")
    observed_name = INFERENCE + "observed-model-metadata.json"
    if report is not None:
        require(observed_name in files, "A live report requires observed runtime model metadata")
        observed = strict_json(files[observed_name])
        chosen = [item for item in observed["models"] if item.get("name") == protocol["model"]]
        require(len(chosen) == 1 and chosen[0]["digest"] == protocol["model_digest"], "Observed model digest differs")
        require(report["model_identity"]["name"] == protocol["model"] and
                report["model_identity"]["digest"] == protocol["model_digest"], "Reported model identity differs")
        require(report["benchmark_file_sha256"] == sha(suite["benchmark.json"]), "Evaluated benchmark bytes differ")
    return {"suite_bytes": suite, "protocol": protocol, "seal": seal, "summary": summary, "report": report}


REPLAY_PROGRAM = r'''
import hashlib, json, pathlib, sys
base, output, live_path, observed_path = map(pathlib.Path, sys.argv[1:])
sys.path.insert(0, str(base))
sys.path.insert(0, str(base / "concept_engine"))
def deny_execution(event, args):
    if event.startswith("socket.") or event in {"subprocess.Popen", "os.system", "os.posix_spawn", "os.posix_spawnp"}:
        raise RuntimeError("Network and child-process execution are forbidden during recorded-response replay")
sys.addaudithook(deny_execution)
from validation import frozen_rag, rag_regression
from knowledge_service import blinded_suite
from knowledge_service.evaluation_acceptance import verify_report
from evaluate_selection import IMPLEMENTATION_FILES, build, model_identity
package = pathlib.Path("data/isolated_rag_2026-12-06")
rag_regression.verify_manifest(base)
protocol = frozen_rag.check_package(package, root=base)
graph = build()
blinded_suite.verify(base, base / package / "intake.json", graph)
result = {"sealed_inputs_reverified": True, "recorded_response_replay": None,
          "new_model_inference": False, "network_and_child_process_calls_allowed": False}
if live_path.is_file():
    report = json.loads(live_path.read_text(encoding="utf-8"))
    benchmark = json.loads((base / package / "benchmark.json").read_text(encoding="utf-8"))
    hash_file = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    implementation = {name: hash_file(base / "concept_engine" / name) for name in IMPLEMENTATION_FILES}
    inputs = {name: hash_file(base / name) for name in ("data/catalog.json", "data/references.json")}
    if report.get("implementation_sha256") != implementation or report.get("input_files_sha256") != inputs:
        raise ValueError("Live report implementation or canonical source hashes differ from frozen baseline")
    if report.get("benchmark_file_sha256") != hash_file(base / package / "benchmark.json"):
        raise ValueError("Live report benchmark hash differs from sealed input")
    observed = json.loads(observed_path.read_text(encoding="utf-8"))
    if report.get("model_identity") != model_identity(observed, protocol["model"]):
        raise ValueError("Reported identity differs from observed runtime metadata")
    result["recorded_response_replay"] = verify_report(report, benchmark, graph, protocol["thresholds"], protocol["retrieval"])
output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
'''


def snapshot_baseline(baseline, destination):
    """Materialize committed regular files only; exclude all ignored/untracked code."""
    baseline = Path(baseline).resolve()
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=baseline, text=True).strip()
    require(head == BASELINE_COMMIT, "An immutable checkout of the original baseline is required")
    clean = subprocess.run(["git", "diff", "--quiet", "HEAD", "--"], cwd=baseline)
    require(clean.returncode == 0, "Frozen baseline has tracked modifications")
    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryFile() as output:
        subprocess.run(["git", "--no-replace-objects", "archive", "--format=tar", BASELINE_COMMIT],
                       cwd=baseline, stdout=output, check=True, timeout=60)
        output.seek(0)
        with tarfile.open(fileobj=output) as archive:
            members = archive.getmembers()
            require(len(members) <= 20000 and sum(item.size for item in members) <= 256 * 1024 * 1024,
                    "Excessive committed baseline archive")
            seen = set()
            for member in members:
                name = member.name.rstrip("/") if member.isdir() else member.name
                require(name not in seen and (member.isdir() or member.isreg()),
                        "Duplicate or nonregular committed baseline entry")
                seen.add(name)
                path = canonical_path(destination, name)
                if member.isdir():
                    path.mkdir(parents=True, exist_ok=True)
                else:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with archive.extractfile(member) as source, path.open("xb") as handle:
                        handle.write(source.read())
    return destination


def replay_baseline(baseline, inspected, files):
    with tempfile.TemporaryDirectory(prefix="keum-first-rag-replay-") as temporary:
        temporary = Path(temporary)
        snapshot = snapshot_baseline(baseline, temporary / "baseline")
        protocol = inspected["protocol"]
        bindings = {protocol["implementation_manifest"]: protocol["implementation_manifest_sha256"],
                    "validation/frozen_rag.py": protocol["harness_sha256"],
                    **protocol["harness_dependencies_sha256"]}
        for name, expected in bindings.items():
            require(sha(canonical_path(snapshot, name).read_bytes()) == expected, "Frozen baseline source hash differs")
        for name, data in inspected["suite_bytes"].items():
            path = canonical_path(snapshot, SUITE + "/" + name)
            require(not path.exists(), "Pre-authoring baseline unexpectedly contains the later suite")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as handle:
                handle.write(data)
        output, live, observed = (temporary / name for name in ("replay.json", "live.json", "observed-model-metadata.json"))
        if inspected["report"] is not None:
            live.write_bytes(files[INFERENCE + "live.json"])
            observed.write_bytes(files[INFERENCE + "observed-model-metadata.json"])
        command = [sys.executable, "-I", "-B", "-X", "pycache_prefix=" + str(temporary / "pycache"),
                   "-c", REPLAY_PROGRAM, str(snapshot), str(output), str(live), str(observed)]
        completed = subprocess.run(command, cwd=snapshot, text=True, encoding="utf-8",
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)
        require(completed.returncode == 0 and output.is_file(), "Frozen baseline replay failed: " + completed.stdout[-4000:])
        return read(output)


def original_outcome(inspected, replay, provenance):
    report, summary = inspected["report"], inspected["summary"]
    quality = "not_evaluated" if report is None else "passed" if report["gates_passed"] is True else "failed"
    if report is not None:
        require(type(report["gates_passed"]) is bool and
                replay["recorded_response_replay"]["gates_passed"] is report["gates_passed"],
                "Original quality outcome differs from exact baseline replay")
    if provenance["workflow_conclusion"] == "success":
        require(summary is not None and summary["status"] == "passed" and quality == "passed",
                "Successful workflow has no successful original model report")
    return {"original_gate_status": quality, "original_workflow_conclusion": provenance["workflow_conclusion"],
            "original_inference_exit_code": summary["exit_code"] if summary else None,
            "original_summary_present": summary is not None,
            "original_complete_report_present": report is not None,
            "original_case_count": report["case_count"] if report else None,
            "original_gate_failures": report["gate_failures"] if report else None,
            "recorded_response_replay": replay["recorded_response_replay"],
            "independent_human_validation": False,
            "original_evaluation_role": "AI_isolated_author_against_pre_authoring_frozen_commit",
            "isolation_assurance": "operator_attestation_not_independently_verified",
            "later_exposed_reruns_replace_first_result": False}


def audit_contents(package, baseline):
    package = Path(package).resolve()
    run = read(package / "github-run.json")
    artifacts = read(package / "github-artifacts.json")["artifacts"]
    require(len(artifacts) == 1, "Expected one original evaluation artifact")
    provenance = source_provenance(run, artifacts[0], read(package / "github-jobs.json")["jobs"])
    archive_path = package / "artifact.zip"
    require(archive_path.stat().st_size == ARTIFACT_ANCHOR["size_bytes"] and
            sha(archive_path.read_bytes()) == ARTIFACT_ANCHOR["sha256"], "Original GitHub artifact bytes changed")
    files = bounded_archive(archive_path)
    for name in ("summary.json", "live.json", "observed-model-metadata.json"):
        member = INFERENCE + name
        local = package / name
        require((member in files) == local.is_file(), "Retained inference report presence differs from original ZIP")
        if member in files:
            require(local.read_bytes() == files[member], "Retained inference report differs from original ZIP")
    log_inventory = read(package / "job-log-inventory.json")
    with gzip.open(package / "github-job.log.gz", "rb") as source:
        decoded_log = source.read(8 * 1024 * 1024 + 1)
    require(len(decoded_log) <= 8 * 1024 * 1024 and len(decoded_log) == log_inventory["uncompressed_size_bytes"] and
            sha(decoded_log) == log_inventory["uncompressed_sha256"], "Decoded original job log differs")
    inspected = inspect_files(files)
    require(timestamp(inspected["seal"]["sealed_at"]) < timestamp(run["created_at"]),
            "First workflow did not follow suite sealing")
    replay = replay_baseline(baseline, inspected, files)
    outcome = original_outcome(inspected, replay, provenance)
    return {"schema": "keum.frozen-rag-first-run-audit.v1", "status": "original_evidence_verified",
            "baseline_commit": BASELINE_COMMIT, "suite_publication_commit": SUITE_COMMIT,
            "source": provenance, "original_result": outcome, "member_count": len(files),
            "archive_member_sha256": {name: sha(data) for name, data in sorted(files.items())},
            "new_model_inference": False, "new_independent_evaluation": False,
            "scope": "Exact original artifact, sealed inputs and recorded-response replay against original code; original gate failure remains failure, and subsequent exposed runs cannot replace it."}


def verify(package, baseline):
    package = Path(package).resolve()
    manifest = read(package / "manifest.json")
    require(manifest["schema"] == "keum.frozen-rag-first-run-archive.v1" and
            manifest["baseline_commit"] == BASELINE_COMMIT and manifest["suite_publication_commit"] == SUITE_COMMIT,
            "Unsupported first-run evidence manifest")
    hashes = manifest["files_sha256"]
    actual = {path.relative_to(package).as_posix() for path in package.rglob("*") if path.is_file()}
    require(actual == set(hashes) | {"manifest.json"}, "Missing or unexpected archive snapshot file")
    for name, expected in hashes.items():
        require(sha(canonical_path(package, name).read_bytes()) == expected, "Archive snapshot file changed: " + name)
    result = audit_contents(package, baseline)
    require(result["original_result"] == manifest["original_result"] and
            result["archive_member_sha256"] == manifest["archive_member_sha256"],
            "Manifest outcome or member inventory differs from original evidence")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("verify",))
    parser.add_argument("--package", type=Path, default=DEFAULT_PACKAGE)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--require-original-gates", action="store_true")
    args = parser.parse_args(argv)
    result = verify(args.package, args.baseline)
    text = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if args.output:
        require(not args.output.resolve().is_relative_to(args.package.resolve()), "Keep the original archive snapshot immutable")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text, end="")
    return int(args.require_original_gates and result["original_result"]["original_gate_status"] != "passed")


if __name__ == "__main__":
    raise SystemExit(main())
