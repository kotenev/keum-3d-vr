"""Source-bound development replay of the opt-in literal-relation adapter.

Original reports, responses, gold and frozen policies are preserved. The 216-case
archive and six 216-case repeat blocks are exposed regression evidence; this
command creates no inference, human validation, or independent holdout.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
from pathlib import Path

from research_tools import selector_literal_relations as relations
from research_tools.keum_v22_evidence import audit_selection_report, digest, read, require
from research_tools.test_selector_literal_relations import synthetic_cases
from evaluate_selection import fixture_context, registry_text, validate_benchmark
from grounded_answer import evidence
from knowledge_graph import build, retrieve
from selection_policy import selector_request_hints

ROOT = Path(__file__).resolve().parents[1]
BASE = "data/selector_completion_2026-12-11/v11_1"
REPEATS = "data/selector_completion_2026-12-11/v11_1_counterfactual/replay-01"
BENCHMARKS = (
    "data/rag_selection_benchmark_current.json", "data/rag_selection_holdout_2026-12-03.json",
    "data/rag_selection_challenge_2026-12-03.json", "data/isolated_rag_2026-12-04/benchmark.json",
    "data/isolated_rag_2026-12-06/benchmark.json",
)
SUITES = ("bilingual_2026_12_04", "challenge", "fixture", "holdout", "isolated_2026_12_06")
CODE_PATHS = ("research_tools/selector_literal_relations.py", "research_tools/selector_relation_replay.py",
              "research_tools/test_selector_literal_relations.py", "research_tools/keum_v22_evidence.py",
              "concept_engine/selection_policy.py", "concept_engine/grounded_answer.py",
              "concept_engine/evaluate_selection.py", "concept_engine/knowledge_graph.py",
              "concept_engine/lexical_retrieval.py", "concept_engine/knowledge_platform.py")


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def source_reports(root=ROOT):
    bundle = read(Path(root) / BASE / "bundle.json")
    reports = []
    for row in bundle["reports"]:
        if row["kind"] == "rag":
            reports.append(("v11_1_single_run", row["name"], BASE + "/" + row["path"]))
        elif row["kind"] == "integration":
            for suite, name in (("fixture", "live.json"), ("holdout", "holdout-live.json"), ("challenge", "challenge-live.json")):
                reports.append(("v11_1_single_run", suite, BASE + "/" + row["directory"] + "/" + name))
        else:
            raise ValueError("Unexpected report group")
    require(len(reports) == 5, "Single-run report inventory must include exactly five suites")
    for repeat in range(1, 7):
        for suite in SUITES:
            reports.append(("six_paired_blocks", f"r{repeat:02d}-{suite}", f"{REPEATS}/reports/r{repeat:02d}-{suite}-candidate.json.gz"))
    return reports


def replay(root=ROOT):
    root = Path(root)
    require(root.resolve() == ROOT.resolve(), "Replay must use this checked-out implementation and its bound default registry")
    graph = build()
    registry_sha = digest(registry_text(graph))
    bindings = {}

    def bound(path):
        raw = (root / path).read_bytes()
        bindings[path] = {"sha256": sha(raw), "bytes": len(raw)}
        return read(root / path)

    for path in CODE_PATHS:
        raw = (root / path).read_bytes()
        bindings[path] = {"sha256": sha(raw), "bytes": len(raw)}
    for path in ("data/catalog.json", "data/references.json", BASE + "/bundle.json", REPEATS + "/summary.json"):
        bound(path)
    benchmarks = {}
    for path in BENCHMARKS:
        benchmark = bound(path)
        validate_benchmark(benchmark, graph)
        benchmarks[digest(benchmark)] = (path, benchmark)
    cache, reports, all_rows = {}, [], []
    for cohort, name, path in source_reports(root):
        original = bound(path)
        require(original.get("benchmark_sha256") in benchmarks, "Unexpected benchmark")
        benchmark_path, benchmark = benchmarks[original["benchmark_sha256"]]
        source_audit = audit_selection_report(original, benchmark)
        audited = {row["id"]: row for row in source_audit["cases"]}
        require(original.get("registry_text_sha256") == registry_sha, "Current registry differs from retained report")
        cases = {case["id"]: case for case in benchmark["cases"]}
        rows = []
        for captured in original["cases"]:
            cid = captured["id"]
            key = (original["benchmark_sha256"], original["retrieval_mode"], original["k"], cid)
            if key not in cache:
                case = cases[cid]
                ctx = fixture_context(graph, case) if original["retrieval_mode"] == "fixture" else retrieve(graph, case["query"], original["k"])
                visible = evidence(ctx)
                cache[key] = (ctx, {"retrieved_ids": [hit["concept"]["id"] for hit in ctx["results"]],
                                    "visible_ids": [row["concept_id"] for row in visible],
                                    "selector_context_sha256": digest({"query": case["query"], "evidence": visible}),
                                    "selector_request_analysis_sha256": digest(selector_request_hints(ctx))})
            ctx, expected_context = cache[key]
            require(all(captured.get(field) == value for field, value in expected_context.items()),
                    "Retained retrieval, visible text, or request hints changed: " + cid)
            baseline_correct = audited[cid]["pipeline_correct"]
            if captured["selection_status"] in relations.VALID_SELECTION:
                ids, policy = relations.apply_policy(ctx, captured["selected_ids"])
                require(policy["baseline_effective_ids"] == captured["effective_selected_ids"],
                        "Current frozen baseline differs from archived policy: " + cid)
                correct = set(ids) == set(captured["expected_ids"])
            else:
                ids, correct, policy = captured["effective_selected_ids"], baseline_correct, None
            row = {"cohort": cohort, "report": name, "id": cid, "query": captured["query"],
                   "expected_ids": captured["expected_ids"], "raw_selected_ids": captured["selected_ids"],
                   "retained_raw_response_sha256": digest(captured["selector_response"]),
                   "baseline_effective_ids": captured["effective_selected_ids"], "candidate_effective_ids": ids,
                   "baseline_correct": baseline_correct, "candidate_correct": correct,
                   "transition": "improved" if correct and not baseline_correct else "regressed" if baseline_correct and not correct else "unchanged",
                   "relation_request_recognized": bool(policy and policy["relation_contract"]),
                   "candidate_reason": policy["reason"] if policy else "invalid_or_absent_model_response_unchanged",
                   "policy": policy if policy and policy["relation_contract"] else None}
            rows.append(row)
        all_rows.extend(rows)
        reports.append({"cohort": cohort, "name": name, "source_report": path,
                        "source_report_sha256": digest(original), "benchmark": benchmark_path,
                        "case_count": len(rows), "raw_exact_count": source_audit["raw_exact_count"],
                        "raw_evaluated_count": source_audit["raw_evaluated_count"],
                        "baseline_pipeline_exact_count": source_audit["pipeline_exact_count"],
                        "candidate_pipeline_exact_count": sum(row["candidate_correct"] for row in rows),
                        "changed_decisions": sum(row["baseline_effective_ids"] != row["candidate_effective_ids"] for row in rows)})
    summaries = {}
    for cohort in ("v11_1_single_run", "six_paired_blocks"):
        selected = [row for row in all_rows if row["cohort"] == cohort]
        summaries[cohort] = {"cases": len(selected), "baseline_exact": sum(row["baseline_correct"] for row in selected),
                             "candidate_exact": sum(row["candidate_correct"] for row in selected),
                             "improvements": sum(row["transition"] == "improved" for row in selected),
                             "regressions": sum(row["transition"] == "regressed" for row in selected),
                             "recognized_relation_requests": sum(row["relation_request_recognized"] for row in selected),
                             "unsupported_selected_records_replaced_with_abstention": sum(bool(
                                 not row["baseline_correct"] and row["baseline_effective_ids"] and not row["candidate_effective_ids"]
                                 and row["relation_request_recognized"]) for row in selected)}
    require(summaries["v11_1_single_run"]["cases"] == 216 and summaries["six_paired_blocks"]["cases"] == 1296,
            "Incomplete retained evaluation cohorts")
    contrast_results = []
    for case in synthetic_cases():
        ids, policy = relations.apply_policy(case["context"], case["raw_ids"])
        contrast_results.append({"id": case["id"], "expected_ids": case["expected_ids"], "actual_ids": ids,
                                 "passed": ids == case["expected_ids"], "policy": policy})
    report = {"schema": "keum.literal-relation-development-replay.v1", "policy_version": relations.VERSION,
              "source_bindings": bindings, "registry_text_sha256": registry_sha, "cohorts": summaries,
              "reports": reports, "synthetic_contrasts": {"cases": len(contrast_results),
                  "passed": sum(row["passed"] for row in contrast_results),
                  "authorship": "AI-authored during implementation; exposed development controls"},
              "changed_cases": [row for row in all_rows if row["baseline_effective_ids"] != row["candidate_effective_ids"]],
              "historical_artifacts_modified": False, "gold_modified": False, "raw_responses_modified": False,
              "new_model_inference": False, "new_model_calls": 0, "independent_human_validation": False,
              "independent_holdout": False, "production_policy_promoted": False,
              "acceptance": "development_only_with_recorded_accuracy_regressions" if any(
                  row["regressions"] for row in summaries.values()) else "development_only_not_independently_validated",
              "scope": "Literal relation evidence policy; generic 'triangle with image of eye' does not assert inside. Abstention may improve evidence discipline while reducing exact match against exposed relevance labels. No source descriptions or gold labels are rewritten."}
    details = {"cases": all_rows, "synthetic_contrasts": contrast_results}
    fixtures = {"schema": "keum.literal-relation-synthetic-contrast-suite.v1", "authorship": "AI-authored development",
                "independent_human_validation": False, "independent_holdout": False,
                "seen_during_implementation": True, "cases": synthetic_cases()}
    return report, details, fixtures


def outputs(root=ROOT):
    report, details, fixtures = replay(root)
    return report, {"report.json": encoded(report), "case-results.json.gz": gzip.compress(encoded(details), mtime=0),
                    "synthetic-contrasts.json": encoded(fixtures)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "verify"))
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        report, docs = outputs()
        manifest = {"schema": "keum.literal-relation-replay-bundle.v1",
                    "files": {name: {"sha256": sha(raw), "bytes": len(raw)} for name, raw in docs.items()}}
        docs["manifest.json"] = encoded(manifest)
        if args.action == "prepare":
            args.directory.mkdir(parents=True, exist_ok=False)
            for name, raw in docs.items():
                (args.directory / name).write_bytes(raw)
        else:
            for name, raw in docs.items():
                require((args.directory / name).read_bytes() == raw, "Development replay differs: " + name)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.exit(2, "relation replay blocked: " + str(exc) + "\n")
    print(json.dumps({"status": report["acceptance"], "cohorts": report["cohorts"],
                      "synthetic_contrasts": report["synthetic_contrasts"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
