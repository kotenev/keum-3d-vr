"""Audit preserved nonmodel reports using temporary decoded original members."""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
import sys
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--repository", type=Path, required=True)
parser.add_argument("--output", type=Path, required=True)
arguments = parser.parse_args()
repository = arguments.repository.resolve()
sys.path.insert(0, str(repository))
from evidence_tools.bundle import archive_members, read, replay_reports, report_paths, require, safe_path, sha


def main():
    package = repository / "data/selector_v11_ci_2026-12-08"
    output = arguments.output.resolve()
    require(not output.is_relative_to(package), "Audit output must remain outside the sealed evidence package")
    output.parent.mkdir(parents=True, exist_ok=True)
    require(not output.exists(), "Refusing to overwrite previous supplemental audit")
    bundle = read(package / "bundle.json")
    historical = read(repository / "data/selector_v10_ci_2026-12-07/bundle.json")
    artifacts = {}
    for source in bundle["sources"]:
        for artifact in source["artifacts"]:
            metadata = read(package / artifact["metadata"])
            actual = next(item for item in metadata["artifacts"] if item["id"] == artifact["id"])
            artifacts[actual["name"]] = (source["name"], artifact)
    tasks, decoded, bindings = [], {}, {}

    def decode(name):
        source, artifact = artifacts[name]
        original_zip = package / artifact["path"]
        require(sha(original_zip.read_bytes()) == artifact["sha256"], "Original ZIP bytes differ")
        members = archive_members(original_zip)
        inventory = read(original_zip.with_name("member-inventory.json"))
        require(set(members) == set(inventory["complete_members"]), "Incomplete original member inventory")
        prefix = f"{source}/{artifact['id']}/members/"
        for member, content in members.items():
            item = inventory["complete_members"][member]
            require(len(content) == item["size_bytes"] and sha(content) == item["sha256"], "Original member bytes differ")
            decoded[prefix + member] = content
        bindings[name] = {"source": source, "artifact_id": artifact["id"],
                          "original_zip_path": artifact["path"], "original_zip_sha256": artifact["sha256"],
                          "complete_member_inventory_sha256": sha(original_zip.with_name("member-inventory.json").read_bytes())}
        return source, prefix

    source, prefix = decode("keum-offline-atlas")
    old_prefix = "offline-webxr/16093441673/members/"

    def relocate(value):
        if isinstance(value, str):
            return prefix + value[len(old_prefix):] if value.startswith(old_prefix) else value
        if isinstance(value, list):
            return [relocate(item) for item in value]
        if isinstance(value, dict):
            return {key: relocate(item) for key, item in value.items()}
        return value

    for report in historical["reports"]:
        if report["kind"] in {"webxr", "webxr_graph", "offline", "editorial"}:
            task = relocate(copy.deepcopy(report)); task["source"] = source
            tasks.append(task)
    for name in sorted(artifacts):
        if name.startswith("keum-complete-preserved-evidence-"):
            source, prefix = decode(name)
            tasks.append({"name": name, "kind": "historical_replay", "source": source, "path": prefix + "replay.json"})
    source, prefix = decode("selector-v11-offline-regression")
    tasks.append({"name": "v11-policy-only-on-v10-responses", "kind": "historical_replay", "source": source,
                  "path": prefix + "policy-replay.json"})
    inputs = {path for task in tasks for path in report_paths(task)}
    require(inputs.issubset(decoded), "Missing original supplemental report input")
    selected = {path: decoded[path] for path in inputs}
    with tempfile.TemporaryDirectory(prefix="supplemental-source-", dir=repository / "build/selector-v11-publication/fresh-ci") as temporary:
        temporary = Path(temporary)
        for name, content in selected.items():
            path = safe_path(temporary, name); path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                stream.write(content)
        try:
            results = replay_reports(repository, temporary, bundle["head_sha"],
                                     [dict(task, expected_checkout=bundle["checkout_sha"]) for task in tasks])
            failure = None
        except Exception as exc:
            results, failure = {}, {"type": type(exc).__name__, "message": str(exc)}
    result = {"schema": "keum.selector-v11-supplemental-source-audit.v1",
              "status": "verified" if failure is None else "unverified", "failure": failure,
              "head_sha": bundle["head_sha"], "checkout_sha": bundle["checkout_sha"],
              "source_bundle_sha256": sha((package / "bundle.json").read_bytes()),
              "original_artifact_bindings": bindings, "decoded_input_files_sha256": {name: sha(raw) for name, raw in selected.items()},
              "reports": tasks, "results": results, "new_model_inference": False, "new_browser_execution": False,
              "new_kernel_execution": False, "physical_headset_tested": False,
              "independent_human_validation": False,
              "scope": "Exact-source replay of retained browser scenario/graph evidence and no-new-inference checks on retained historical replay receipts. Binary assets are decoded temporarily from complete original ZIPs, bound by member hashes; sealed capture is unchanged. Historical receipts do not substitute for fresh model results."}
    with output.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    print(json.dumps({"status": result["status"], "reports": len(tasks), "results": len(results),
                      "failure": failure, "decoded_inputs": len(selected), "sealed_bundle_sha256": result["source_bundle_sha256"]}, indent=2))
    return 0 if failure is None else 1


if __name__ == "__main__":
    raise SystemExit(main())
