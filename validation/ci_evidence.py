"""Verify preserved PR #7 CI evidence without model calls or new browser runs.

Original ZIP digests are anchored to GitHub's observed artifact metadata. The
large offline artifact is retained selectively: its original downloaded member
inventory is anchored separately, so omitted screenshots are not reverified.
This audit never reads a new isolated benchmark or promotes scientific review.
"""
import argparse
import gzip
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import stat
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PACKAGE = ROOT / "data/ci_validation_2026-12-06"
HEAD = "552de37a0c26fb2d666c5a82ea12a2b01dc13461"
CHECKOUT = "db5835d2ae7b5b757222ac5d8c4de5deb87ce9bd"
MODEL_DIGEST = "357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b"
ANCHORS = {
    "exposed-rag": (47668525094, 15996627684, 207415,
                    "9ee5dea6656a16be416ae72ba690fb9a393aa39d3ac6fa37d9cc02f4059d4453"),
    "integration": (47668524935, 15997425747, 1651390,
                    "baad72c7d8339cf7edf8cdd35d5f89d9d46cfc2f51c315e5d8dd490dbbd896c4"),
    "lean": (47668525105, 15995334808, 11703,
             "9eb71ce1075fe2247bcb1770560fe6f4fc7281df9a5a60a33c85b1987357a07c"),
    "offline-webxr": (47668524948, 15995479353, 10473154,
                      "34d859dbe61cb4d05f7f0702511a30f9ec9d98052fccd4c04080e8b4ffe95f7f"),
}
OFFLINE_INVENTORY_SHA = "b42cb6a7f2e3aeb87025b9fe8cd959c15abdc2405b47f95653110e4ae078b975"
INTEGRATION_PREFIX = "home/runner/work/keum-3d-vr/keum-3d-vr/"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def safe_path(root, name):
    value = PurePosixPath(name)
    require(bool(name) and not value.is_absolute() and ".." not in value.parts and
            "\\" not in name, "Unsafe evidence path")
    path = root / name
    require(path.resolve().is_relative_to(root.resolve()) and not path.is_symlink(),
            "Evidence path escapes its snapshot")
    return path


def archive_members(archive):
    """Read bounded regular members only; never extract a ZIP to the filesystem."""
    members = archive.infolist()
    require(len({item.filename for item in members}) == len(members), "Duplicate ZIP member")
    require(sum(item.file_size for item in members) <= 64 * 1024 * 1024, "Excessive ZIP contents")
    inventory = {}
    for member in members:
        name = PurePosixPath(member.filename)
        require(not name.is_absolute() and ".." not in name.parts and "\\" not in member.filename and
                not stat.S_ISLNK(member.external_attr >> 16) and not member.is_dir(), "Unsafe ZIP member")
        require(member.file_size <= 32 * 1024 * 1024, "Excessive ZIP member")
        data = archive.read(member)  # zipfile checks each member's CRC.
        inventory[member.filename] = {"size_bytes": len(data), "sha256": sha(data),
                                      "crc32": f"{member.CRC:08x}"}
    return inventory


def verify_source(package, group):
    folder = package / group
    run_id, artifact_id, size, digest = ANCHORS[group]
    run = read(folder / "github-run.json")
    require(run["id"] == run_id and run["head_sha"] == HEAD and run["event"] == "pull_request" and
            run["status"] == "completed" and run["conclusion"] == "success", "Run provenance changed")
    require(run["repository"]["full_name"] == "kotenev/keum-3d-vr", "Wrong source repository")
    artifacts = read(folder / "github-artifacts.json")["artifacts"]
    require(len(artifacts) == 1, "Unexpected artifact list")
    artifact = artifacts[0]
    require((artifact["id"], artifact["size_in_bytes"], artifact["digest"]) ==
            (artifact_id, size, "sha256:" + digest), "GitHub artifact identity changed")
    require(artifact["workflow_run"]["id"] == run_id and artifact["workflow_run"]["head_sha"] == HEAD,
            "Artifact belongs to another run or commit")
    jobs = read(folder / "github-jobs.json")["jobs"]
    require(jobs and all(job["run_id"] == run_id and job["conclusion"] == "success" and
                        job["status"] == "completed" for job in jobs), "Unfinished or failed source job")
    inventory = read(folder / "artifact-inventory.json")
    require(inventory["archive_sha256"] == digest and inventory["archive_size_bytes"] == size,
            "Artifact inventory identifies different bytes")
    require(inventory["member_count"] == len(inventory["members"]), "Incomplete member inventory")
    if group == "offline-webxr":
        require(sha((folder / "artifact-inventory.json").read_bytes()) == OFFLINE_INVENTORY_SHA,
                "Original downloaded offline member inventory changed")
        require(inventory["complete_archive_retained"] is False, "Partial archive mislabeled as complete")
    else:
        archive_path = folder / "artifact.zip"
        require(archive_path.stat().st_size == size and sha(archive_path.read_bytes()) == digest,
                "Original GitHub ZIP bytes changed")
        require(inventory["complete_archive_retained"] is True, "Complete artifact retention changed")
        with zipfile.ZipFile(archive_path) as archive:
            require(archive_members(archive) == inventory["members"], "ZIP member inventory differs")
    for local_name, original_member in inventory["retained_members"].items():
        data = safe_path(folder, local_name).read_bytes()
        original = inventory["members"][original_member]
        require(len(data) == original["size_bytes"] and sha(data) == original["sha256"],
                "Retained report differs from original artifact member")
    if group != "lean":
        raw_log = gzip.decompress((folder / "github-job.log.gz").read_bytes())
        log_inventory = read(folder / "job-log-inventory.json")
        require(len(raw_log) == log_inventory["uncompressed_size_bytes"] and
                sha(raw_log) == log_inventory["uncompressed_sha256"], "Decoded job log differs")
        require(CHECKOUT.encode() in raw_log, "Checked-out merge commit missing from source job log")
    return {"run_id": run_id, "artifact_id": artifact_id, "head_sha": HEAD,
            "conclusion": "success", "archive_sha256": digest,
            "complete_archive_reverified": group != "offline-webxr",
            "retained_member_count": len(inventory["retained_members"])}


def score_ids(actual, expected):
    left, right = set(actual), set(expected)
    hits = len(left & right)
    precision = hits / len(left) if left else float(not right)
    recall = hits / len(right) if right else float(not left)
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1, "exact_match": float(left == right)}


def audit_model_report(report, benchmark):
    """Recount captured selections; never call the current model or retrieval code."""
    require(report["mode"] == "live" and report["model_execution"] == "configured_endpoint",
            "A recorded live model report is required")
    require(report["model_identity"]["name"] == "qwen2.5:3b" and
            report["model_identity"]["digest"] == MODEL_DIGEST, "Observed model identity differs")
    cases, expected_cases = report["cases"], benchmark["cases"]
    require(len(cases) == report["case_count"] and [row["id"] for row in cases] ==
            [row["id"] for row in expected_cases], "Historical case membership changed")
    require(len({row["id"] for row in cases}) == len(cases), "Repeated historical case")
    raw_cases, policy_changes, pipeline_exact = [], 0, 0
    for row, expected in zip(cases, expected_cases):
        require(row["query"] == expected["query"] and row["expected_ids"] == expected["relevant_ids"],
                "Historical query or gold changed")
        captured = row["selector_response"]
        if captured["status"] == "response":
            ids = json.loads(captured["response"])["concept_ids"]
            require(isinstance(ids, list) and all(isinstance(item, str) for item in ids) and
                    len(set(ids)) == len(ids) and set(ids).issubset(row["visible_ids"]),
                    "Invalid captured model selection")
            require(ids == row["selected_ids"] and row["selection_attempted"] is True,
                    "Raw response differs from recorded selection")
            require(score_ids(ids, expected["relevant_ids"]) == row["selection_scores"],
                    "Raw score differs from captured response")
            raw_cases.append(row)
        else:
            require(captured["status"] == "not_attempted" and row["selection_attempted"] is False and
                    row["visible_ids"] == [] and row["selected_ids"] == [] and row["selection_scores"] is None,
                    "Missing model result cannot be counted as a response")
        effective = row["effective_selected_ids"]
        require(score_ids(effective, expected["relevant_ids"]) == row["end_to_end_scores"],
                "Pipeline score differs from recorded effective selection")
        pipeline_exact += int(set(effective) == set(expected["relevant_ids"]))
        policy_changes += int(row["selection_policy"].get("changed") is True)
    positive = [row for row in raw_cases if row["expected_ids"]]
    negative = [row for row in raw_cases if not row["expected_ids"]]
    raw_exact = sum(int(set(row["selected_ids"]) == set(row["expected_ids"])) for row in raw_cases)
    false_abstention = sum(not row["selected_ids"] for row in positive)
    correct_abstention = sum(not row["selected_ids"] for row in negative)
    quality = report["selection_quality"]
    require(quality["attempted_cases"] == quality["completed_responses"] == quality["valid_responses"] == len(raw_cases) and
            quality["invalid_outputs"] == quality["unavailable_cases"] == report["fallback_count"] == 0,
            "Model completion, error or fallback counts differ")
    require(math.isclose(quality["quality"]["exact_match"], raw_exact / len(raw_cases), rel_tol=0, abs_tol=1e-14) and
            math.isclose(report["end_to_end_quality"]["exact_match"], pipeline_exact / len(cases), rel_tol=0, abs_tol=1e-14),
            "Aggregate quality differs from per-case outcomes")
    require(quality["false_abstention_rate"] == false_abstention / len(positive) and
            quality["correct_abstention_rate"] == correct_abstention / len(negative), "Abstention rates differ")
    gate_values = {"min_exact_match": raw_exact / len(raw_cases),
                   "min_end_to_end_exact_match": pipeline_exact / len(cases),
                   "max_invalid_rate": 0.0, "max_unavailable_rate": 0.0, "max_fallback_rate": 0.0,
                   "min_correct_abstention_rate": correct_abstention / len(negative),
                   "max_false_abstention_rate": false_abstention / len(positive)}
    gates = report["configured_gates"]
    require(set(gates).issubset(gate_values), "Unknown historical quality gate")
    passed = all(bound is None or (gate_values[key] >= bound if key.startswith("min_")
                                  else gate_values[key] <= bound) for key, bound in gates.items())
    require(passed is True and report["gates_passed"] is True and report["gate_failures"] == [],
            "Historical successful gates disagree with recomputed outcomes")
    return {"case_count": len(cases), "raw_completed_count": len(raw_cases), "raw_exact_count": raw_exact,
            "pipeline_exact_count": pipeline_exact, "model_not_called_count": len(cases) - len(raw_cases),
            "false_abstention_count": false_abstention, "answerable_model_cases": len(positive),
            "correct_abstention_count": correct_abstention, "unanswerable_model_cases": len(negative),
            "policy_correction_count": policy_changes, "invalid_output_count": 0,
            "unavailable_count": 0, "fallback_count": 0, "gates_passed": report["gates_passed"],
            "gate_failures": report["gate_failures"], "model_digest": MODEL_DIGEST,
            "evaluation_role": "exposed_regression", "independent_holdout": False}


def derive_results(package):
    with zipfile.ZipFile(package / "exposed-rag/artifact.zip") as archive:
        report = json.loads(archive.read("build/rag-regression/inference/live.json"))
        benchmark = json.loads(archive.read("data/isolated_rag_2026-12-04/benchmark.json"))
        exposed = audit_model_report(report, benchmark)
    summary = read(package / "exposed-rag/summary.json")
    require(summary["checkout_sha"] == CHECKOUT and summary["new_model_inference"] is True and
            summary["independent_holdout"] is False and summary["independent_human_validation"] is False,
            "Regression scope or checkout changed")
    integration = {}
    with zipfile.ZipFile(package / "integration/artifact.zip") as archive:
        for label, name, benchmark in (
                ("fixture", "live.json", "rag_selection_benchmark_current.json"),
                ("former_holdout", "holdout-live.json", "rag_selection_holdout_2026-12-03.json"),
                ("exposed_challenge", "challenge-live.json", "rag_selection_challenge_2026-12-03.json")):
            report = json.loads(archive.read(INTEGRATION_PREFIX + "build/rag-evaluation/" + name))
            gold = json.loads(archive.read(INTEGRATION_PREFIX + "data/" + benchmark))
            integration[label] = audit_model_report(report, gold)
    acceptance = read(package / "integration/acceptance.json")
    require(acceptance["accepted"] is True and acceptance["independent_holdout"] is False and
            acceptance["execution_failures"] == acceptance["diagnostic_failures"] == [],
            "Integration acceptance or scope changed")
    web = read(package / "offline-webxr/webxr-report.json")
    require(web["physical_headset_tested"] is False and web["page_errors"] == web["remote_requests"] == [],
            "Emulator result cannot qualify physical hardware")
    require(len(web["checks"]) == 12 and set(web["checks"].values()) == {"passed"},
            "Missing or failing WebXR scenario")
    for name in ("atlas", "knowledge"):
        capture = read(package / ("offline-webxr/" + name + "-diagnostics.json"))
        require(capture["hardware_identity_attested"] is False and capture["physical_headset_tested"] is False and
                capture["operator_device_declaration"] is None and capture["manual_scenario_results"] is None,
                "Automatic capture cannot invent a human device declaration")
    offline = read(package / "offline-webxr/offline-report.json")
    editorial = read(package / "offline-webxr/editorial-report.json")
    require(offline["status"] == editorial["status"] == "passed", "Browser suite failed")
    lean = read(package / "lean/report.json")
    require(lean["kernel_checked"] is True and lean["empirical_validation"] is False and
            len(lean["transitive_axioms"]) == lean["theorem_count"] == 53 and
            all(set(items).issubset({"propext", "Classical.choice", "Quot.sound"})
                for items in lean["transitive_axioms"].values()), "Archived Lean result changed")
    return {"exposed_rag": exposed, "integration": integration,
            "webxr": {"scenario_count": len(web["checks"]), "checks": web["checks"],
                      "browser_version": web["browser_version"], "emulator": web["emulator"],
                      "physical_headset_tested": False, "hardware_identity_attested": False,
                      "offline_scenario_count": len(offline["checks"]),
                      "editorial_scenario_count": len(editorial["checks"])},
            "lean": {"kernel_checked_at_source_run": True, "declaration_count": lean["theorem_count"],
                     "coverage_counts": lean["coverage_counts"], "toolchain": lean["toolchain"],
                     "mathlib_commit": lean["mathlib_commit"], "empirical_validation": False}}


def verify(package=DEFAULT_PACKAGE):
    package = Path(package).resolve()
    manifest = read(package / "manifest.json")
    require(manifest["schema"] == "keum.ci-evidence-snapshot.v1" and manifest["head_sha"] == HEAD and
            manifest["checkout_sha"] == CHECKOUT, "Unsupported evidence snapshot")
    expected = manifest["files_sha256"]
    actual = {path.relative_to(package).as_posix() for path in package.rglob("*") if path.is_file()}
    require(actual == set(expected) | {"manifest.json"}, "Missing or unexpected snapshot file")
    for name, digest in expected.items():
        require(sha(safe_path(package, name).read_bytes()) == digest, "Snapshot file hash differs: " + name)
    sources = {group: verify_source(package, group) for group in ANCHORS}
    results = derive_results(package)
    require(results == manifest["observed_results"], "Manifest results differ from archived reports")
    return {"schema": "keum.ci-evidence-audit.v1", "status": "retained_evidence_verified",
            "head_sha": HEAD, "checkout_sha": CHECKOUT, "sources": sources, "results": results,
            "new_model_inference": False, "new_browser_execution": False, "new_kernel_execution": False,
            "independent_human_validation": False,
            "scope": "Historical recorded outputs and retained bytes; not new CI, human review or hardware validation. Offline screenshots omitted from local retention are not reverified."}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, default=DEFAULT_PACKAGE)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    result = verify(args.package)
    text = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if args.output:
        require(not args.output.resolve().is_relative_to(args.package.resolve()),
                "Do not write derived audits into an immutable snapshot")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
