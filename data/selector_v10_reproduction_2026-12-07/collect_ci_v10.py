"""Collect the actual v10 CI observations; never invent missing run evidence.

No credentials are read. Remote operations are read-only. Complete original ZIPs,
API responses, and decoded logs are retained; summaries never replace originals.

Before use, create ci_v10_config.json beside this script with:
  {"head_sha": "<40 lowercase hex>", "checkout_sha": "<40 lowercase hex>",
   "runs": {"concept": <run_id>, "reconstruction": <run_id>,
            "mkdocs": <run_id>, "lean": <run_id>, "offline-webxr": <run_id>,
            "first-isolated-replay": <run_id>, "evidence-audit": <run_id>,
            "rag": <run_id>, "integration": <run_id>,
            "complete-preserved-evidence": <run_id>}}
An optional repository must equal kotenev/keum-3d-vr. Additional explicit
run groups may be added to runs, with unique positive run IDs. All sources
must share the same evaluated head and actual merge checkout. No real IDs are supplied by
this adapter. --config selects another configuration file. Importing the module
does not load configuration, contact a server, or change evidence.

Commands retain the v7 interface: metadata [groups...], download manifest.json,
ingest-logs manifest.json, assemble. Download manifests contain group/id/url;
log manifests contain group/id/input (the saved connector response JSON).
Completed API responses may be preloaded byte-for-byte from GitHub connector
fetch structuredContent.content into <group>/github-run.json, github-jobs.json,
and github-artifacts.json under ci_audit_v10. metadata then uses those originals
without another public API request. metadata/checkout-commit.json supports the
same preload for the exact checkout commit. Never substitute connector wrappers
or reconstructed JSON for the original API response text.
assemble preserves originals even when report execution failed. It writes no
complete bundle unless all required reports and runtime files are available and
execution records can be replayed. A separate ci_v10_collection_status.json
describes gaps. A ready bundle still needs the exact-source evidence_tools audit;
collector readiness does not claim model quality, browser success, or full audit.
"""
import argparse
import concurrent.futures
import gzip
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import urllib.request

REPO = "kotenev/keum-3d-vr"
HEAD = CHECKOUT = None
ROOT = Path(__file__).resolve().parent
PACKAGE = ROOT / "ci_audit_v10"
WORKTREE = Path("/workspace/scratch/a53802c5accc/keum-3d-vr")
STATUS = ROOT / "ci_v10_collection_status.json"
GROUPS = ("concept", "reconstruction", "mkdocs", "lean", "offline-webxr",
          "first-isolated-replay", "evidence-audit", "rag", "integration",
          "complete-preserved-evidence")
RUNS = {}
HISTORICAL = ("v5", "v6", "v7", "v8", "v9")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def configure(path):
    global HEAD, CHECKOUT, RUNS
    value = read(Path(path))
    require(isinstance(value, dict) and value.get("repository", REPO) == REPO,
            "Configuration must identify the expected repository")
    require(all(isinstance(value.get(key), str) and re.fullmatch(r"[0-9a-f]{40}", value[key])
                for key in ("head_sha", "checkout_sha")), "Configuration needs real, complete head and checkout SHAs")
    runs = value.get("runs")
    require(isinstance(runs, dict) and set(GROUPS).issubset(runs) and
            all(isinstance(group, str) and re.fullmatch(r"[a-z][a-z0-9-]*", group) for group in runs) and
            all(type(item) is int and item > 0 for item in runs.values()) and len(set(runs.values())) == len(runs),
            "Configuration requires the ten core sources and distinct actual workflow run IDs; optional additional groups must be explicit")
    HEAD, CHECKOUT = value["head_sha"], value["checkout_sha"]
    RUNS = {group: runs[group] for group in (*GROUPS, *sorted(set(runs) - set(GROUPS)))}
    return value


def retain(path, raw):
    """An existing original is immutable, including across collector retries."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        require(path.is_file() and path.read_bytes() == raw, "Refusing to overwrite retained evidence: " + str(path))
    else:
        path.write_bytes(raw)

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def read(path):
    return json.loads(path.read_bytes())

def write(path, value):
    retain(path, (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8"))

def acquire_api(relative, destination):
    url = "https://api.github.com/repos/" + REPO + "/" + relative
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "keum-evidence-collector"})
    with urllib.request.urlopen(request, timeout=30) as response:
        raw = response.read(16 * 1024 * 1024 + 1)
        if len(raw) > 16 * 1024 * 1024:
            raise ValueError("Oversized API response")
        value = json.loads(raw)
    # Keep every original API observation if a pending run is refreshed. Once
    # bundle.json exists, the collected package is immutable.
    if destination.exists() and destination.read_bytes() != raw:
        require(not (PACKAGE / "bundle.json").exists(), "Cannot refresh an assembled evidence package")
        old = destination.read_bytes()
        retain(destination.parent / "observations" / (destination.stem + "." + sha(old) + ".json"), old)
        destination.write_bytes(raw)
    else:
        retain(destination, raw)
    return value

def metadata(group):
    require(group in RUNS, "Unknown configured workflow group: " + str(group))
    directory = PACKAGE / group
    run_path = directory / "github-run.json"
    run = read(run_path) if run_path.exists() else acquire_api(f"actions/runs/{RUNS[group]}", run_path)
    if run["status"] != "completed":
        run = acquire_api(f"actions/runs/{RUNS[group]}", run_path)
    require(run["id"] == RUNS[group] and run["head_sha"] == HEAD and run["status"] == "completed",
            "The configured source run has not completed at the expected head: " + group)
    values = {}
    for kind in ("jobs", "artifacts"):
        path = directory / f"github-{kind}.json"
        values[kind] = read(path) if path.exists() else acquire_api(f"actions/runs/{RUNS[group]}/{kind}?per_page=100", path)
        require(len(values[kind][kind]) == values[kind]["total_count"], "Additional API page required for " + group + "/" + kind)
    require(all(j["status"] == "completed" for j in values["jobs"]["jobs"]), "Incomplete job observation: " + group)
    return {"group": group, "run_id": run["id"], "collection_status": "metadata_ready", "workflow_conclusion": run["conclusion"],
            "jobs": [{"id": j["id"], "name": j["name"], "log_present": (directory / f"job-{j['id']}.log.gz").exists()} for j in values["jobs"]["jobs"]],
            "artifacts": [{"id": a["id"], "name": a["name"], "size": a["size_in_bytes"], "zip_present": (directory / str(a["id"]) / "artifact.zip").exists()} for a in values["artifacts"]["artifacts"]]}

def download(manifest):
    def one(spec):
        group, artifact_id = spec["group"], spec["id"]
        require(group in RUNS and type(artifact_id) is int, "Artifact must belong to a configured workflow")
        matches = [a for a in read(PACKAGE / group / "github-artifacts.json")["artifacts"] if a["id"] == artifact_id]
        require(len(matches) == 1, "Artifact ID is absent or ambiguous in its original API observation")
        metadata = matches[0]
        require(metadata["workflow_run"]["id"] == RUNS[group] and metadata["workflow_run"]["head_sha"] == HEAD,
                "Artifact metadata belongs to another run or head")
        path = PACKAGE / group / str(artifact_id) / "artifact.zip"
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            raw = path.read_bytes()
        else:
            require(isinstance(spec.get("url"), str) and spec["url"].startswith("https://"), "Artifact download needs its original HTTPS URL")
            with urllib.request.urlopen(spec["url"], timeout=60) as response:
                raw = response.read(128 * 1024 * 1024 + 1)
        require(len(raw) == metadata["size_in_bytes"] and "sha256:" + sha(raw) == metadata["digest"], "Artifact original bytes differ")
        retain(path, raw)
        write(path.parent / "artifact-metadata.json", metadata)
        return {"group": group, "artifact_id": artifact_id, "collection_status": "retained", "bytes": len(raw), "sha256": sha(raw)}
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
        return list(executor.map(lambda spec: attempt(one, spec), read(manifest)))

def ingest_logs(manifest):
    results = []
    for spec in read(manifest):
        require(spec["group"] in RUNS and type(spec["id"]) is int, "Log must belong to a configured workflow")
        jobs = read(PACKAGE / spec["group"] / "github-jobs.json")["jobs"]
        require(sum(job["id"] == spec["id"] for job in jobs) == 1, "Log job ID is absent or ambiguous in its API observation")
        original = read(Path(spec["input"]))
        raw = original["structuredContent"]["content"].encode("utf-8")
        destination = PACKAGE / spec["group"] / f"job-{spec['id']}.log.gz"
        retain(destination, gzip.compress(raw, mtime=0))
        # A failed job may never reach checkout. Preserve its actual log first;
        # assemble will report that a complete exact-checkout audit is blocked.
        results.append({"group": spec["group"], "job_id": spec["id"], "collection_status": "retained",
                        "checkout_observed": CHECKOUT.encode() in raw, "size_bytes": len(raw), "sha256": sha(raw)})
    return results


def report_descriptors(member_index):
    """Describe original members only; missing matrix siblings remain blockers."""
    reports, problems = [], []

    def find(group, suffix, artifact_name=None):
        found = [dest for (g, n), (_, retained) in member_index.items()
                 if g == group and (artifact_name is None or n == artifact_name)
                 for dest, name in retained.items() if name == suffix or name.endswith("/" + suffix)]
        require(len(found) == 1, f"Expected one original member: {group}/{artifact_name or '*'}/{suffix}; found {len(found)}")
        return found[0]

    def add(name, build):
        try:
            reports.append(build())
        except (ValueError, KeyError, TypeError) as exc:
            problems.append({"stage": "report_descriptor", "report": name, "error": str(exc)})

    add("lean", lambda: {"name": "lean", "kind": "lean", "source": "lean", "path": find("lean", "report.json"),
        "coverage": find("lean", "coverage.json"), "axioms": find("lean", "report.axioms.jsonl"), "build_log": find("lean", "report.build.log")})
    add("webxr", lambda: {"name": "webxr", "kind": "webxr", "source": "offline-webxr", "path": find("offline-webxr", "webxr-smoke/report.json"),
        "captures": [find("offline-webxr", "webxr-smoke/" + scene + "-diagnostics.json") for scene in ("atlas", "knowledge")]})

    def graph_report():
        path = find("offline-webxr", "webxr-production-graph/report.json")
        return {"name": "webxr_graph", "kind": "webxr_graph", "source": "offline-webxr",
                "path": path, "directory": Path(path).parent.as_posix()}
    add("webxr_graph", graph_report)
    add("offline", lambda: {"name": "offline", "kind": "offline", "source": "offline-webxr", "path": find("offline-webxr", "offline-smoke/report.json"),
        "distribution": find("offline-webxr", "offline/keum-offline.zip")})
    add("editorial", lambda: {"name": "editorial", "kind": "editorial", "source": "offline-webxr", "path": find("offline-webxr", "editorial-ui-smoke/report.json")})
    add("first-isolated-replay", lambda: {"name": "first-isolated-replay", "kind": "historical_replay", "source": "first-isolated-replay",
        "path": find("first-isolated-replay", "report.json")})
    add("historical-ci", lambda: {"name": "historical-ci", "kind": "historical_replay", "source": "evidence-audit",
        "path": find("evidence-audit", "historical-ci.json")})
    for version in HISTORICAL:
        name = "keum-complete-preserved-evidence-" + version
        add(name, lambda name=name: {"name": name, "kind": "historical_replay", "source": "complete-preserved-evidence",
                                   "path": find("complete-preserved-evidence", "replay.json", name)})
    for suite in ("bilingual_2026_12_04", "isolated_2026_12_06"):
        artifact = "exposed-rag-" + suite

        def rag_report(suite=suite, artifact=artifact):
            runtime = find("rag", "build/current-rag/inference/runtime/runtime-audit.json", artifact)
            return {"name": suite, "kind": "rag", "suite": suite, "source": "rag",
                    "path": find("rag", "build/current-rag/inference/live.json", artifact),
                    "summary": find("rag", "build/current-rag/inference/summary.json", artifact),
                    "observed_metadata": find("rag", "build/current-rag/inference/observed-model-metadata.json", artifact),
                    "runtime_directory": Path(runtime).parent.as_posix()}
        add(suite, rag_report)

    def integration_report():
        acceptance = find("integration", "build/rag-evaluation/acceptance.json")
        metadata = find("integration", "build/runtime/observed-model-metadata.json")
        return {"name": "integration", "kind": "integration", "source": "integration",
                "directory": Path(acceptance).parent.as_posix(), "acceptance": acceptance,
                "observed_metadata": metadata, "runtime_directory": Path(metadata).parent.as_posix()}
    add("integration", integration_report)
    return reports, problems


def execution_blockers(package, reports):
    """Quality failures are retained; missing or failed execution cannot be replayed as complete."""
    problems = []
    for report in reports:
        try:
            kind = report["kind"]
            if kind == "rag":
                value = read(package / report["summary"])
                require(value.get("audit_error") is None and isinstance(value.get("recorded_response_audit"), dict),
                        "RAG source execution has no complete verified response replay: " + str(value.get("audit_error")))
                require(value.get("new_model_inference") is True, "RAG source did not retain a verified actual model inference")
                gates = value["recorded_response_audit"].get("gates_passed")
                require(type(gates) is bool and value.get("process_exit_code") == (0 if gates else 1),
                        "RAG process outcome differs from its retained raw quality gate")
            elif kind == "integration":
                value = read(package / report["acceptance"])
                require(value.get("execution_failures") == [] and value.get("status") in {"accepted", "diagnostic_failure"},
                        "Integration source execution cannot pass exact-source replay: " + str(value.get("execution_failures")))
            elif kind in {"webxr", "webxr_graph", "offline", "editorial"}:
                value = read(package / report["path"])
                require(value.get("status") == "passed", "Browser source execution did not pass: " + str(value.get("error")))
            elif kind == "lean":
                value = read(package / report["path"])
                require(value.get("status") == "kernel_checked" and value.get("kernel_checked") is True,
                        "Lean source execution did not retain a completed kernel check")
            elif kind == "historical_replay":
                value = read(package / report["path"])
                require(value.get("new_model_inference") is False, "Historical replay scope is missing or changed")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            problems.append({"stage": "source_execution", "report": report["name"], "error": str(exc)})
    return problems


def assemble():
    require(HEAD is not None and CHECKOUT is not None and set(GROUPS).issubset(RUNS), "Load the actual v10 configuration first")
    sys.path.insert(0, str(WORKTREE))
    from evidence_tools.bundle import archive_members, file_inventory, parse_commit_object, report_paths, safe_path
    sources, member_index, problems = [], {}, []
    head_tree = None
    metadata_dir = PACKAGE / "metadata"
    metadata_dir.mkdir(parents=True, exist_ok=True)
    try:
        path = metadata_dir / "checkout-commit.json"
        checkout_record = read(path) if path.exists() else acquire_api("git/commits/" + CHECKOUT, path)
        raw_path = metadata_dir / "checkout-commit.raw"
        checkout_raw = raw_path.read_bytes() if raw_path.exists() else subprocess.check_output(
            ["git", "--no-replace-objects", "cat-file", "commit", CHECKOUT], cwd=WORKTREE)
        checkout_tree, parents = parse_commit_object(checkout_raw, CHECKOUT)
        retain(raw_path, checkout_raw)
        head_tree = subprocess.check_output(["git", "--no-replace-objects", "rev-parse", HEAD + "^{tree}"], cwd=WORKTREE, text=True).strip()
        require(checkout_record["sha"] == CHECKOUT and checkout_record["tree"]["sha"] == checkout_tree == head_tree and HEAD in parents,
                "Retained checkout must be the evaluated head tree and include its actual head parent")
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        problems.append({"stage": "checkout", "error": str(exc)})

    for group, run_id in RUNS.items():
        directory = PACKAGE / group
        try:
            run, jobs, artifacts = (read(directory / f"github-{kind}.json") for kind in ("run", "jobs", "artifacts"))
            require(run["id"] == run_id and run["head_sha"] == HEAD and run["status"] == "completed",
                    "Source run is incomplete or belongs to another evaluated head")
            require(jobs["jobs"] and len(jobs["jobs"]) == jobs["total_count"] and
                    len({job["id"] for job in jobs["jobs"]}) == len(jobs["jobs"]) and
                    all(job["status"] == "completed" for job in jobs["jobs"]), "Missing, duplicate or incomplete source jobs")
            require(len(artifacts["artifacts"]) == artifacts["total_count"] and
                    len({row["id"] for row in artifacts["artifacts"]}) == len(artifacts["artifacts"]), "Incomplete or duplicate artifact list")
        except (OSError, ValueError, KeyError, TypeError) as exc:
            problems.append({"stage": "source_metadata", "group": group, "error": str(exc)})
            continue
        if group == "complete-preserved-evidence":
            expected = {"Preserved " + version + " evidence" for version in HISTORICAL}
            if len(jobs["jobs"]) != len(expected) or {job["name"] for job in jobs["jobs"]} != expected:
                problems.append({"stage": "historical_matrix", "group": group, "error": "All v5/v6/v7/v8/v9 historical replay jobs are required"})
        source = {"name": group, "run": f"{group}/github-run.json", "jobs": f"{group}/github-jobs.json", "run_id": run_id,
                  "run_attempt": run["run_attempt"], "workflow_path": run["path"], "conclusion": run["conclusion"], "logs": [], "artifacts": []}
        for job in jobs["jobs"]:
            try:
                relative = f"{group}/job-{job['id']}.log.gz"
                raw = gzip.decompress((PACKAGE / relative).read_bytes())
                require(CHECKOUT.encode() in raw, "Actual checkout SHA is absent from the retained job log")
                source["logs"].append({"job_id": job["id"], "path": relative, "size_bytes": len(raw), "sha256": sha(raw)})
            except (OSError, ValueError, EOFError) as exc:
                problems.append({"stage": "job_log", "group": group, "job_id": job["id"], "error": str(exc)})
        for artifact in artifacts["artifacts"]:
            aid = artifact["id"]
            try:
                relative = f"{group}/{aid}/artifact.zip"
                path = PACKAGE / relative
                raw = path.read_bytes()
                require(len(raw) == artifact["size_in_bytes"] and "sha256:" + sha(raw) == artifact["digest"], "Original artifact bytes differ from GitHub digest")
                require(artifact["workflow_run"]["id"] == run_id and artifact["workflow_run"]["head_sha"] == HEAD,
                        "Artifact observation belongs to another run or head")
                write(path.parent / "artifact-metadata.json", artifact)
                members, retained = archive_members(path), {}
                if group not in {"concept", "reconstruction"}:
                    for name, data in members.items():
                        dest = f"{group}/{aid}/members/{name}"
                        retain(safe_path(PACKAGE, dest), data)
                        retained[dest] = name
                source["artifacts"].append({"metadata": f"{group}/github-artifacts.json", "id": aid, "path": relative,
                    "sha256": sha(raw), "size_bytes": len(raw), "retained_members": retained})
                key = (group, artifact["name"])
                require(key not in member_index, "Multiple artifacts have the same source name; do not silently select one")
                member_index[key] = (aid, retained)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                problems.append({"stage": "artifact", "group": group, "artifact_id": aid, "error": str(exc)})
        sources.append(source)

    reports, descriptor_problems = report_descriptors(member_index)
    problems.extend(descriptor_problems)
    anchored = {path: source["name"] for source in sources for artifact in source["artifacts"] for path in artifact["retained_members"]}
    for report in reports:
        for path in report_paths(report):
            if anchored.get(path) != report["source"]:
                problems.append({"stage": "report_original_member", "report": report["name"], "path": path,
                                 "error": "Required report, runtime, graph or screenshot is not an original member of this source artifact"})
    problems.extend(execution_blockers(PACKAGE, reports))
    result = {"schema": "keum.v10-ci-collection-status.v1", "head_sha": HEAD, "checkout_sha": CHECKOUT,
              "status": "collection_incomplete" if problems else "ready_for_exact_source_audit",
              "full_audit_performed": False, "groups": len(sources), "expected_groups": len(RUNS),
              "reports": len(reports), "expected_reports": 10 + len(HISTORICAL),
              "original_zips_verified": sum(len(source["artifacts"]) for source in sources),
              "retained_member_count": len(anchored), "blocking_observations": problems,
              "workflow_conclusions": {source["name"]: source["conclusion"] for source in sources},
              "scope": "Original observations are preserved. A source quality failure remains a failure; collection readiness is not an exact-source audit, fresh inference, browser pass, or physical headset test."}
    if problems:
        result["full_audit_possible"] = False
        result["bundle_written"] = False
    else:
        bundle = {"schema": "keum.ci-evidence-bundle.v1", "repository": REPO, "head_sha": HEAD, "head_tree_sha": head_tree,
                  "checkout_sha": CHECKOUT, "checkout_record": "metadata/checkout-commit.json", "checkout_commit_object": "metadata/checkout-commit.raw",
                  "sources": sources, "reports": reports,
                  "scope": "Complete observed v10 CI metadata, every original artifact ZIP and complete decoded job log. Actual full production graph WebXR, portable runtime evidence, raw responses and original strict gates replay against exact evaluated Git blobs. Failed outcomes remain failures. No new inference, physical headset test, scientific certification, or independent human review is implied by this preservation audit."}
        bundle["files_sha256"] = file_inventory(PACKAGE)
        write(PACKAGE / "bundle.json", bundle)
        result.update(bundle_written=True, files=len(bundle["files_sha256"]))
    return result


def attempt(function, value):
    try:
        return function(value)
    except Exception as exc:
        identity = {key: value[key] for key in ("group", "id") if key in value} if isinstance(value, dict) else {"group": value}
        return {**identity, "collection_status": "failed", "error_type": type(exc).__name__, "error": str(exc)}


def main(argv=None):
    global WORKTREE
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["metadata", "download", "ingest-logs", "assemble"])
    parser.add_argument("values", nargs="*")
    parser.add_argument("--repository", type=Path, default=WORKTREE)
    parser.add_argument("--config", type=Path, default=ROOT / "ci_v10_config.json")
    args = parser.parse_args(argv)
    WORKTREE = args.repository.resolve()
    try:
        configure(args.config)
        if args.action == "metadata":
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
                result = list(executor.map(lambda group: attempt(metadata, group), args.values or list(RUNS)))
        elif args.action in {"download", "ingest-logs"}:
            require(len(args.values) == 1, args.action + " requires one original manifest path")
            result = (download if args.action == "download" else ingest_logs)(Path(args.values[0]))
        else:
            require(not args.values, "assemble accepts no positional values")
            result = assemble()
        failed = (any(row.get("collection_status") == "failed" for row in result) if isinstance(result, list)
                  else result.get("status") == "collection_incomplete")
    except Exception as exc:
        result, failed = {"status": "collection_incomplete", "stage": args.action,
                          "full_audit_performed": False, "full_audit_possible": False,
                          "error_type": type(exc).__name__, "error": str(exc)}, True
    # This mutable operational receipt stays outside the immutable PACKAGE.
    status = {"action": args.action, "result": result}
    temporary = STATUS.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(status, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(STATUS)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
