"""Apply the current policy to a complete preserved release, without inference.

This explicitly counterfactual replay permits changed request hints, unlike an
exact historical audit. Questions, gold, retrieval, visible text, raw response
bytes, raw selections and original quality gates must remain identical.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "concept_engine") not in sys.path:
    sys.path.insert(0, str(ROOT / "concept_engine"))

from evaluate_selection import (IMPLEMENTATION_FILES, build, check_gates, digest,
                                evaluate, registry_text, score_ids, validate_benchmark)
from evidence_tools.bundle import archive_members, read, require, safe_path, sha
from selection_policy import POLICY_VERSION
from validation.rag_regression import write_new

REVIEW = "data/selector_v10_residual_review_2026-12-07/complete-review.json"
REVIEW_SHA256 = "4a55337fd0dc0f2bb2ef9994b6a5a655ba8d3cdf7131b84268cd01fba93dbb08"
BENCHMARKS = {
    "bilingual_2026_12_04": "data/isolated_rag_2026-12-04/benchmark.json",
    "isolated_2026_12_06": "data/isolated_rag_2026-12-06/benchmark.json",
    "fixture": "data/rag_selection_benchmark_current.json",
    "holdout": "data/rag_selection_holdout_2026-12-03.json",
    "challenge": "data/rag_selection_challenge_2026-12-03.json",
}
IMMUTABLE_CASE_FIELDS = (
    "id", "query", "expected_ids", "retrieved_ids", "visible_ids",
    "selector_context_sha256", "selector_response", "selected_ids",
    "selection_attempted", "selection_status", "selection_scores",
)


def load_sources(root=ROOT, source_release="v10"):
    root = Path(root).resolve()
    require(source_release in {"v10", "v11"}, "Only explicitly preserved source releases are allowed")
    if source_release == "v10":
        review_path = safe_path(root, REVIEW)
        require(sha(review_path.read_bytes()) == REVIEW_SHA256, "Original complete review changed")
        review = read(review_path)
    else:
        from validation.current_rag import development_parent_v11
        review = development_parent_v11(root)
    source = review["sources"][source_release]
    bundle = safe_path(root, source["bundle"]["path"])
    require(sha(bundle.read_bytes()) == source["bundle"]["sha256"], "Original source bundle changed")
    require(set(source["original_reports"]) == set(BENCHMARKS), "All five original suites required")
    reports, archives = {}, {}
    for suite, spec in source["original_reports"].items():
        path = safe_path(root, spec["path"])
        raw = path.read_bytes()
        require(len(raw) == spec["size_bytes"] and sha(raw) == spec["sha256"],
                "Original report digest or size changed: " + suite)
        archive = safe_path(root, spec["zip"]["path"])
        if archive not in archives:
            archive_raw = archive.read_bytes()
            require(len(archive_raw) == spec["zip"]["size_bytes"] and
                    sha(archive_raw) == spec["zip"]["sha256"], "Original ZIP digest or size changed")
            archives[archive] = archive_members(archive)
        require(archives[archive][spec["zip_member"]] == raw, "Original report differs from ZIP member")
        report = read(path)
        require(report["mode"] == "live" and report["case_count"] == len(report["cases"]),
                "Only complete original live reports are accepted")
        require(len({case["id"] for case in report["cases"]}) == report["case_count"],
                "Original report has duplicate case IDs")
        reports[suite] = report
    require(sum(report["case_count"] for report in reports.values()) == 216, "Incomplete historical cohort")
    return review, reports


def compare_cases(original, replay):
    """Reject any input/raw drift before describing a policy-only change."""
    require(len(original["cases"]) == len(replay["cases"]), "Replay omitted cases")
    comparisons = []
    for before, after in zip(original["cases"], replay["cases"]):
        for field in IMMUTABLE_CASE_FIELDS:
            require(before[field] == after[field], "Immutable field changed: " + before["id"] + ":" + field)
        returned = after["returned_ids"]
        require(len(returned) == len(set(returned)) and
                set(returned) == set(after["effective_selected_ids"]) and
                set(returned).issubset(after["visible_ids"]), "Rendered IDs differ from effective visible selection")
        require(after["returned_evidence_scores"] == score_ids(returned, after["expected_ids"]) and
                after["valid_registry_citations"] == after["citation_count"] == len(returned),
                "Rendered evidence scores or literal citations differ")
        completed = before["selector_response"]["status"] == "response"
        if completed:
            raw_ids = json.loads(before["selector_response"]["response"])["concept_ids"]
            require(raw_ids == before["selected_ids"], "Raw JSON and recorded selection differ")
        expected = set(before["expected_ids"])
        comparisons.append({
            "id": before["id"], "query": before["query"], "expected_ids": before["expected_ids"],
            "raw_response": before["selector_response"], "raw_selected_ids": before["selected_ids"],
            "raw_completed": completed,
            "raw_exact": set(before["selected_ids"]) == expected if completed else None,
            "retrieved_ids": before["retrieved_ids"], "visible_ids": before["visible_ids"],
            "selector_context_sha256": before["selector_context_sha256"],
            "request_analysis_sha256_before": before["selector_request_analysis_sha256"],
            "request_analysis_sha256_after": after["selector_request_analysis_sha256"],
            "effective_ids_before": before["effective_selected_ids"],
            "effective_ids_after": after["effective_selected_ids"],
            "pipeline_exact_before": set(before["effective_selected_ids"]) == expected,
            "pipeline_exact_after": set(after["effective_selected_ids"]) == expected,
            "selection_policy_after": after["selection_policy"],
        })
    return comparisons


def replay(root=ROOT, *, require_frozen=False, reports_dir=None, source_release="v10"):
    root = Path(root).resolve()
    require(root == ROOT, "Replay executes this checkout only; use an isolated process for a different root")
    if reports_dir is not None:
        from validation.current_rag import output_location
        reports_dir = output_location(reports_dir, root)
    freeze = None
    if require_frozen:
        from validation.current_rag import verify
        freeze = verify(root)
    review, sources = load_sources(root, source_release)
    graph = build()
    bindings = {name: sha((root / "concept_engine" / name).read_bytes()) for name in IMPLEMENTATION_FILES}
    rows, suites, preflights = [], {}, {}
    for suite, original in sources.items():
        path = safe_path(root, BENCHMARKS[suite])
        benchmark = validate_benchmark(read(path), graph)
        require(digest(benchmark) == original["benchmark_sha256"] and
                sha(path.read_bytes()) == original["benchmark_file_sha256"], "Historical benchmark changed")
        require(digest(registry_text(graph)) == original["registry_text_sha256"], "Historical registry text changed")
        require({name: sha(safe_path(root, name).read_bytes()) for name in original["input_files_sha256"]} ==
                original["input_files_sha256"], "Historical graph input bytes changed")
        # A plain capture map is intentional: ordinary report replay rejects
        # changed hints. The comparisons below still enforce every immutable
        # input and response field, and this result is never a historical audit.
        responses = {case["id"]: case["selector_response"] for case in original["cases"]}
        result = evaluate(graph, benchmark, mode="replay", retrieval=original["retrieval_mode"],
                          k=original["k"], responses=responses, timeout=original["evaluation_timeout_seconds"],
                          request_timeout=original["model_configuration"]["request_timeout_seconds"])
        comparisons = compare_cases(original, result)
        for field in original["selection_quality"]:
            if not field.startswith("latency_"):
                require(original["selection_quality"][field] == result["selection_quality"][field],
                        "Raw aggregate metric changed: " + suite + ":" + field)
        for row in comparisons:
            row["suite"] = suite
        rows.extend(comparisons)
        gates = original["configured_gates"]
        failures = check_gates(result, **gates)
        result.update(configured_gates=gates, gate_failures=failures, gates_passed=not failures,
                      input_files_sha256=original["input_files_sha256"],
                      benchmark_file_sha256=sha(path.read_bytes()), new_model_inference=False,
                      replay_source_report_sha256=digest(original),
                      replay_source_implementation_sha256=original["implementation_sha256"],
                      replay_scope="counterfactual_current_policy_on_original_" + source_release + "_responses_not_new_inference")
        preflights[suite] = result
        suites[suite] = {
            "benchmark": BENCHMARKS[suite], "benchmark_file_sha256": sha(path.read_bytes()),
            "case_count": len(comparisons),
            "raw_completed": sum(row["raw_completed"] for row in comparisons),
            "raw_exact": sum(row["raw_exact"] is True for row in comparisons),
            "pipeline_exact_before": sum(row["pipeline_exact_before"] for row in comparisons),
            "pipeline_exact_after": sum(row["pipeline_exact_after"] for row in comparisons),
            "configured_gates": gates, "gate_failures": failures, "gates_passed": not failures,
            "raw_quality": result["selection_quality"], "pipeline_quality": result["end_to_end_quality"],
        }
    require(bindings == {name: sha((root / "concept_engine" / name).read_bytes()) for name in IMPLEMENTATION_FILES},
            "Implementation changed during policy replay")
    if require_frozen:
        require(verify(root) == freeze, "Freeze changed during policy replay")
    counts = {key: sum(suite[key] for suite in suites.values()) for key in
              ("case_count", "raw_completed", "raw_exact", "pipeline_exact_before", "pipeline_exact_after")}
    expected_counts = ((215, 205, 209) if source_release == "v10" else
                       (review["raw_completed"], review["raw_exact"], review["pipeline_exact"]))
    require((counts["raw_completed"], counts["raw_exact"], counts["pipeline_exact_before"]) == expected_counts,
            "Historical counts differ from the independently recounted source result")
    residual = {(row["suite"], row["id"]) for row in review["remaining_pipeline_errors"]}
    fixes = [row for row in rows if (row["suite"], row["id"]) in residual and row["pipeline_exact_after"]]
    regressions = [row for row in rows if row["pipeline_exact_before"] and not row["pipeline_exact_after"]]
    changes = [row for row in rows if set(row["effective_ids_before"]) != set(row["effective_ids_after"])]
    if reports_dir is not None:
        reports_dir.mkdir(parents=True, exist_ok=False)
        for suite, report in preflights.items():
            write_new(reports_dir / (suite + ".json"), report)
    source_review, source_review_sha = REVIEW, REVIEW_SHA256
    if source_release == "v11":
        from validation.current_rag import V11_DEVELOPMENT_PARENT, V11_DEVELOPMENT_PARENT_SHA256
        source_review, source_review_sha = V11_DEVELOPMENT_PARENT.as_posix(), V11_DEVELOPMENT_PARENT_SHA256
    return {
        "schema": "keum.selector-v11-policy-only-replay.v1",
        "status": "reproduced", "policy_version": POLICY_VERSION,
        "new_model_inference": False, "raw_responses_unchanged": True,
        "gold_changed": False, "thresholds_changed": False,
        "independent_holdout": False, "independent_human_validation": False,
        "causal_prompt_effect_established": False,
        "scope": "Counterfactual current policy on all original " + source_release + " responses; no future raw-model improvement is established.",
        "source_release": source_release,
        "source_review": source_review, "source_review_sha256": source_review_sha,
        "source_reports": review["sources"][source_release]["original_reports"],
        "implementation_sha256": bindings,
        "freeze_manifest_sha256": freeze["manifest_sha256"] if freeze else None,
        "candidate_preflight_reports_sha256": {name: digest(value) for name, value in preflights.items()},
        "counts": counts, "original_residual_count": len(residual), "residual_fixed_count": len(fixes),
        "new_pipeline_regressions": len(regressions), "changed_outputs_count": len(changes),
        "all_original_gates_passed": all(suite["gates_passed"] for suite in suites.values()),
        "higher_priority_gold_review": review["higher_priority_gold_review"],
        "policy_reasons": dict(Counter(row["selection_policy_after"].get("reason") for row in changes)),
        "suites": suites, "changed_cases": changes, "regressions": regressions, "cases": rows,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--require-frozen", action="store_true")
    parser.add_argument("--require-seven-fixes", action="store_true")
    parser.add_argument("--source-release", choices=("v10", "v11"), default="v10")
    parser.add_argument("--require-all-source-errors-fixed", action="store_true")
    parser.add_argument("--reports-dir", type=Path,
                        help="New directory for all five bound no-inference candidate preflights")
    args = parser.parse_args(argv)
    from validation.current_rag import output_location
    output = output_location(args.out, ROOT)
    result = replay(require_frozen=args.require_frozen, reports_dir=args.reports_dir, source_release=args.source_release)
    write_new(output, result)
    print(json.dumps({key: result[key] for key in ("status", "counts", "residual_fixed_count",
                     "new_pipeline_regressions", "all_original_gates_passed", "new_model_inference")}, indent=2))
    common_failure = result["new_pipeline_regressions"] or not result["all_original_gates_passed"]
    return int(bool(
        (args.require_seven_fixes and (result["residual_fixed_count"] != 7 or common_failure)) or
        (args.require_all_source_errors_fixed and
         (result["residual_fixed_count"] != result["original_residual_count"] or common_failure))
    ))


if __name__ == "__main__":
    raise SystemExit(main())
