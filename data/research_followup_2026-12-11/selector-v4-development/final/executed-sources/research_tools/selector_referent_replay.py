"""Replay qualified referent selection on frozen archives and retained PR17 CI.

Every context, raw response, gold label and original baseline is checked before
the opt-in adapter is evaluated. CI ZIPs retain their GitHub artifact digests.
This command performs no model inference and never promotes production policy.
"""
from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path
import zipfile

from research_tools import selector_relation_replay as previous
from research_tools import selector_referent_matching as candidate
from research_tools.test_selector_referent_matching import synthetic_cases
from research_tools.keum_v22_evidence import audit_selection_report, digest, read, require
from evaluate_selection import fixture_context, registry_text, validate_benchmark
from grounded_answer import evidence
from knowledge_graph import build, retrieve
from selection_policy import selector_request_hints

ROOT = Path(__file__).resolve().parents[1]
INPUTS = "data/selector_relation_candidate_2026-12-11/referent-v2-inputs"
CODE_PATHS = (*previous.CODE_PATHS, "research_tools/keum_v22_selector.py",
              "research_tools/selector_referent_matching.py", "research_tools/selector_referent_replay.py",
              "research_tools/test_selector_referent_matching.py")
EXPECTED = {"v11_1_single_run": 216, "six_paired_blocks": 1296,
            "pr17_retained_fresh_run": 216, "main_retained_96_case_run": 96}


def retained_ci_reports(bound):
    members = json.loads(bound(INPUTS + "/members.json"))
    metadata = json.loads(bound(INPUTS + "/github-artifacts.json"))
    require(members["schema"] == "keum.selector-referent-ci-members.v1", "Wrong CI member manifest")
    require(metadata["schema"] == "keum.selector-referent-ci-inputs.v1", "Wrong GitHub artifact metadata")
    artifacts = {row["id"]: row for row in metadata["artifacts"]}
    require(len(artifacts) == 4 and len(members["reports"]) == 8, "Incomplete CI artifact/report inventory")
    seen, archives = set(), {}
    for row in members["reports"]:
        artifact = artifacts[row["artifact_id"]]
        name = row["archive"]
        require(Path(name).name == name, "Archive must be a basename")
        if name not in archives:
            raw = bound(INPUTS + "/" + name)
            require(len(raw) == artifact["size_in_bytes"] and "sha256:" + previous.sha(raw) == artifact["digest"],
                    "Restored CI archive differs from GitHub digest")
            archives[name] = raw
        key = (name, row["member"])
        require(key not in seen, "Repeated CI report member")
        seen.add(key)
        import io
        with zipfile.ZipFile(io.BytesIO(archives[name])) as archive:
            require(archive.namelist().count(row["member"]) == 1, "Missing or ambiguous ZIP report member")
            raw = archive.read(row["member"])
        yield row["cohort"], row["suite"], json.loads(raw), {
            "artifact_id": row["artifact_id"], "archive": INPUTS + "/" + name,
            "member": row["member"], "member_sha256": previous.sha(raw), "member_bytes": len(raw),
            "workflow_run_id": artifact["workflow_run"]["id"],
            "workflow_head_sha": artifact["workflow_run"]["head_sha"],
            "workflow_url": f'https://github.com/kotenev/keum-3d-vr/actions/runs/{artifact["workflow_run"]["id"]}'}


def replay(root=ROOT):
    root = Path(root)
    require(root.resolve() == ROOT.resolve(), "Use the checked-out implementation and bound registry")
    graph, bindings = build(), {}
    registry_sha = digest(registry_text(graph))

    def bound(path):
        raw = (root / path).read_bytes()
        bindings[path] = {"sha256": previous.sha(raw), "bytes": len(raw)}
        return raw

    for path in CODE_PATHS:
        bound(path)
    for path in ("data/catalog.json", "data/references.json", previous.BASE + "/bundle.json",
                 previous.REPEATS + "/summary.json", "data/selector_relation_candidate_2026-12-11/final/report.json"):
        bound(path)
    benchmarks = {}
    for path in previous.BENCHMARKS:
        benchmark = json.loads(bound(path))
        validate_benchmark(benchmark, graph)
        benchmarks[digest(benchmark)] = (path, benchmark)
    originals = []
    for cohort, name, path in previous.source_reports(root):
        raw = bound(path)
        original = json.loads(gzip.decompress(raw) if path.endswith(".gz") else raw)
        originals.append((cohort, name, original, {"path": path}))
    originals.extend(retained_ci_reports(bound))
    rows, reports, cache = [], [], {}
    for cohort, name, original, source in originals:
        require(cohort in EXPECTED, "Unknown evaluation cohort")
        require(original.get("benchmark_sha256") in benchmarks, "Unexpected retained benchmark")
        benchmark_path, benchmark = benchmarks[original["benchmark_sha256"]]
        audit = audit_selection_report(original, benchmark)
        audited = {row["id"]: row for row in audit["cases"]}
        require(original.get("registry_text_sha256") == registry_sha, "Registry differs from retained CI report")
        cases = {case["id"]: case for case in benchmark["cases"]}
        local_rows = []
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
                    "Retained retrieval, text or request hints changed: " + cid)
            baseline_correct = audited[cid]["pipeline_correct"]
            if captured["selection_status"] in candidate.literal.VALID_SELECTION:
                answer = candidate.render(ctx, captured["selected_ids"])
                ids, policy = answer["effective_concept_ids"], answer["selection_policy"]
                require(policy["baseline_effective_ids"] == captured["effective_selected_ids"],
                        "Current frozen baseline differs from retained result: " + cid)
                correct = set(ids) == set(captured["expected_ids"])
                trace_needed = (ids != captured["effective_selected_ids"]
                                or policy["selection_evidence_kind"] in {"literal_relation", "depiction_referent"})
            else:
                ids, correct, policy, answer, trace_needed = captured["effective_selected_ids"], baseline_correct, None, None, False
            row = {"cohort": cohort, "report": name, "id": cid, "query": captured["query"],
                "expected_ids": captured["expected_ids"], "raw_selected_ids": captured["selected_ids"],
                "retained_raw_response_sha256": digest(captured["selector_response"]),
                "baseline_effective_ids": captured["effective_selected_ids"], "candidate_effective_ids": ids,
                "baseline_correct": baseline_correct, "candidate_correct": correct,
                "transition": "improved" if correct and not baseline_correct else "regressed" if baseline_correct and not correct else "unchanged",
                "selection_evidence_kind": policy["selection_evidence_kind"] if policy else "no_valid_model_selection",
                "topology_asserted": policy["topology_asserted"] if policy else False,
                "candidate_reason": policy["reason"] if policy else "no_valid_model_selection",
                "qualified_answer": answer if trace_needed else None}
            local_rows.append(row)
        rows.extend(local_rows)
        reports.append({"cohort": cohort, "name": name, "source": source,
            "source_report_sha256": digest(original), "benchmark": benchmark_path,
            "case_count": len(local_rows), "raw_exact_count": audit["raw_exact_count"],
            "raw_evaluated_count": audit["raw_evaluated_count"],
            "baseline_pipeline_exact_count": audit["pipeline_exact_count"],
            "candidate_pipeline_exact_count": sum(row["candidate_correct"] for row in local_rows),
            "regressions": sum(row["transition"] == "regressed" for row in local_rows)})
    cohorts = {}
    for cohort, expected in EXPECTED.items():
        cases = [row for row in rows if row["cohort"] == cohort]
        require(len(cases) == expected, "Incomplete cohort: " + cohort)
        suites = [row for row in reports if row["cohort"] == cohort]
        cohorts[cohort] = {"cases": len(cases), "baseline_exact": sum(row["baseline_correct"] for row in cases),
            "candidate_exact": sum(row["candidate_correct"] for row in cases),
            "raw_exact": sum(row["raw_exact_count"] for row in suites),
            "raw_evaluated": sum(row["raw_evaluated_count"] for row in suites),
            "improvements": sum(row["transition"] == "improved" for row in cases),
            "regressions": sum(row["transition"] == "regressed" for row in cases),
            "qualified_depiction_matches": sum(row["selection_evidence_kind"] == "depiction_referent" for row in cases),
            "explicit_relation_matches": sum(row["selection_evidence_kind"] == "literal_relation" for row in cases)}
    contrasts = []
    for case in synthetic_cases():
        ids, policy = candidate.apply_policy(case["context"], case["raw_ids"])
        passed = (ids == case["expected_ids"] and (case["expected_evidence_kind"] is None
                  or policy["selection_evidence_kind"] == case["expected_evidence_kind"]))
        contrasts.append({"id": case["id"], "expected_ids": case["expected_ids"], "actual_ids": ids,
            "passed": passed, "selection_evidence_kind": policy["selection_evidence_kind"],
            "topology_asserted": policy["topology_asserted"]})
    no_regressions = all(row["regressions"] == 0 for row in cohorts.values())
    report = {"schema": "keum.qualified-referent-development-replay.v1", "policy_version": candidate.VERSION,
        "source_bindings": bindings, "registry_text_sha256": registry_sha, "cohorts": cohorts, "reports": reports,
        "changed_cases": [row for row in rows if row["candidate_effective_ids"] != row["baseline_effective_ids"]],
        "synthetic_contrasts": {"cases": len(contrasts), "passed": sum(row["passed"] for row in contrasts)},
        "all_retained_cases_match_gold": all(row["candidate_exact"] == row["cases"] for row in cohorts.values()),
        "no_regressions_on_exposed_inputs": no_regressions,
        "new_model_inference": False, "new_model_calls": 0, "gold_modified": False, "raw_responses_modified": False,
        "historical_artifacts_modified": False, "independent_human_validation": False, "independent_holdout": False,
        "production_policy_promoted": False,
        "acceptance": "opt_in_candidate_with_qualified_answers" if no_regressions and all(row["passed"] for row in contrasts) else "development_candidate_failed",
        "scope": "Exact record-selection match on exposed retained responses. Depiction matches identify a record but do not entail inside; answer_status=qualified_registry_match makes this visible. Earlier strict candidate failures are preserved. Fresh PR17/main label denotes original run provenance, not new inference during this replay."}
    details = {"cases": rows, "synthetic_contrasts": contrasts}
    fixtures = {"schema": "keum.qualified-referent-synthetic-contrasts.v1", "cases": synthetic_cases(),
                "authorship": "AI-authored exposed development controls", "independent_holdout": False}
    return report, {"report.json": previous.encoded(report),
                    "case-results.json.gz": gzip.compress(previous.encoded(details), mtime=0),
                    "synthetic-contrasts.json": previous.encoded(fixtures)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "verify"))
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        report, docs = replay()
        manifest = {"schema": "keum.qualified-referent-replay-bundle.v1",
                    "files": {name: {"sha256": previous.sha(raw), "bytes": len(raw)} for name, raw in docs.items()}}
        docs["manifest.json"] = previous.encoded(manifest)
        if args.action == "prepare":
            args.directory.mkdir(parents=True, exist_ok=False)
            for name, raw in docs.items():
                (args.directory / name).write_bytes(raw)
        else:
            for name, raw in docs.items():
                require((args.directory / name).read_bytes() == raw, "Qualified-referent replay differs: " + name)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.exit(2, "qualified-referent replay blocked: " + str(exc) + "\n")
    print(json.dumps({"status": report["acceptance"], "cohorts": report["cohorts"],
                      "synthetic_contrasts": report["synthetic_contrasts"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
