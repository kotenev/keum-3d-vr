"""Prepare exact connector requests from a completed v10 config or retained metadata.

This utility does not contact GitHub or change the collected package. It writes
operational manifests outside the immutable evidence directory. All IDs come
from an actual config or original API response; template placeholders fail.
"""
import argparse
import json
from pathlib import Path

import collect_ci_v10 as collector


def store(name, value):
    path = collector.ROOT / name
    collector.write(path, value)
    return str(path)


def metadata_requests():
    requests, inputs = [], []
    base = "https://api.github.com/repos/" + collector.REPO + "/"
    for group, run_id in collector.RUNS.items():
        for kind in ("run", "jobs", "artifacts"):
            suffix = "" if kind == "run" else "/" + kind + "?per_page=100"
            output = str(collector.ROOT / "inputs" / "metadata" / f"{group}-{kind}.json")
            requests.append({
                "group": group, "kind": kind,
                "tool": "mcp__codex_apps__github_fetch",
                "args": {"url": base + f"actions/runs/{run_id}" + suffix},
                "save_complete_connector_response_to": output,
            })
            inputs.append({"input": output, "destination": f"{group}/github-{kind}.json"})
    output = str(collector.ROOT / "inputs" / "metadata" / "checkout-commit.json")
    requests.append({
        "kind": "checkout", "tool": "mcp__codex_apps__github_fetch",
        "args": {"url": base + "git/commits/" + collector.CHECKOUT},
        "save_complete_connector_response_to": output,
    })
    inputs.append({"input": output, "destination": "metadata/checkout-commit.json"})
    inventory = {
        "tool": "mcp__codex_apps__github_fetch",
        "args": {"url": base + "actions/runs?head_sha=" + collector.HEAD + "&event=pull_request&per_page=100"},
        "save_complete_connector_response_to": str(collector.ROOT / "inputs" / "workflow-run-inventory.json"),
        "review": "Require complete pagination, the actual evaluated SHA, and account for every observed run. Do not mix attempts or different merge checkouts.",
    }
    return {
        "requests": store("metadata-requests.json", requests),
        "intake_manifest": store("api-inputs.json", inputs),
        "inventory_request": store("run-inventory-request.json", inventory),
        "metadata_request_count": len(requests),
    }


def payload_requests():
    requests, log_inputs, downloads = [], [], []
    for group, run_id in collector.RUNS.items():
        directory = collector.PACKAGE / group
        run = collector.read(directory / "github-run.json")
        jobs = collector.read(directory / "github-jobs.json")
        artifacts = collector.read(directory / "github-artifacts.json")
        collector.require(run.get("id") == run_id and run.get("head_sha") == collector.HEAD
                          and run.get("status") == "completed", "Incomplete or different run: " + group)
        collector.require(len(jobs.get("jobs", [])) == jobs.get("total_count"),
                          "Complete jobs observation required: " + group)
        collector.require(len(artifacts.get("artifacts", [])) == artifacts.get("total_count"),
                          "Complete artifact observation required: " + group)
        for job in jobs["jobs"]:
            collector.require(job.get("run_id") == run_id and job.get("head_sha", collector.HEAD) == collector.HEAD
                              and job.get("status") == "completed"
                              and job.get("run_attempt", run["run_attempt"]) == run["run_attempt"],
                              "Different or incomplete job: " + str(job.get("id")))
            output = str(collector.ROOT / "inputs" / "logs" / f"{group}-job-{job['id']}.json")
            requests.append({
                "group": group, "kind": "job-log", "id": job["id"],
                "tool": "mcp__codex_apps__github_fetch_workflow_job_logs",
                "args": {"repo_full_name": collector.REPO, "job_id": job["id"]},
                "save_complete_connector_response_to": output,
            })
            log_inputs.append({"group": group, "id": job["id"], "input": output})
        for artifact in artifacts["artifacts"]:
            collector.require(artifact.get("workflow_run", {}).get("id") == run_id
                              and artifact.get("workflow_run", {}).get("head_sha") == collector.HEAD,
                              "Artifact belongs to another run or head")
            aid = artifact["id"]
            output = str(collector.ROOT / "inputs" / "downloads" / f"{group}-artifact-{aid}.json")
            requests.append({
                "group": group, "kind": "artifact-zip", "id": aid, "name": artifact["name"],
                "tool": "mcp__codex_apps__github_download_workflow_artifact",
                "args": {"repo_full_name": collector.REPO, "artifact_id": aid,
                         "file_name": f"v10-{group}-{aid}.zip"},
                "save_complete_connector_response_to": output,
                "original_zip_destination": str(directory / str(aid) / "artifact.zip"),
                "expected_size_bytes": artifact["size_in_bytes"],
                "expected_digest": artifact["digest"],
            })
            downloads.append({"group": group, "id": aid, "url": None})
    return {
        "requests": store("payload-requests.json", requests),
        "log_manifest": store("log-inputs.json", log_inputs),
        "download_template": store("artifact-downloads.template.json", downloads),
        "jobs": len(log_inputs), "artifacts": len(downloads),
        "note": "Replace url=null with the actual returned HTTPS download URL, or preload exact ZIP bytes at original_zip_destination before collector download.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("metadata", "payloads"))
    parser.add_argument("--config", type=Path, default=collector.ROOT / "ci_v10_config.json")
    args = parser.parse_args()
    collector.configure(args.config)
    result = metadata_requests() if args.stage == "metadata" else payload_requests()
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
