"""Reproduce KEUM 2.2 RAG and metadata review evidence from pinned CI ZIPs.

This command reads original archived bytes, verifies every archive/member and
benchmark hash, replays all retained model outputs, and makes a review queue.
It performs no network access, model inference, metadata resolution or gold edit.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from research_tools.keum_v22_evidence import (BASELINE_FAILURES, audit_selection_report,
    digest, read, regression_report, require, review_queue, save, strict_json)
from research_tools.keum_v22_selector import build, evaluate_captured


def file_sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_archive(input_dir, artifact):
    """Reassemble exact ordered bytes, checking parts and the original ZIP.

    The logical file/hash/size always refer to the unchanged CI archive.
    Optional parts only change repository storage to fit transport limits.
    """
    input_dir = Path(input_dir)
    filename = artifact["file"]
    require(isinstance(filename, str) and Path(filename).name == filename,
            "invalid archive name")
    if "parts" in artifact:
        parts = artifact["parts"]
        require(isinstance(parts, list) and len(parts) >= 2, "archive parts must be an ordered list")
        seen, payloads = set(), []
        for part in parts:
            name = part["file"]
            require(isinstance(name, str) and Path(name).name == name and name not in seen,
                    "invalid/duplicate archive part name")
            seen.add(name)
            payload = (input_dir / name).read_bytes()
            require(len(payload) == part["byte_length"] and hashlib.sha256(payload).hexdigest() == part["sha256"],
                    "archive part hash/size mismatch: " + name)
            payloads.append(payload)
        payload = b"".join(payloads)
    else:
        payload = (input_dir / filename).read_bytes()
    require(len(payload) == artifact["byte_length"] and hashlib.sha256(payload).hexdigest() == artifact["sha256"],
            "source archive hash/size mismatch: " + filename)
    return payload


def checked_member(archive_bytes, member, expected_sha):
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as handle:
        require(handle.namelist().count(member) == 1, "missing or duplicate archive member")
        require(handle.getinfo(member).file_size <= 100_000_000, "archive member exceeds evidence limit")
        payload = handle.read(member)
    require(hashlib.sha256(payload).hexdigest() == expected_sha, "archive member hash mismatch")
    return strict_json(payload)


def generate(manifest_path, output):
    manifest_path, output = Path(manifest_path), Path(output)
    manifest = read(manifest_path)
    require(manifest.get("schema") == "keum.v22-evidence-input-manifest.v1", "unknown input manifest")
    require(not output.exists(), "output already exists; choose a fresh evidence directory")
    input_dir = manifest_path.parent
    archives = {}
    for artifact in manifest["artifacts"]:
        filename = artifact["file"]
        require(filename not in archives, "duplicate archive name")
        archives[filename] = load_archive(input_dir, artifact)
    # Validate all inputs before creating any derived files.
    inputs = []
    names = set()
    for suite in manifest["rag_suites"]:
        require(suite["name"] not in names and Path(suite["name"]).name == suite["name"], "invalid/duplicate suite name")
        names.add(suite["name"])
        require(suite["archive"] in archives, "suite archive not pinned")
        benchmark_path = (ROOT / suite["benchmark_path"]).resolve()
        require(benchmark_path.is_relative_to(ROOT) and file_sha(benchmark_path) == suite["benchmark_file_sha256"],
                "benchmark file hash mismatch")
        benchmark = read(benchmark_path)
        require(digest(benchmark) == suite["benchmark_sha256"], "benchmark semantic digest mismatch")
        source = checked_member(archives[suite["archive"]], suite["member"], suite["member_sha256"])
        inputs.append((suite["name"], source, benchmark))
    meta = manifest["bibliography"]
    require(meta["archive"] in archives, "bibliography archive not pinned")
    bibliography = checked_member(archives[meta["archive"]], meta["member"], meta["member_sha256"])
    graph = build()
    all_expected, all_actual, baseline_failures = {}, {}, set()
    suite_summaries, derived = [], {}
    for name, source, benchmark in inputs:
        recount = audit_selection_report(source, benchmark)
        candidate = evaluate_captured(graph, benchmark, source)
        baseline_failures.update(recount["wrong_pipeline_case_ids"])
        for row in candidate["cases"]:
            require(row["id"] not in all_expected, "case ID repeated across retained suites")
            all_expected[row["id"]] = row["expected_ids"]
            all_actual[row["id"]] = row["candidate_effective_ids"]
        summary = {"name": name, **{key: candidate[key] for key in (
            "case_count", "raw_evaluated_count", "raw_exact_count", "baseline_pipeline_exact_count",
            "candidate_pipeline_exact_count", "improved_case_ids", "regressed_case_ids", "wrong_candidate_case_ids")}}
        suite_summaries.append(summary)
        derived[f"{name}-recount.json"] = recount
        derived[f"{name}-candidate.json"] = candidate
    require(baseline_failures == BASELINE_FAILURES, "retained baseline failure inventory differs from the declared snapshot")
    queue = review_queue(bibliography)
    derived["bibliography-review-queue.json.gz"] = queue
    derived["bibliography-contradictions.json"] = {
        "schema": "keum.v22-bibliography-contradiction-packet.v1",
        "source_audit_sha256": digest(bibliography), "review_queue_sha256": digest(queue),
        "case_count": queue["unresolved_contradictions"],
        "findings": [r for r in queue["queue"] if r["classification"] in {"conflict", "invalid_value"}],
        "resolutions_applied": 0, "independent_human_validation": False}
    totals = {key: sum(row[key] for row in suite_summaries) for key in (
        "case_count", "raw_evaluated_count", "raw_exact_count", "baseline_pipeline_exact_count", "candidate_pipeline_exact_count")}
    summary = {"schema": "keum.v22-evidence-bundle.v1", "input_manifest_sha256": file_sha(manifest_path),
               "source_pull_request": manifest["source_pull_request"], "suites": suite_summaries,
               "totals": totals, "baseline_failure_ids": sorted(baseline_failures),
               "historical_regression": regression_report(all_expected, all_actual),
               "bibliography": {key: queue[key] for key in ("finding_count", "accounted_findings", "dispositions",
                   "queue_count", "unresolved_contradictions", "by_field", "by_classification", "resolutions_applied")},
               "new_model_inference": False, "new_model_calls": 0,
               "independent_human_validation": False, "gold_annotations_modified": False,
               "original_workflows_modified": False, "original_raw_gates_changed": False,
               "limitations": ["All 216 questions are exposed regression data with AI-authored gold.",
                   "A policy replay measures the combined pipeline; raw LLM correctness stays unchanged.",
                   "Literal field cues and catalog excerpts are not independent scientific validation.",
                   "Bibliography packets preserve unresolved findings and do not resolve them by a score or majority vote."]}
    derived["summary.json"] = summary
    output.mkdir(parents=True)
    files = []
    for filename, value in derived.items():
        value["report_sha256"] = digest(value)
        save(output / filename, value)
        files.append({"path": filename, "sha256": file_sha(output / filename), "byte_length": (output / filename).stat().st_size})
    output_manifest = {"schema": "keum.v22-evidence-output-manifest.v1", "input_manifest_sha256": file_sha(manifest_path),
                       "implementation_sha256": {str(path.relative_to(ROOT)): file_sha(path) for path in (
                           Path(__file__), ROOT / "research_tools/keum_v22_evidence.py", ROOT / "research_tools/keum_v22_selector.py")},
                       "outputs": files, "new_model_inference": False, "independent_human_validation": False}
    save(output / "output-manifest.json", output_manifest)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        summary = generate(args.manifest, args.output)
    except (ValueError, KeyError, TypeError, OSError, zipfile.BadZipFile) as exc:
        print("Evidence bundle rejected: " + str(exc), file=sys.stderr)
        return 2
    print(json.dumps({"status": "completed", "output": str(args.output), **summary["totals"],
                      "new_model_inference": False}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
