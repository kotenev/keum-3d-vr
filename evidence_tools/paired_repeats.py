"""Reproduce the registered six-block experiment, including exact policy replay.

Original ZIPs, the preregistered auditor and original source checkouts are inputs.
No inference, new gold, post-hoc acceptance gate or human attestation is created.
The separate original single-host experiment is deliberately not fulfilled here.
"""
from __future__ import annotations

import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import subprocess
import sys

from evidence_tools.bundle import archive_members, git_bytes, read, require, safe_path, sha, timestamp

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "data/selector_completion_2026-12-11/repeats"
RUN = 48053434229
HARNESS = "500ebbebc2f14ddde4db50c5eb7ec9fc1e74aeff"
SOURCES = {"baseline": "9cc4f8b27161720d45e0638bfa0546e776990767",
           "candidate": "2c006819d2adb93c87b1c84e4ff1c40c4566c1c9"}
ARTIFACTS = {0: 16164481438, 1: 16168855277, 2: 16176298037,
             3: 16175841483, 4: 16177035441, 5: 16176136450, 6: 16172126043}
# Observed GitHub digests are independent of each mutable saved metadata record.
ARTIFACT_SHA256 = {
    16164481438: "4891fca37575a7d4298ad3dd32175b76936630ad0f18a0571c3bcf30e27a2326",
    16168855277: "08590369535b27b722aca1ec86853bccd7ba4eaa168d0571137377fc0d48f659",
    16176298037: "2164b5ca1f4d99966b9700722f15febf005dbe9f30543c358829fe57501b0c08",
    16175841483: "5c3de5768bc1a2c6a5717b583ef59b430754e66f48e58265bd53ef6251b61e38",
    16177035441: "5f6a3f47edfd164bdd7fada8ff4c72100170cf334142ec5ea6ff71ed624414d8",
    16176136450: "d57c093e29b8fa7e0a80d892fc9f9bfd6578f38fe54fcb2772c80592c1851f84",
    16172126043: "033b2f57bbea8e25227c57e239cbf75cf5b17a5b9947929d25be2b045964161c",
}
BENCHMARKS = {
    "bilingual_2026_12_04": "data/isolated_rag_2026-12-04/benchmark.json",
    "isolated_2026_12_06": "data/isolated_rag_2026-12-06/benchmark.json",
    "fixture": "data/rag_selection_benchmark_current.json",
    "holdout": "data/rag_selection_holdout_2026-12-03.json",
    "challenge": "data/rag_selection_challenge_2026-12-03.json",
}


def write_new(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def verify_artifact(artifact, metadata, run, jobs):
    """An artifact must match bytes, run, head and the observed job time interval."""
    require(metadata["id"] in ARTIFACTS.values(), "Unregistered artifact ID")
    require(metadata["workflow_run"]["id"] == run["id"] == RUN and
            metadata["workflow_run"]["head_sha"] == run["head_sha"] == HARNESS,
            "Artifact run or immutable source differs")
    raw = Path(artifact).read_bytes()
    require(len(raw) == metadata["size_in_bytes"] and
            "sha256:" + sha(raw) == metadata["digest"], "Artifact bytes differ from GitHub digest")
    require(sha(raw) == ARTIFACT_SHA256[metadata["id"]],
            "Artifact bytes or metadata were rebound away from the original observed digest")
    created = timestamp(metadata["created_at"])
    block = next(block for block, aid in ARTIFACTS.items() if aid == metadata["id"])
    job_name = "Bind all six blocks before inference" if block == 0 else f"Complete paired block {block}"
    matching = [job for job in jobs if job["name"] == job_name]
    require(len(matching) == 1, "Missing or duplicate artifact's corresponding job")
    require(timestamp(matching[0]["started_at"]) <= created <= timestamp(matching[0]["completed_at"]),
            "Artifact falls outside its corresponding observed job attempt")
    return archive_members(artifact)


def verify_inputs(package=PACKAGE):
    package = Path(package).resolve()
    run = read(package / f"runs/{RUN}/run.json")
    payload = read(package / f"runs/{RUN}/jobs-raw.json")
    jobs = payload["jobs"] if isinstance(payload, dict) else payload
    require(run["repository"]["full_name"] == "kotenev/keum-3d-vr" and run["id"] == RUN and
            run["head_sha"] == HARNESS and run["run_attempt"] == run["run_number"] == 1 and
            run["status"] == "completed" and run["conclusion"] == "success",
            "The registered original workflow identity differs")
    require(len(jobs) == 7 and len({job["id"] for job in jobs}) == 7 and
            all(job["run_id"] == RUN and job["head_sha"] == HARNESS and job["run_attempt"] == 1 and
                job["status"] == "completed" and
                job["conclusion"] == "success" for job in jobs), "Incomplete original job evidence")
    require({int(p.name) for p in (package / "artifacts").iterdir()} == set(ARTIFACTS.values()),
            "Missing or additional experiment artifact")
    loaded, inventory = {}, []
    for block, aid in ARTIFACTS.items():
        directory = package / "artifacts" / str(aid)
        metadata = read(directory / "metadata.json")
        require(metadata["id"] == aid, "Artifact directory identity differs")
        expected_name = (f"selector-v11-blocked-preregistration-{RUN}-attempt-1" if block == 0 else
                         f"selector-v11-paired-block-{block}-{RUN}-attempt-1")
        require(metadata["name"] == expected_name, "Artifact block label differs")
        members = verify_artifact(directory / "artifact.zip", metadata, run, jobs)
        observed = [{"path": name, "size": len(raw), "sha256": sha(raw)} for name, raw in members.items()]
        require(read(directory / "members.json") == observed, "Original member inventory differs")
        loaded[block] = members
        inventory.append({"block": block, "artifact_id": aid, "sha256": metadata["digest"],
                          "members": len(members), "size_bytes": metadata["size_in_bytes"]})
    registration = json.loads(loaded[0]["series-registration.json"])
    for block in range(1, 7):
        require(loaded[block]["execution/series-registration.json"] == loaded[0]["series-registration.json"],
                "A block used a different shared preregistration")
        require(loaded[block]["execution/harness-manifest.json"] == loaded[0]["harness-manifest.json"],
                "A block used a different harness")
        reg = json.loads(loaded[block]["execution/block-registration.json"])
        require(reg["block"] == block and reg["github"]["GITHUB_RUN_ID"] == str(RUN) and
                reg["github"]["GITHUB_SHA"] == HARNESS, "Block registration differs from observed GitHub run")
        matching = [job for job in jobs if job["name"] == f"Complete paired block {block}"]
        require(len(matching) == 1, "Missing or duplicate observed block job")
        ledger = json.loads(loaded[block]["execution/block-ledger.json"])
        for attempt in ledger["attempts"]:
            require(timestamp(matching[0]["started_at"]) <= timestamp(attempt["started_at"]) <=
                    timestamp(attempt["finished_at"]) <= timestamp(matching[0]["completed_at"]),
                    "Attempt is outside its actual job interval")
    logs = []
    for job in jobs:
        path = package / f"runs/{RUN}/job-{job['id']}.log.gz"
        raw = gzip.decompress(path.read_bytes())
        require(HARNESS.encode() in raw, "Harness checkout is absent from the job log")
        logs.append({"job_id": job["id"], "decoded_sha256": sha(raw), "bytes": len(raw)})
    return loaded, {"schema": "keum.paired-block-input-audit.v1", "run_id": RUN,
                    "head_sha": HARNESS, "artifacts": inventory, "jobs": logs,
                    "shared_registration_sha256": sha(loaded[0]["series-registration.json"]),
                    "original_zip_bytes_verified": True, "new_model_inference": False}


def verify_checkout(root, commit):
    root = Path(root).resolve()
    require(git_bytes(root, "rev-parse", "HEAD").decode().strip() == commit, "Wrong historical checkout")
    require(not git_bytes(root, "status", "--porcelain", "--untracked-files=normal"),
            "Historical source checkout is not clean")


REPLAY_PROGRAM = r'''
import hashlib,json,os,pathlib,sys
base,tasks_path,out=map(pathlib.Path,sys.argv[1:])
sys.path[:0]=[str(base),str(base/'concept_engine')]
def deny(event,args):
    if event.startswith('socket.') or event in {'subprocess.Popen','os.system','os.posix_spawn','os.posix_spawnp','os.fork','os.forkpty','os.exec'}:
        raise RuntimeError('Network and process creation forbidden during recorded-response replay')
sys.addaudithook(deny)
for key in list(os.environ):
    if key.startswith('KEUM_'): del os.environ[key]
from evaluate_selection import build,IMPLEMENTATION_FILES
from knowledge_service.evaluation_acceptance import verify_report
read=lambda p:json.loads(pathlib.Path(p).read_bytes())
hashfile=lambda p:hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
tasks=read(tasks_path);graph=build();results=[]
source={name:hashfile(base/'concept_engine'/name)for name in IMPLEMENTATION_FILES}
for task in tasks:
    report=read(task['path']);benchmark=read(base/task['benchmark'])
    if report['implementation_sha256'] != source: raise ValueError('Original source implementation differs')
    if report['benchmark_file_sha256'] != hashfile(base/task['benchmark']): raise ValueError('Original benchmark differs')
    if report['input_files_sha256'] != {n:hashfile(base/n)for n in report['input_files_sha256']}: raise ValueError('Original canonical inputs differ')
    result=verify_report(report,benchmark,graph,task['gates'],task['retrieval'])
    residuals=[{'id':row['id'],'query':row['query'],'expected_ids':row['expected_ids'],
                'selected_ids':row['selected_ids'],'effective_selected_ids':row['effective_selected_ids'],
                'raw_response':row['selector_response'],'policy':row['selection_policy']}
               for row in report['cases'] if row['end_to_end_scores']['exact_match']!=1]
    results.append({'run_id':task['run_id'],'suite':task['suite'],'arm':task['arm'],
                    'source_report_sha256':hashfile(task['path']),**result,'pipeline_residuals':residuals})
if source != {name:hashfile(base/'concept_engine'/name)for name in IMPLEMENTATION_FILES}: raise ValueError('Source drift during replay')
out.write_text(json.dumps({'reports':results,'new_model_inference':False,'network_and_process_calls_allowed':False},ensure_ascii=False,indent=2)+'\n')
'''


def run_replay(source, tasks, output):
    task_path = output / "tasks.json"
    write_new(task_path, tasks)
    command = [sys.executable, "-I", "-B", "-c", REPLAY_PROGRAM,
               str(source), str(task_path), str(output / "replay.json")]
    result = subprocess.run(command, cwd=source, text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, timeout=600)
    (output / "replay.log").write_text(result.stdout, encoding="utf-8")
    require(result.returncode == 0 and (output / "replay.json").is_file(),
            "Exact source replay failed: " + result.stdout[-3000:])
    return read(output / "replay.json")


def verify_replay_counts(audit, replays):
    original = {row["run_id"]: row for row in audit["attempts"]}
    results = [row for replay in replays.values() for row in replay["reports"]]
    require(len(results) == len(original) == 60 and len({row["run_id"] for row in results}) == 60,
            "Exact replay omitted or duplicated a registered attempt")
    for row in results:
        before = original[row["run_id"]]
        require((row["arm"], row["suite"]) == (before["arm"], before["suite"]), "Replay changed attempt identity")
        for after_key, before_key in (("case_count", "case_count"), ("raw_exact_count", "raw_exact"),
                                      ("raw_completed_count", "raw_completed"),
                                      ("pipeline_exact_count", "pipeline_exact"), ("gates_passed", "gates_passed")):
            require(row[after_key] == before[before_key], "Exact replay differs from preregistered audit: " + after_key)
    return {"validated_reports": len(results), "case_observations": sum(row["case_count"] for row in results),
            "completed_model_responses": sum(row["raw_completed_count"] for row in results),
            "all_original_gates_passed": all(row["gates_passed"] for row in results),
            "pipeline_residuals_by_arm": {arm: dict(Counter(case["id"] for row in replays[arm]["reports"]
                                               for case in row["pipeline_residuals"])) for arm in SOURCES},
            "new_model_inference": False, "new_independent_observations": 0,
            "independent_human_validation": False, "original_same_host_experiment_fulfilled": False}


def audit(package, baseline, candidate, output):
    package, output = Path(package).resolve(), Path(output).resolve()
    require(not output.exists() and not output.is_relative_to(package), "Use a new output directory outside the archive")
    sources = {"baseline": Path(baseline).resolve(), "candidate": Path(candidate).resolve()}
    for arm, source in sources.items():
        verify_checkout(source, SOURCES[arm])
    loaded, inputs = verify_inputs(package)
    output.mkdir(parents=True)
    write_new(output / "input-audit.json", inputs)
    extracted = {}
    for block, members in loaded.items():
        destination = output / "extracted" / str(block)
        for name, raw in members.items():
            path = safe_path(destination, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        extracted[block] = destination
    harness = extracted[0] / "harness"
    manifest_path = harness / "experiments/selector_v11_blocked/manifest.json"
    manifest_path.write_bytes(loaded[0]["harness-manifest.json"])
    manifest = read(manifest_path)
    for name in manifest["files_sha256"]:
        require((harness / name).read_bytes() == git_bytes(sources["candidate"], "show", HARNESS + ":" + name),
                "Preregistered harness differs from its immutable Git source")
    original = read(sources["candidate"] / "data/selector_v11_experiments_2026-12-08/repeat-plan.json")
    command = [sys.executable, "-B", str(harness / "experiments/selector_v11_blocked/driver.py"),
               "--baseline", str(sources["baseline"]), "--candidate", str(sources["candidate"]),
               "--out", str(output / "registered-audit"), "--audit-blocks",
               *[str(extracted[block] / "execution") for block in range(1, 7)]]
    completed = subprocess.run(command, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=600)
    (output / "registered-audit.log").write_text(completed.stdout, encoding="utf-8")
    require(completed.returncode in (0, 1) and (output / "registered-audit/series-audit.json").is_file(),
            "Original registered auditor rejected evidence: " + completed.stdout[-3000:])
    series = read(output / "registered-audit/series-audit.json")
    tasks = {arm: [] for arm in SOURCES}
    for block in range(1, 7):
        execution = extracted[block] / "execution"
        for row in read(execution / "block-ledger.json")["attempts"]:
            require(row.get("report") is not None, "Missing report remains an incomplete exact replay")
            contract = original["suites"][row["suite"]]["contract"]
            tasks[row["arm"]].append({"run_id": row["run_id"], "arm": row["arm"], "suite": row["suite"],
                "path": str(safe_path(execution, row["report"]["path"])), "benchmark": BENCHMARKS[row["suite"]],
                "gates": contract["configured_gates"], "retrieval": contract["retrieval_mode"]})
    replays = {arm: run_replay(source, tasks[arm], output / (arm + "-replay")) for arm, source in sources.items()}
    report = {"schema": "keum.paired-block-completion-audit.v1", "status": "verified",
              "source_commits": SOURCES, "input_evidence": inputs,
              "preregistered_status": series["status"], "totals": series["totals"],
              "block_deltas": series["block_deltas"],
              "descriptive_block_delta_summary": series["descriptive_block_delta_summary"],
              "exact_source_replay": verify_replay_counts(series, replays),
              "new_model_inference": False, "policy_replay_verified": True,
              "original_same_host_experiment_fulfilled": False, "new_bilingual_holdout_evaluated": False,
              "independent_human_validation": False, "significance_testing_performed": False}
    for arm, source in sources.items():
        verify_checkout(source, SOURCES[arm])
    write_new(output / "completion.json", report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, default=PACKAGE)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--candidate", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--verify-inputs-only", action="store_true")
    args = parser.parse_args(argv)
    if args.verify_inputs_only:
        result = verify_inputs(args.package)[1]
    else:
        parser.error("--baseline, --candidate and --output are required") if not all(
            (args.baseline, args.candidate, args.output)) else None
        result = audit(args.package, args.baseline, args.candidate, args.output)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
