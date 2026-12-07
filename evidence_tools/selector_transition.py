"""Compare original selector runs without changing their gates or raw outputs.

This is a byte-bound, paired descriptive comparison of exposed regression sets.
It performs no inference and does not attribute causality to a prompt change.
Complete implementation replay is the separate evidence_tools.bundle audit.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path

from evidence_tools.bundle import archive_members, read, require, safe_path, sha, strict_json

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = ROOT / "data/selector_v9_error_analysis_2026-12-07/inputs.json"


def canonical_sha(value):
    return sha(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())


def load_report(repository, spec, cache):
    path = safe_path(repository, spec["zip"])
    require(sha(path.read_bytes()) == spec["zip_sha256"], "Source ZIP checksum differs")
    if path not in cache:
        cache[path] = archive_members(path)
    members = cache[path]
    require(spec["member"] in members, "Source report missing from ZIP")
    raw = members[spec["member"]]
    require(sha(raw) == spec["report_sha256"], "Source report checksum differs")
    report = strict_json(raw)
    require(report.get("schema") == "keum.rag_selection_evaluation.v1" and report.get("mode") == "live",
            "Paired comparison requires original live reports")
    return report


def case_index(report):
    rows = report["cases"]
    require(report["case_count"] == len(rows) and len({row["id"] for row in rows}) == len(rows),
            "Incomplete or duplicate case IDs")
    return {row["id"]: row for row in rows}


def counted_case(row):
    """Count original response selections; no-context abstention has no raw denominator."""
    status = row["selection_status"]
    require(status in {"accepted", "abstained", "not_attempted", "unavailable", "budget_exhausted", "invalid_output"},
            "Unknown selection status")
    valid = status in {"accepted", "abstained"}
    completed = status in {"accepted", "abstained", "invalid_output"}
    if valid:
        response = row["selector_response"]
        require(response.get("status") == "response", "Valid selection lacks a raw response")
        parsed = strict_json(response["response"])
        ids = parsed.get("concept_ids") if isinstance(parsed, dict) else None
        require(isinstance(ids, list) and set(parsed) == {"concept_ids"}
                and all(isinstance(item, str) for item in ids)
                and len(set(ids)) == len(ids) and set(ids).issubset(row["visible_ids"]),
                "Malformed valid raw response")
        require(ids == row["selected_ids"] and bool(ids) == (status == "accepted"),
                "Recorded IDs/status differ from the original response")
    expected = set(row["expected_ids"])
    raw_exact = bool(valid and set(row["selected_ids"]) == expected)
    scores = row.get("selection_scores")
    require((scores is None and not completed) or (isinstance(scores, dict) and scores.get("exact_match") == float(raw_exact)),
            "Recorded raw exact score differs from the original response")
    effective = row["effective_selected_ids"]
    pipeline_exact = (set(effective) == expected and row["answer_status"] in {
        "grounded_selection", "policy_grounded_selection", "policy_abstention", "insufficient_evidence"})
    require(row["end_to_end_scores"]["exact_match"] == float(pipeline_exact),
            "Recorded pipeline exact score differs")
    return {"raw_completed": int(completed), "raw_exact": int(raw_exact),
            "pipeline_exact": int(pipeline_exact), "positive_raw_denominator": int(completed and bool(expected)),
            "negative_raw_denominator": int(completed and not expected),
            "correct_raw_abstention": int(completed and not expected and status == "abstained"),
            "false_raw_abstention": int(completed and bool(expected) and status == "abstained"),
            "no_model_call": int(not row["selection_attempted"]),
            "invalid": int(status == "invalid_output"), "unavailable": int(status == "unavailable"),
            "budget_exhausted": int(status == "budget_exhausted"),
            "fallback": int(row["answer_status"] == "registry_fallback")}


def count_report(report):
    counts = Counter({"case_count": report["case_count"]})
    for row in case_index(report).values():
        counts.update(counted_case(row))
    return dict(counts)


def error_kind(row):
    if not row["expected_ids"]:
        return "missing_requested_information"
    if row["selection_status"] == "abstained":
        return "false_raw_abstention"
    if set(row["expected_ids"]).issubset(row["selected_ids"]):
        return "extra_records"
    return "wrong_or_incomplete_subject_selection"


def compare_reports(before, after, registry):
    old, new = case_index(before), case_index(after)
    require(set(old) == set(new), "Compared reports contain different cases")
    for key in ("benchmark_sha256", "registry_text_sha256", "retrieval_mode", "k", "context_configuration", "configured_gates"):
        require(before[key] == after[key], "Paired report contract differs: " + key)
    for key in ("name", "digest"):
        require(before["model_identity"][key] == after["model_identity"][key], "Compared model identity differs")
    for key in ("temperature", "max_tokens", "response_format", "request_timeout_seconds", "retries"):
        require(before["model_configuration"][key] == after["model_configuration"][key], "Compared model configuration differs")
    require(before["evaluation_timeout_seconds"] == after["evaluation_timeout_seconds"], "Evaluation budget changed")
    cases, errors, changes = [], [], Counter()
    for cid, right in new.items():
        left = old[cid]
        for key in ("query", "expected_ids", "visible_ids", "retrieved_ids", "selector_context_sha256"):
            require(left[key] == right[key], "Paired case binding differs: " + cid + ":" + key)
        old_count, new_count = counted_case(left), counted_case(right)
        row = {"id": cid, "query": right["query"], "expected_ids": right["expected_ids"],
               "context_sha256": right["selector_context_sha256"], "visible_ids": right["visible_ids"],
               "raw_before": left["selector_response"], "raw_after": right["selector_response"],
               "selected_before": left["selected_ids"], "selected_after": right["selected_ids"],
               "pipeline_before": left["effective_selected_ids"], "pipeline_after": right["effective_selected_ids"],
               "raw_exact_before": bool(old_count["raw_exact"]), "raw_exact_after": bool(new_count["raw_exact"]),
               "pipeline_exact_before": bool(old_count["pipeline_exact"]), "pipeline_exact_after": bool(new_count["pipeline_exact"]),
               "raw_response_bytes_changed": left["selector_response"] != right["selector_response"],
               "raw_selected_set_changed": set(left["selected_ids"]) != set(right["selected_ids"]),
               "pipeline_selected_set_changed": set(left["effective_selected_ids"]) != set(right["effective_selected_ids"]),
               "request_analysis_sha256_before": left["selector_request_analysis_sha256"],
               "request_analysis_sha256_after": right["selector_request_analysis_sha256"],
               "new_policy_reason": right["selection_policy"].get("reason")}
        for field in ("raw", "pipeline"):
            before_correct, after_correct = row[field + "_exact_before"], row[field + "_exact_after"]
            if before_correct != after_correct:
                changes[field + ("_improvements" if after_correct else "_regressions")] += 1
        for field in ("raw_response_bytes_changed", "raw_selected_set_changed", "pipeline_selected_set_changed"):
            changes[field] += int(row[field])
        changes["changed_request_analysis"] += int(row["request_analysis_sha256_before"] != row["request_analysis_sha256_after"])
        cases.append(row)
        if new_count["raw_completed"] and not new_count["raw_exact"] or not new_count["pipeline_exact"]:
            bound = []
            for record_id in right["visible_ids"]:
                record = registry[record_id]
                bound.append({"concept_id": record_id, "label": record["label"],
                              "excerpt": record["description"].strip()[:after["context_configuration"]["max_description_characters"]],
                              "status": "registry_description_not_independent_evidence"})
            require(canonical_sha({"query": right["query"], "evidence": bound}) == right["selector_context_sha256"],
                    "Error case context cannot be reproduced from the bound registry")
            errors.append({**row, "category": error_kind(right), "visible_records": bound,
                           "original_policy": right["selection_policy"],
                           "corrected_by_policy": bool(not new_count["raw_exact"] and new_count["pipeline_exact"])})
    return {"before": count_report(before), "after": count_report(after), "transitions": dict(changes),
            "original_gates_before": {key: before[key] for key in ("configured_gates", "gate_failures", "gates_passed")},
            "original_gates_after": {key: after[key] for key in ("configured_gates", "gate_failures", "gates_passed")},
            "cases": cases, "errors": errors}


def analyze(manifest, repository=ROOT):
    require(manifest.get("schema") == "keum.selector-transition-inputs.v1", "Unknown input manifest")
    catalog_path = safe_path(repository, manifest["catalog"]["path"])
    require(sha(catalog_path.read_bytes()) == manifest["catalog"]["sha256"], "Registry file differs")
    catalog = read(catalog_path)
    registry = {"concept:" + str(row["id"]): {"id": "concept:" + str(row["id"]),
                "label": row["name"], "description": row["description"]} for row in catalog}
    registry_sha = canonical_sha(sorted(registry.values(), key=lambda row: row["id"]))
    suites, cache = {}, {}
    totals = {"before": Counter(), "after": Counter(), "transitions": Counter()}
    for suite, specs in manifest["suites"].items():
        before, after = [load_report(repository, specs[version], cache) for version in ("before", "after")]
        require(before["registry_text_sha256"] == registry_sha, "Registry semantic binding differs")
        result = compare_reports(before, after, registry)
        result["sources"] = specs
        suites[suite] = result
        for key, counts in totals.items():
            counts.update(result[key])
    return {"schema": "keum.selector-transition-analysis.v1", "status": "paired_original_reports_verified",
            "input_manifest_sha256": canonical_sha(manifest),
            "before_head": manifest["before_head"], "after_head": manifest["after_head"],
            "new_model_inference": False, "independent_holdout": False,
            "independent_human_validation": False, "scientific_validation": False,
            "causal_attribution": "not_established_multiple_prompt_and_policy_changes",
            "scope": "Independent recount of original IDs, exact scores, unchanged paired inputs and recorded gates; complete frozen-source replay is a separate bundle audit.",
            "aggregate_counts": {key: dict(value) for key, value in totals.items()}, "suites": suites}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--repository", type=Path, default=ROOT)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    result = analyze(read(args.manifest), args.repository)
    output = args.out or args.manifest.with_name("analysis.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": result["status"], "aggregate_counts": result["aggregate_counts"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
