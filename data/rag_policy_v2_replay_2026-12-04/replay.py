"""Posthoc policy-only replay of exposed e2a0823 outputs; never a model run.

The normal evaluator intentionally rejects changed request-analysis hashes.
This separate audit preserves that rejection and applies only the new policy
to the original valid raw selections, after exact evidence-context hash checks.
"""
from collections import Counter
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "concept_engine"))
from evaluate_selection import (VALID_SELECTION, check_gates, digest, fixture_context,
                                load_benchmark, mean_scores, registry_text,
                                replay_responses, score_ids)
from grounded_answer import evidence, validate_selection
from knowledge_graph import build, retrieve
from selection_policy import POLICY_VERSION, apply_selection_contract

BASE = ROOT / "build/policy-v2-replay"
ARCHIVE = ROOT / "data/rag_evaluation_runs/2026-12-04-e2a0823-original"
SPECS = (
    ("fixture", "live.json.gz", "rag_selection_benchmark_current.json"),
    ("former_holdout", "holdout-live.json.gz", "rag_selection_holdout_2026-12-03.json"),
    ("exposed_challenge", "challenge-live.json.gz", "rag_selection_challenge_2026-12-03.json"),
)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def summary(rows, key):
    positive = [row for row in rows if row["expected_ids"]]
    negative = [row for row in rows if not row["expected_ids"]]
    return {
        "exact_correct": sum(set(row[key]) == set(row["expected_ids"]) for row in rows),
        "cases": len(rows),
        "false_abstentions": sum(not row[key] for row in positive),
        "positive_cases": len(positive),
        "correct_abstentions": sum(not row[key] for row in negative),
        "negative_cases": len(negative),
    }


def main():
    provenance = read(ARCHIVE / "provenance.json")
    protected = {ROOT / path: entry["file_sha256"] for path, entry in provenance["files"].items()}
    protected.update({ROOT / "data" / name: sha(ROOT / "data" / name) for _, _, name in SPECS})
    freeze_path = ROOT / "data/rag_selection_policy_freeze_2026-12-03.json"
    protected[freeze_path] = sha(freeze_path)
    for path, expected in protected.items():
        assert sha(path) == expected, str(path)
    graph = build()
    output = {
        "schema": "keum.rag_selection_policy_posthoc_replay.v1",
        "kind": "posthoc_policy_only_exposed_regression",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_commit": provenance["source_commit"],
        "source_run_id": provenance["run_id"],
        "source_run_url": provenance["run_url"],
        "source_artifact_zip_sha256": provenance["artifact_zip_sha256"],
        "archive_provenance_sha256": sha(ARCHIVE / "provenance.json"),
        "historical_freeze_sha256": sha(freeze_path),
        "policy_version": POLICY_VERSION,
        "policy_file_sha256": sha(ROOT / "concept_engine/selection_policy.py"),
        "policy_tests_file_sha256": sha(ROOT / "concept_engine/test_selection_policy.py"),
        "replay_script_sha256": sha(__file__),
        "implementer_had_read_challenge_cases": True,
        "challenge_role": "exposed_regression_not_independent_holdout",
        "new_model_calls": 0,
        "new_latency_measured": False,
        "evidence_contexts_match_recorded_sha256": True,
        "request_analysis_unchanged": False,
        "normal_evaluator_hash_guard_bypassed": False,
        "scope": "Only deterministic policy is reapplied to captured valid model selections. Original raw metrics and failures remain historical facts. This is neither a fresh inference under the v2 prompt nor independent generalization or scientific evidence.",
        "sets": {},
    }
    for name, filename, benchmark_name in SPECS:
        source = ARCHIVE / filename
        raw_bytes = gzip.decompress(source.read_bytes())
        report_sha = hashlib.sha256(raw_bytes).hexdigest()
        assert report_sha == provenance["files"][str(source.relative_to(ROOT))]["uncompressed_sha256"]
        original = json.loads(raw_bytes)
        assert original["mode"] == "live"
        benchmark_path = ROOT / "data" / benchmark_name
        benchmark = load_benchmark(benchmark_path, graph)
        assert sha(benchmark_path) == original["benchmark_file_sha256"]
        assert digest(benchmark) == original["benchmark_sha256"]
        assert digest(registry_text(graph)) == original["registry_text_sha256"]
        assert original["input_files_sha256"] == {path: sha(ROOT / path) for path in original["input_files_sha256"]}
        changed_implementation = [path for path, expected in original["implementation_sha256"].items()
                                  if sha(ROOT / "concept_engine" / path) != expected]
        assert changed_implementation == ["selection_policy.py"], changed_implementation
        try:
            replay_responses(original, graph, benchmark, original["retrieval_mode"], original["k"])
        except ValueError as exc:
            rejection = str(exc)
            assert rejection.startswith("Replay request analysis differs for "), rejection
        else:
            raise AssertionError("Normal evaluator should reject changed policy request analysis")
        definitions = {case["id"]: case for case in benchmark["cases"]}
        rows = []
        for old in original["cases"]:
            case = definitions[old["id"]]
            assert old["query"] == case["query"] and old["expected_ids"] == case["relevant_ids"]
            context = (fixture_context(graph, case) if original["retrieval_mode"] == "fixture"
                       else retrieve(graph, case["query"], original["k"]))
            visible = evidence(context)
            assert old["retrieved_ids"] == [hit["concept"]["id"] for hit in context["results"]]
            assert old["visible_ids"] == [row["concept_id"] for row in visible]
            assert old["selector_context_sha256"] == digest({"query": case["query"], "evidence": visible})
            assert old["selector_request_analysis_sha256"] == digest(old["selection_policy"]["contract"])
            assert old["selection_status"] in VALID_SELECTION and old["selector_response"]["status"] == "response"
            selected = validate_selection(old["selector_response"]["response"], visible)
            assert selected == old["selected_ids"]
            assert old["selection_status"] == ("accepted" if selected else "abstained")
            assert old["selection_scores"] == score_ids(selected, old["expected_ids"])
            effective, policy = apply_selection_contract(context, selected)
            assert set(effective).issubset(old["visible_ids"])
            rows.append({
                "id": old["id"], "query": old["query"], "expected_ids": old["expected_ids"],
                "selector_context_sha256": old["selector_context_sha256"],
                "evidence_context_verified": True, "original_evidence": visible,
                "original_selector_response": old["selector_response"],
                "original_selection_status": old["selection_status"],
                "original_selected_ids": selected, "original_selection_scores": old["selection_scores"],
                "original_request_analysis_sha256": old["selector_request_analysis_sha256"],
                "original_effective_ids": old["effective_selected_ids"],
                "original_pipeline_scores": old["end_to_end_scores"],
                "posthoc_effective_ids": effective,
                "posthoc_pipeline_scores": score_ids(effective, old["expected_ids"]),
                "posthoc_request_analysis_sha256": digest(policy["contract"]),
                "posthoc_policy": policy,
                "effective_ids_changed": effective != old["effective_selected_ids"],
            })
        assert len(rows) == original["case_count"] == len({row["id"] for row in rows})
        assert mean_scores(rows, "original_selection_scores") == original["selection_quality"]["quality"]
        new_quality = mean_scores(rows, "posthoc_pipeline_scores")
        # Retain the original raw metrics. Existing false-abstention gates must
        # remain failed even if the new effective pipeline repairs those cases.
        gate_view = {**original, "end_to_end_quality": new_quality}
        assert check_gates(original, **original["configured_gates"]) == original["gate_failures"]
        output["sets"][name] = {
            "source_complete_report_sha256": report_sha,
            "source_compressed_file_sha256": sha(source),
            "source_policy_version": original["pipeline_policy"]["version"],
            "source_implementation_sha256": original["implementation_sha256"],
            "only_policy_implementation_changed": True,
            "model_identity_unchanged": original["model_identity"],
            "benchmark_file_sha256": original["benchmark_file_sha256"],
            "registry_text_sha256": original["registry_text_sha256"],
            "registry_drift": original["registry_drift"],
            "normal_full_report_replay_rejection": rejection,
            "original_raw_selection_quality_unchanged": original["selection_quality"],
            "original_raw_summary": summary(rows, "original_selected_ids"),
            "original_effective_summary": summary(rows, "original_effective_ids"),
            "posthoc_effective_summary": summary(rows, "posthoc_effective_ids"),
            "posthoc_effective_quality": new_quality,
            "original_configured_gates_unchanged": original["configured_gates"],
            "original_gate_failures_unchanged": original["gate_failures"],
            "posthoc_gate_failures_with_original_raw_metrics": check_gates(gate_view, **original["configured_gates"]),
            "original_fallback_count": original["fallback_count"],
            "original_selection_status_counts": original["selection_status_counts"],
            "posthoc_policy_correction_reasons": dict(Counter(row["posthoc_policy"]["reason"]
                for row in rows if row["posthoc_policy"]["changed"])),
            "effective_ids_changed_case_ids": [row["id"] for row in rows if row["effective_ids_changed"]],
            "cases": rows,
        }
    assert all(sha(path) == expected for path, expected in protected.items())
    output["original_protected_files_unchanged"] = True
    BASE.mkdir(parents=True, exist_ok=True)
    target = BASE / "result.json"
    target.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")
    compact = {key: {k: v for k, v in value.items() if k in {
        "original_raw_summary", "original_effective_summary", "posthoc_effective_summary",
        "effective_ids_changed_case_ids", "posthoc_gate_failures_with_original_raw_metrics",
        "normal_full_report_replay_rejection"}} for key, value in output["sets"].items()}
    print(json.dumps({"result": str(target), "sha256": sha(target), "sets": compact}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
