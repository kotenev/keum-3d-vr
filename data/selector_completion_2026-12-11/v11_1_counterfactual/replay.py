"""Posthoc policy-only replay of every retained first-v11 candidate block report.

Run with Python -I -B and --source pointing at the clean, exact v11.1 checkout.
Only output into a new directory. No model calls, raw edits, or changed gold.
This archival analysis is deliberately separate from production policy code.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile


SOURCE_COMMIT = "5a5f6669fe5ba3d8bc3863e3b6b0cf1716715359"
SOURCE_TREE = "a8a466297a249f16a8ab294445ce05328e5c1175"
FREEZE_SHA256 = "b543184e4e1c38e692b48fcaaf6ff2109b5ed5db5edc0bdde2b055a575a2e36e"
PLAN_SHA256 = "6e5567939c6d6ab1b9ad16fe75570a89c37f3b255b6af654f296ae5e3b04409d"
ARCHIVES = {
    1: (16168855277, "08590369535b27b722aca1ec86853bccd7ba4eaa168d0571137377fc0d48f659", 797064),
    2: (16176298037, "2164b5ca1f4d99966b9700722f15febf005dbe9f30543c358829fe57501b0c08", 829332),
    3: (16175841483, "5c3de5768bc1a2c6a5717b583ef59b430754e66f48e58265bd53ef6251b61e38", 803676),
    4: (16177035441, "5f6a3f47edfd164bdd7fada8ff4c72100170cf334142ec5ea6ff71ed624414d8", 796534),
    5: (16176136450, "d57c093e29b8fa7e0a80d892fc9f9bfd6578f38fe54fcb2772c80592c1851f84", 797991),
    6: (16172126043, "033b2f57bbea8e25227c57e239cbf75cf5b17a5b9947929d25be2b045964161c", 811658),
}
BENCHMARKS = {
    "bilingual_2026_12_04": "data/isolated_rag_2026-12-04/benchmark.json",
    "isolated_2026_12_06": "data/isolated_rag_2026-12-06/benchmark.json",
    "fixture": "data/rag_selection_benchmark_current.json",
    "holdout": "data/rag_selection_holdout_2026-12-03.json",
    "challenge": "data/rag_selection_challenge_2026-12-03.json",
}
EXTRA_IMMUTABLE_CASE_FIELDS = (
    "kind", "retrieval_recall", "retrieval_precision", "reciprocal_rank",
    "visible_recall", "context_complete",
)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def write_new(path, value, *, compressed=False):
    raw = json_bytes(value)
    content = gzip.compress(raw, mtime=0) if compressed else raw
    with path.open("xb") as stream:
        stream.write(content)
    return {"path": path.name, "sha256": sha(content), "size_bytes": len(content),
            "decoded_sha256": sha(raw), "decoded_size_bytes": len(raw)}


def safe_path(root, relative):
    path = (root / relative).resolve()
    require(path.is_relative_to(root), "Path escaped its evidence/source root")
    return path


def git(source, *arguments):
    return subprocess.check_output(
        ["git", "-C", str(source), *arguments], text=True,
        env={key: value for key, value in os.environ.items()
             if not key.startswith("GIT_")},
    ).strip()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--evidence-root", required=True, type=Path)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    args = parser.parse_args(argv)
    source, evidence_root = args.source.resolve(), args.evidence_root.resolve()
    plan_path, output = args.plan.resolve(), args.out_dir.resolve()
    require(sys.flags.isolated and sys.dont_write_bytecode,
            "Invoke with Python -I -B to isolate imports and leave the exact source unchanged")
    require(not output.exists() and not output.is_relative_to(source),
            "Preserve all existing outputs and the immutable source checkout")
    require(git(source, "rev-parse", "HEAD") == SOURCE_COMMIT, "Wrong source commit")
    require(git(source, "rev-parse", "HEAD^{tree}") == SOURCE_TREE, "Wrong source tree")
    require(git(source, "status", "--porcelain=v1", "--untracked-files=all") == "",
            "Exact source checkout must be clean")
    require(sha(plan_path.read_bytes()) == PLAN_SHA256, "Input plan changed")
    plan = json.loads(plan_path.read_bytes())
    require((plan["source_commit"], plan["source_tree"]) == (SOURCE_COMMIT, SOURCE_TREE),
            "Plan source identity differs")
    audit_path = safe_path(plan_path.parent, plan["original_audit_file"])
    require(sha(audit_path.read_bytes()) == plan["original_audit_sha256"], "Original audit changed")
    audit = json.loads(audit_path.read_bytes())
    require(audit["status"] == "verified" and audit["preregistered_status"] == "complete_six_blocks_audited",
            "Require the original complete six-block audit")
    require(audit["source_commits"]["candidate"] == plan["original_candidate_commit"],
            "Original candidate source changed")
    tasks = plan["reports"]
    require(len(tasks) == 30 and len({task["run_id"] for task in tasks}) == 30,
            "All 30 distinct candidate reports required")
    require(Counter((task["block"], task["suite"]) for task in tasks) ==
            Counter({(block, suite): 1 for block in ARCHIVES for suite in BENCHMARKS}),
            "Each of the six blocks must contain exactly the five original suites")
    for key in list(os.environ):
        if key.startswith("KEUM_") or key == "PYTHONPATH":
            del os.environ[key]
    os.chdir(source)

    # After the source identity check, no socket or process can provide a model
    # answer or execute a different policy. Even failed attempts fail the audit.
    def forbid_external_execution(event, unused_args):
        if event.startswith("socket.") or event in {
            "subprocess.Popen", "os.system", "os.posix_spawn", "os.fork",
            "os.forkpty", "os.exec", "os.execve", "os.spawn",
        }:
            raise RuntimeError("Network/process operation forbidden during policy replay: " + event)
    sys.addaudithook(forbid_external_execution)
    sys.path[0:0] = [str(source / "concept_engine"), str(source)]

    from evaluate_selection import (IMPLEMENTATION_FILES, build, check_gates, digest,
                                    evaluate, registry_text, validate_benchmark)
    from evidence_tools.selector_policy_replay import IMMUTABLE_CASE_FIELDS, compare_cases
    from selection_policy import POLICY_VERSION
    from validation.current_rag import verify

    frozen_before = verify(source)
    require(frozen_before["manifest_sha256"] == FREEZE_SHA256, "Wrong original v11.1 freeze")
    imported_modules = {}
    for module_name in (
        "evaluate_selection", "selection_policy", "grounded_answer", "knowledge_graph",
        "knowledge_platform", "lexical_retrieval", "evidence_tools.selector_policy_replay",
        "validation.current_rag",
    ):
        module_path = Path(sys.modules[module_name].__file__).resolve()
        require(module_path.is_relative_to(source), "Imported outside pinned source: " + module_name)
        imported_modules[module_name] = {
            "path": module_path.relative_to(source).as_posix(), "sha256": sha(module_path.read_bytes()),
        }
    bindings = {name: sha((source / "concept_engine" / name).read_bytes()) for name in IMPLEMENTATION_FILES}
    graph = build()
    graph_sha = digest(registry_text(graph))
    archive_cache = {}
    rows, report_summaries = [], []
    output.mkdir(parents=True, exist_ok=False)
    reports_dir = output / "reports"
    reports_dir.mkdir()
    write_new(output / "source-verification-before.json", frozen_before)
    for index, task in enumerate(tasks, 1):
        block, suite, run_id = task["block"], task["suite"], task["run_id"]
        artifact_id, archive_sha, archive_size = ARCHIVES[block]
        require(task["arm"] == "candidate" and task["benchmark"] == BENCHMARKS[suite],
                "Only the exact original candidate suite is permitted")
        require((task["artifact_id"], task["archive_sha256"], task["archive_size_bytes"]) ==
                (artifact_id, archive_sha, archive_size), "Archive identity differs from observed receipt")
        require(task["zip_member"] == "execution/attempts/" + run_id + "/live.json",
                "Report ZIP member differs from original attempt")
        archive_path = safe_path(evidence_root, task["archive_path"])
        if block not in archive_cache:
            archive_raw = archive_path.read_bytes()
            require(sha(archive_raw) == archive_sha and len(archive_raw) == archive_size,
                    "Original GitHub ZIP bytes changed")
            archive_cache[block] = archive_raw
        with zipfile.ZipFile(io.BytesIO(archive_cache[block])) as archive:
            require(archive.namelist().count(task["zip_member"]) == 1, "Duplicated ZIP report member")
            original_raw = archive.read(task["zip_member"])
        require(sha(original_raw) == task["original_report_sha256"] and
                len(original_raw) == task["original_report_size_bytes"], "Original live report bytes changed")
        original = json.loads(original_raw)
        require(original["mode"] == "live" and original["case_count"] == len(original["cases"]),
                "Require a complete original live report")
        require(len({case["id"] for case in original["cases"]}) == len(original["cases"]),
                "Original report duplicates a case")
        require(original["configured_gates"] == task["gates"] and
                original["retrieval_mode"] == task["retrieval"], "Original controls differ from registered plan")
        benchmark_path = safe_path(source, task["benchmark"])
        benchmark = validate_benchmark(json.loads(benchmark_path.read_bytes()), graph)
        require(digest(benchmark) == original["benchmark_sha256"] and
                sha(benchmark_path.read_bytes()) == original["benchmark_file_sha256"],
                "Original benchmark/gold changed")
        require(graph_sha == original["registry_text_sha256"], "Original registry text changed")
        require({name: sha(safe_path(source, name).read_bytes()) for name in original["input_files_sha256"]} ==
                original["input_files_sha256"], "Original registry input bytes changed")
        responses = {case["id"]: case["selector_response"] for case in original["cases"]}
        result = evaluate(graph, benchmark, mode="replay", retrieval=original["retrieval_mode"],
                          k=original["k"], suite=original["suite"], responses=responses,
                          timeout=original["evaluation_timeout_seconds"],
                          request_timeout=original["model_configuration"]["request_timeout_seconds"])
        comparisons = compare_cases(original, result)
        for before, after in zip(original["cases"], result["cases"]):
            for field in EXTRA_IMMUTABLE_CASE_FIELDS:
                require(before[field] == after[field], "Immutable retrieval field changed: " + field)
        for field in original["selection_quality"]:
            if not field.startswith("latency_"):
                require(original["selection_quality"][field] == result["selection_quality"][field],
                        "Raw aggregate metric changed: " + run_id + ":" + field)
        for field in ("retrieval_configuration", "context_configuration", "retrieval", "k"):
            require(original[field] == result[field], "Original retrieval/context configuration changed: " + field)
        failures = check_gates(result, **original["configured_gates"])
        result.update(
            configured_gates=original["configured_gates"], gate_failures=failures, gates_passed=not failures,
            input_files_sha256=original["input_files_sha256"], benchmark_file_sha256=original["benchmark_file_sha256"],
            new_model_inference=False, source_commit=SOURCE_COMMIT, source_tree=SOURCE_TREE,
            replay_source_report_sha256=sha(original_raw),
            replay_source_report_canonical_sha256=digest(original),
            replay_source_implementation_sha256=original["implementation_sha256"],
            replay_scope="posthoc_v11_1_policy_on_original_v11_six_block_responses_not_new_inference",
            independent_holdout=False, independent_human_validation=False,
        )
        report_file = write_new(reports_dir / (run_id + ".json.gz"), result, compressed=True)
        report_file["path"] = "reports/" + report_file["path"]
        for row in comparisons:
            row.update(run_id=run_id, block=block, suite=suite)
        rows.extend(comparisons)
        summary = {
            "run_id": run_id, "block": block, "suite": suite,
            "case_count": len(comparisons),
            "raw_completed": sum(row["raw_completed"] for row in comparisons),
            "raw_exact": sum(row["raw_exact"] is True for row in comparisons),
            "pipeline_exact_before": sum(row["pipeline_exact_before"] for row in comparisons),
            "pipeline_exact_after": sum(row["pipeline_exact_after"] for row in comparisons),
            "configured_gates": original["configured_gates"], "gates_passed": not failures,
            "gate_failures": failures, "original_report_sha256": sha(original_raw),
            "counterfactual_report": report_file,
        }
        report_summaries.append(summary)
        print(json.dumps({"report": index, **{key: summary[key] for key in (
            "run_id", "raw_exact", "pipeline_exact_before", "pipeline_exact_after", "gates_passed")}}), flush=True)

    require(bindings == {name: sha((source / "concept_engine" / name).read_bytes()) for name in IMPLEMENTATION_FILES},
            "Source implementation changed during replay")
    frozen_after = verify(source)
    require(frozen_after == frozen_before, "Original frozen source changed during replay")
    write_new(output / "source-verification-after.json", frozen_after)
    counts = {key: sum(report[key] for report in report_summaries) for key in (
        "case_count", "raw_completed", "raw_exact", "pipeline_exact_before", "pipeline_exact_after")}
    require((counts["case_count"], counts["raw_completed"], counts["raw_exact"], counts["pipeline_exact_before"]) ==
            (1296, 1290, 1260, 1290), "Original candidate cohort/counts changed")
    expected = audit["totals"]["candidate"]
    for ours, original in (("case_count", "case_count"), ("raw_completed", "raw_completed"),
                          ("raw_exact", "raw_exact"), ("pipeline_exact_before", "pipeline_exact")):
        require(counts[ours] == expected[original], "Original source audit disagrees with replay input")
    changes = [row for row in rows if set(row["effective_ids_before"]) != set(row["effective_ids_after"])]
    fixes = [row for row in rows if not row["pipeline_exact_before"] and row["pipeline_exact_after"]]
    regressions = [row for row in rows if row["pipeline_exact_before"] and not row["pipeline_exact_after"]]
    residuals = [row for row in rows if not row["pipeline_exact_after"]]
    groups = {}
    for dimension in ("block", "suite"):
        grouped = defaultdict(list)
        for report in report_summaries:
            grouped[report[dimension]].append(report)
        groups[dimension] = [{dimension: key, "report_count": len(reports),
            **{metric: sum(report[metric] for report in reports) for metric in counts},
            "all_original_gates_passed": all(report["gates_passed"] for report in reports)}
            for key, reports in sorted(grouped.items())]
    full_comparisons = write_new(output / "case-comparisons.json.gz", rows, compressed=True)
    primary = [row for row in rows if row["id"] != "isolated-20261206-040"]
    summary = {
        "schema": "keum.selector-v11.1-repeat-counterfactual.v1", "status": "reproduced",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "role": "posthoc_counterfactual_policy_only_replay",
        "scope": "All 30 original candidate reports; six repeated evaluations of the same exposed 216 cases.",
        "source_commit": SOURCE_COMMIT, "source_tree": SOURCE_TREE, "policy_version": POLICY_VERSION,
        "original_candidate_commit": plan["original_candidate_commit"],
        "original_workflow_run_id": plan["original_workflow_run_id"],
        "original_harness_commit": plan["original_harness_commit"],
        "freeze_manifest_sha256": frozen_before["manifest_sha256"],
        "implementation_sha256": bindings, "imported_modules": imported_modules,
        "input_plan_sha256": sha(plan_path.read_bytes()), "analysis_script_sha256": sha(Path(__file__).read_bytes()),
        "original_audit_sha256": plan["original_audit_sha256"],
        "reports_replayed": len(report_summaries), "counts": counts,
        "all_original_gates_passed": all(report["gates_passed"] for report in report_summaries),
        "raw_responses_unchanged": True, "raw_aggregate_metrics_unchanged_except_replay_latency": True,
        "gold_changed": False, "retrieval_changed": False, "visible_text_changed": False,
        "thresholds_changed": False, "original_evidence_modified": False,
        "source_snapshots_modified": False, "production_policy_modified": False,
        "immutable_case_fields": list(IMMUTABLE_CASE_FIELDS) + list(EXTRA_IMMUTABLE_CASE_FIELDS),
        "request_analysis_hints_allowed_to_change": True,
        "network_and_process_audit_guard": "enabled throughout source verification and all policy replay",
        "source_verified_before_and_after": True,
        "new_model_inference": False, "new_independent_observations": 0,
        "independent_holdout": False, "independent_human_validation": False,
        "analyst_exposed_to_original_residuals_and_gold": True,
        "causal_prompt_effect_established": False, "generalization_established": False,
        "original_same_host_experiment_fulfilled": False, "significance_testing_performed": False,
        "fixes": len(fixes), "new_pipeline_regressions": len(regressions),
        "changed_outputs": len(changes), "remaining_error_occurrences": len(residuals),
        "remaining_unique_question_ids": len({row["id"] for row in residuals}),
        "residuals_by_id": dict(Counter(row["id"] for row in residuals)),
        "fixed_by_id": dict(Counter(row["id"] for row in fixes)),
        "sensitivity_excluding_ambiguous_040": {
            "case_count": len(primary),
            "pipeline_exact_before": sum(row["pipeline_exact_before"] for row in primary),
            "pipeline_exact_after": sum(row["pipeline_exact_after"] for row in primary),
            "acceptance_gates_applied": False,
        },
        "by_block": groups["block"], "by_suite": groups["suite"],
        "reports": report_summaries, "changed_cases": changes,
        "regressions": regressions, "remaining_pipeline_errors": residuals,
        "full_case_comparisons": full_comparisons,
    }
    write_new(output / "summary.json", summary)
    print(json.dumps({key: summary[key] for key in (
        "status", "counts", "all_original_gates_passed", "fixes", "new_pipeline_regressions",
        "remaining_error_occurrences", "residuals_by_id")}, indent=2), flush=True)
    return int(bool(regressions or not summary["all_original_gates_passed"]))


if __name__ == "__main__":
    raise SystemExit(main())
