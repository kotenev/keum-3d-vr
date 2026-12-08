"""Verify preserved PR #12 artifacts and recount their recorded responses.

Offline, standard-library only. No model execution and no rewriting old gates.
Run with --write once to retain extracted evidence and deterministic summaries;
the default checks their exact bytes against a fresh reconstruction.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import lzma
from pathlib import Path, PurePosixPath
import re
import zipfile

ROOT = Path(__file__).resolve().parent
HEAD = "c3497614b4930c6f3f96ebe9af85c42b8a85bc1d"
CHECKOUT = "e7ae00be646706aa4c0f8dabd3f58b6de0426d6a"
MERGE = "bbc0533d8ab1a7fa421535b624690c9f9ac9a21b"
MODEL = "357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b"
IMAGE = "ollama/ollama@sha256:41533952898761147bfd18506b99c9a0481121ac9a2d9c006c9c53a8e9153535"
SPECS = {
    "exposed/bilingual": ("exposed", 48138462581, 16202524002,
                         "dcec24df1c2e76fc82bcfcbdfe223dd7a67d63b408c231bf33d0c7467b4a00a8"),
    "exposed/isolated": ("exposed", 48138462581, 16205832611,
                        "590632aab757710e01e0b2de7647101470318b9eee707ba438be6b5eeb09579e"),
    "integration": ("integration", 48138462199, 16207810060,
                    "350553fe1af9580cc44b6eded5ed219d3cd862d21b94176b4c45bf45b4c01dc5"),
    "atmosphere": ("atmosphere", 48138462303, 16203376194,
                   "990b47477873ccecce1bd5b863801bcd2dcce5252ffc69d28f1abe695927108e"),
}
INTEGRATION_BASE = "home/runner/work/keum-3d-vr/keum-3d-vr/build/"
EXPOSED_BASE = "build/current-rag/inference/"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(content):
    return hashlib.sha256(content).hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+"\n").encode()


def keep(path, content, write):
    path = ROOT / path
    require(path.is_relative_to(ROOT), "Output outside evidence package")
    if path.exists():
        require(path.read_bytes() == content, f"Preserved output changed: {path}")
    elif write:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    else:
        raise FileNotFoundError(path)


def archives(write):
    packages, verification = {}, {}
    for location, (group, run_id, artifact_id, expected_sha) in SPECS.items():
        run = read(ROOT / group / "run.json")
        require(run["id"] == run_id and run["head_sha"] == HEAD
                and run["event"] == "pull_request" and run["run_attempt"] == 1
                and run["status"] == "completed" and run["conclusion"] == "success",
                "Workflow identity/status changed")
        jobs = read(ROOT / group / "jobs.json")["jobs"]
        require(jobs and all(job["run_id"] == run_id and job["status"] == "completed"
                            and job["conclusion"] == "success" for job in jobs),
                "Workflow jobs are not all successful")
        require(all(step["status"] == "completed" and step["conclusion"] == "success"
                    for job in jobs for step in job["steps"]),
                "A preserved workflow step is not successful")
        metadata = next(row for row in read(ROOT / group / "artifacts.json")["artifacts"]
                        if row["id"] == artifact_id)
        require(metadata["digest"] == "sha256:"+expected_sha
                and metadata["workflow_run"]["head_sha"] == HEAD
                and metadata["workflow_run"]["id"] == run_id, "Artifact metadata binding changed")
        path = ROOT / location / ("artifact.zip.xz" if location == "atmosphere" else "artifact.zip")
        stored = path.read_bytes()
        content = lzma.decompress(stored) if path.suffix == ".xz" else stored
        require(len(content) == metadata["size_in_bytes"] and digest(content) == expected_sha,
                f"Archive size or SHA mismatch: {location}")
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            require(archive.testzip() is None, f"ZIP CRC failure: {location}")
            names = archive.namelist()
            require(len(names) == len(set(names)), "Duplicate ZIP members")
            require(all(not PurePosixPath(name).is_absolute() and ".." not in PurePosixPath(name).parts
                        and "\\" not in name for name in names), "Unsafe ZIP member")
            members = {name: archive.read(name) for name in names if not name.endswith("/")}
            inventory = {name: {"bytes": len(value), "sha256": digest(value),
                                "crc32": archive.getinfo(name).CRC}
                         for name, value in members.items()}
        keep(f"{location}/artifact-members.json", encoded(inventory), write)
        packages[location] = members
        verification[location] = {
            "artifact_id": artifact_id, "run_id": run_id, "head_sha": HEAD,
            "github_sha256": expected_sha, "verified_zip_sha256": digest(content),
            "zip_bytes": len(content), "stored_path": path.relative_to(ROOT).as_posix(),
            "stored_bytes": len(stored), "stored_sha256": digest(stored),
            "encoding": "lossless XZ of original ZIP" if path.suffix == ".xz" else "original ZIP",
            "member_count": len(members), "crc_verified": True,
            "github_artifact": f"https://github.com/kotenev/keum-3d-vr/actions/runs/{run_id}/artifacts/{artifact_id}",
        }
    return packages, verification


def preserve_selected(packages, write):
    for location, members in packages.items():
        for name, content in members.items():
            target = None
            if location.startswith("exposed/") and name.startswith(EXPOSED_BASE):
                target = f"{location}/evidence/"+name[len(EXPOSED_BASE):]
            elif location == "integration":
                if name.startswith(INTEGRATION_BASE+"rag-evaluation/"):
                    target = "integration/evidence/"+name[len(INTEGRATION_BASE+"rag-evaluation/"):]
                elif name.startswith(INTEGRATION_BASE+"runtime/"):
                    target = "integration/runtime/"+name[len(INTEGRATION_BASE+"runtime/"):]
            elif location == "atmosphere" and (name == "report.json" or
                                               "/" not in name and name.endswith("-tests.log")):
                target = "atmosphere/"+name
            if target:
                keep(target, content, write)


def recorded_counts(report, audit, label):
    cases = report["cases"]
    require(report["mode"] == "live" and report["gates_passed"] is True
            and report["gate_failures"] == [] and report["case_count"] == len(cases),
            f"Original live report/gates differ: {label}")
    require(report["model_identity"]["digest"] == MODEL, "Model identity differs")
    called = [row for row in cases if row["selection_attempted"]]
    for row in called:
        response = row["selector_response"]
        require(response["status"] == "response", f"Incomplete model response: {row['id']}")
        original_ids = json.loads(response["response"])["concept_ids"]
        require(set(original_ids) == set(row["selected_ids"]), "Raw response/recorded IDs mismatch")
        exact = set(original_ids) == set(row["expected_ids"])
        require(bool(row["selection_scores"]["exact_match"]) == exact, "Recorded raw score differs")
    for row in cases:
        require(bool(row["end_to_end_scores"]["exact_match"]) ==
                (set(row["returned_ids"]) == set(row["expected_ids"])), "Recorded pipeline score differs")
    raw_failures = [row for row in called if set(row["selected_ids"]) != set(row["expected_ids"])]
    final_failures = [row for row in cases if set(row["returned_ids"]) != set(row["expected_ids"])]
    unanswerable = [row for row in called if not row["expected_ids"]]
    answerable = [row for row in called if row["expected_ids"]]
    quality = report["selection_quality"]
    result = {
        "suite": label, "case_count": len(cases), "model_calls": len(called),
        "model_responses": len(called), "raw_exact_count": len(called)-len(raw_failures),
        "pipeline_exact_count": len(cases)-len(final_failures),
        "without_model_call": len(cases)-len(called),
        "raw_correct_abstention_count": sum(not row["selected_ids"] for row in unanswerable),
        "raw_abstention_target_count": len(unanswerable),
        "raw_false_abstention_count": sum(not row["selected_ids"] for row in answerable),
        "raw_answerable_target_count": len(answerable),
        "pipeline_correct_abstention_count": sum(not row["returned_ids"] for row in cases if not row["expected_ids"]),
        "pipeline_abstention_target_count": sum(not row["expected_ids"] for row in cases),
        "pipeline_false_abstention_count": sum(not row["returned_ids"] for row in cases if row["expected_ids"]),
        "policy_changed_cases": sum(row.get("selection_policy", {}).get("changed", False) for row in cases),
        "invalid_output_count": quality["invalid_outputs"], "unavailable_count": quality["unavailable_cases"],
        "fallback_count": report["fallback_count"], "gates_passed": report["gates_passed"],
        "configured_gates": report["configured_gates"],
        "wrong_raw_case_ids": [row["id"] for row in raw_failures],
        "wrong_pipeline_case_ids": [row["id"] for row in final_failures],
        "independent_holdout": False, "independent_human_validation": False,
    }
    require(quality["attempted_cases"] == result["model_calls"]
            and quality["completed_responses"] == result["model_responses"], "Call denominator differs")
    require(abs(quality["quality"]["exact_match"]-result["raw_exact_count"]/len(called)) < 1e-12,
            "Aggregate raw exact score differs")
    require(abs(report["end_to_end_quality"]["exact_match"]-result["pipeline_exact_count"]/len(cases)) < 1e-12,
            "Aggregate pipeline exact score differs")
    for key in ("case_count", "raw_exact_count", "pipeline_exact_count", "invalid_output_count",
                "unavailable_count", "fallback_count", "gates_passed", "configured_gates"):
        require(result[key] == audit[key], f"Original acceptance audit mismatch: {label}/{key}")
    require(result["model_responses"] == audit["raw_completed_count"], "Audit raw denominator differs")
    require(report["configured_gates"] == audit["configured_gates"], "Preregistered gates changed")
    residuals = [{"suite": label, "case_id": row["id"], "query": row["query"],
                  "expected_ids": row["expected_ids"], "original_response": row["selector_response"],
                  "raw_selected_ids": row["selected_ids"], "returned_ids": row["returned_ids"],
                  "pipeline_correct": row not in final_failures,
                  "policy_reason": row.get("selection_policy", {}).get("reason")}
                 for row in raw_failures]
    return result, residuals


def verify_runtime(runtime):
    audit = runtime["audit"]
    require(audit["current"] is True and audit["expected_image"] == IMAGE
            and audit["observed_image"] == IMAGE and audit["version"] == "0.40.20"
            and all(audit["checks"].values()), "Recorded runtime audit is not accepted")


def summarize(packages):
    suites, residuals = {}, []
    for location, label in (("exposed/bilingual", "bilingual_2026_12_04"),
                            ("exposed/isolated", "isolated_2026_12_06")):
        members = packages[location]
        summary = json.loads(members[EXPOSED_BASE+"summary.json"])
        report = json.loads(members[EXPOSED_BASE+"live.json"])
        require(summary["status"] == "passed" and summary["process_exit_code"] == 0
                and summary["audit_error"] is None and summary["checkout_sha"] == CHECKOUT
                and summary["new_model_inference"] is True, "Exposed original run is not accepted")
        for name, expected in summary["files_sha256"].items():
            require(digest(members[EXPOSED_BASE+name]) == expected, "Exposed evidence binding differs")
        verify_runtime(summary["runtime_evidence"])
        suites[label], failures = recorded_counts(report, summary["recorded_response_audit"], label)
        residuals.extend(failures)
    integration = packages["integration"]
    prefix = INTEGRATION_BASE+"rag-evaluation/"
    acceptance = json.loads(integration[prefix+"acceptance.json"])
    require(acceptance["accepted"] is True and acceptance["status"] == "accepted"
            and acceptance["execution_failures"] == [] and acceptance["diagnostic_failures"] == [],
            "Integration acceptance failed")
    for name, expected in acceptance["source_files_sha256"].items():
        member = INTEGRATION_BASE+name if name.startswith("runtime/") else prefix+name
        require(digest(integration[member]) == expected, "Integration acceptance binding differs")
    verify_runtime(acceptance["runtime_evidence"])
    for name, filename in (("fixture", "live.json"), ("holdout", "holdout-live.json"),
                           ("challenge", "challenge-live.json")):
        report = json.loads(integration[prefix+filename])
        suites[name], failures = recorded_counts(report, acceptance["suites"][name], name)
        residuals.extend(failures)
    browser = json.loads(packages["atmosphere"]["report.json"])
    require(browser["status"] == "passed" and not browser["external_requests"]
            and not browser["page_errors"] and not browser["console_errors"], "Browser report failed")
    for name, expected in browser["artifacts"].items():
        content = packages["atmosphere"][name]
        require(len(content) == expected["bytes"] and digest(content) == expected["sha256"],
                f"Browser evidence binding mismatch: {name}")
    for mode in browser["runs"].values():
        require(all(value == "passed" for value in mode["checks"].values()), "Browser check failed")
        require(all(row["viewport_width"] == row["document_width"] == 360
                    and row["overflow_elements"] == [] for row in mode["mobile_layout"].values()),
                "Mobile layout differs")
    total_fields = ("case_count", "model_calls", "model_responses", "raw_exact_count", "pipeline_exact_count",
                    "without_model_call", "raw_correct_abstention_count", "raw_abstention_target_count",
                    "raw_false_abstention_count", "raw_answerable_target_count",
                    "pipeline_correct_abstention_count", "pipeline_abstention_target_count",
                    "pipeline_false_abstention_count", "policy_changed_cases", "invalid_output_count",
                    "unavailable_count", "fallback_count")
    totals = {field: sum(row[field] for row in suites.values()) for field in total_fields}
    require(totals["case_count"] == 216 and totals["model_calls"] == 215, "Incomplete full regression cycle")
    log_tests = {}
    for name in ("python-tests.log", "observation-tests.log", "legacy-concave-tests.log"):
        log = packages["atmosphere"][name].decode()
        require(log.rstrip().endswith("OK"), f"Test log is not accepted: {name}")
        log_tests[name] = int(re.search(r"Ran (\d+) tests in", log).group(1))
    node_log = packages["atmosphere"]["node-tests.log"].decode()
    require("fail 0" in node_log and "skipped 0" in node_log, "Node test result failed")
    log_tests["node-tests.log"] = int(re.search(r"tests (\d+)", node_log).group(1))
    result = {
        "schema": "keum.pr12-retained-ci-audit.v1", "status": "verified",
        "pr": 12, "head_sha": HEAD, "workflow_checkout_sha": CHECKOUT, "main_merge_sha": MERGE,
        "evidence_scope": "Original PR #12 CI at c349761; not results of the later atmosphere-limits implementation",
        "recount_scope": "Independent JSON response/selected-ID/gold-set recount plus original acceptance and byte bindings",
        "new_model_inference_during_preservation": False, "new_model_inference_during_original_workflows": True,
        "independent_holdout": False, "independent_human_validation": False,
        "all_original_suite_gates_passed": all(row["gates_passed"] for row in suites.values()),
        "integration_accepted": True, "suites": suites, "totals": totals,
        "all_cases_exact": totals["pipeline_exact_count"] == totals["case_count"],
        "raw_exact_fraction": totals["raw_exact_count"]/totals["model_responses"],
        "pipeline_exact_fraction": totals["pipeline_exact_count"]/totals["case_count"],
        "model": {"name": "qwen2.5:3b", "digest": MODEL, "runtime_image": IMAGE, "runtime_version": "0.40.20"},
        "atmosphere": {"browser_status": browser["status"], "test_counts_from_actual_logs": log_tests,
                       "browser_check_groups": sum(len(mode["checks"]) for mode in browser["runs"].values()),
                       "browser_version": browser["browser_version"],
                       "source_binding_sha256": browser["source_binding_sha256"],
                       "all_eight_mobile_tab_layouts_360": True,
                       "page_errors": [], "console_errors": [], "external_requests": []},
    }
    return result, residuals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    commits = {name: read(ROOT / "commits" / (name+".json"))
               for name in ("head", "workflow_checkout", "main_merge")}
    require(commits["head"]["sha"] == HEAD and commits["workflow_checkout"]["sha"] == CHECKOUT
            and commits["main_merge"]["sha"] == MERGE, "Commit identity changed")
    trees = {row["tree"]["sha"] for row in commits.values()}
    require(len(trees) == 1, "PR head, workflow checkout and actual merge trees differ")
    packages, verification = archives(args.write)
    preserve_selected(packages, args.write)
    summary, residuals = summarize(packages)
    summary["verified_identical_git_tree_sha"] = next(iter(trees))
    keep("artifact-byte-verification.json", encoded(verification), args.write)
    keep("metrics-summary.json", encoded(summary), args.write)
    keep("residual-cases.json", encoded(residuals), args.write)
    inventory = {p.relative_to(ROOT).as_posix(): {"bytes": p.stat().st_size, "sha256": digest(p.read_bytes())}
                 for p in sorted(ROOT.rglob("*")) if p.is_file() and p.name != "manifest.json"
                 and "__pycache__" not in p.parts}
    keep("manifest.json", encoded({"head_sha": HEAD, "files": inventory}), args.write)
    print(json.dumps({"status": "verified", "head_sha": HEAD, "totals": summary["totals"],
                      "all_original_suite_gates_passed": summary["all_original_suite_gates_passed"],
                      "all_cases_exact": summary["all_cases_exact"],
                      "preserved_files": len(inventory)}, indent=2))


if __name__ == "__main__":
    main()
