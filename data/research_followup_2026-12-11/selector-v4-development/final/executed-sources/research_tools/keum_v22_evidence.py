"""Recount real RAG reports and turn bibliography audits into review packets.

No inference, source fetching, gold editing or conflict resolution takes place.
The adapters consume existing KEUM schemas instead of a supplied success flag.
"""
from __future__ import annotations

import argparse
from collections import Counter
import gzip
import hashlib
import json
import math
from pathlib import Path
import sys

BASELINE_FAILURES = frozenset((
    "isolated-ai-20261204-028", "isolated-20261206-002", "isolated-20261206-019",
    "isolated-20261206-021", "isolated-20261206-027", "isolated-20261206-034",
    "isolated-20261206-039", "n29",
))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def strict_json(payload):
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, "duplicate JSON key: " + key)
            result[key] = value
        return result

    def number(value):
        value = float(value)
        require(math.isfinite(value), "nonfinite JSON value")
        return value

    return json.loads(payload, object_pairs_hook=pairs, parse_float=number,
                      parse_constant=number)


def read(path):
    path = Path(path)
    payload = path.read_bytes()
    return strict_json(gzip.decompress(payload) if path.suffix == ".gz" else payload)


def identifiers(value, name):
    require(isinstance(value, list) and all(isinstance(v, str) and v.strip() for v in value),
            name + " must be a list of nonempty ID strings")
    require(len(value) == len(set(value)), name + " contains duplicate IDs")
    return value


def regression_report(expected, actual):
    """Compare keyed IDs or ID lists; list ordering does not change set accuracy."""
    for data in (expected, actual):
        require(isinstance(data, dict) and all(isinstance(k, str) and k.strip() for k in data),
                "regressions require case-ID mappings")
        for value in data.values():
            if isinstance(value, str):
                require(bool(value.strip()), "empty selected ID")
            else:
                identifiers(value, "selected IDs")

    def normalized(value):
        return frozenset([value] if isinstance(value, str) else value)

    missing, extra = sorted(expected.keys() - actual.keys()), sorted(actual.keys() - expected.keys())
    wrong = sorted(k for k in expected.keys() & actual.keys()
                   if normalized(expected[k]) != normalized(actual[k]))
    failures = set(missing + wrong)
    absent = sorted(BASELINE_FAILURES - expected.keys())
    passed = bool(expected) and not (missing or extra or wrong)
    return dict(missing=missing, extra=extra, wrong=wrong,
                historical_failures_remaining=sorted(failures & BASELINE_FAILURES),
                historical_cases_absent=absent, passed=passed,
                historical_failure_coverage_complete=not absent,
                all_historical_failures_corrected=passed and not absent,
                independent_validation=False)


def metadata_conflicts(records):
    """Small exact-field helper retained for callers; use review_queue for audits."""
    groups = {}
    for record in records:
        require(isinstance(record, dict) and {"source_id", "field", "value"} <= record.keys(),
                "metadata record is incomplete")
        source, field, value = (record[k] for k in ("source_id", "field", "value"))
        require(all(isinstance(v, str) and v.strip() for v in (source, field, value)),
                "nonempty strings required")
        groups.setdefault((source.strip(), field.strip()), set()).add(value.strip())
    return [{"source_id": s, "field": f, "values": sorted(v), "status": "needs_review"}
            for (s, f), v in sorted(groups.items()) if len(v) > 1]


def audit_selection_report(report, benchmark):
    """Recount raw and pipeline selections against a separately supplied benchmark.

    Invalid outputs, unavailable calls and fallbacks cannot become correct
    pipeline abstentions. Empty-context cases count only in the pipeline.
    Original metrics are checked, not trusted as the source of the result.
    """
    require(report.get("schema") == "keum.rag_selection_evaluation.v1", "unknown RAG report")
    require(report.get("mode") in {"live", "replay"}, "offline retrieval is not model evidence")
    require(report.get("benchmark_sha256") == digest(benchmark), "benchmark digest mismatch")
    suite = report.get("suite", "full")
    expected_cases = [case for case in benchmark["cases"] if suite in case.get("suites", ["full"])]
    expected = {}
    for case in expected_cases:
        require(case["id"] not in expected, "duplicate benchmark case")
        identifiers(case["relevant_ids"], "gold IDs")
        expected[case["id"]] = case
    require(bool(expected), "empty benchmark suite")
    rows = report.get("cases", [])
    require(isinstance(rows, list) and len(rows) == len(expected) == report.get("case_count"),
            "incomplete report case inventory")
    seen, audit = set(), []
    for row in rows:
        cid = row.get("id")
        require(cid in expected and cid not in seen, "unexpected or duplicate report case")
        seen.add(cid)
        gold = expected[cid]["relevant_ids"]
        require(row.get("expected_ids") == gold and row.get("query") == expected[cid]["query"],
                "question or gold changed: " + cid)
        visible = identifiers(row.get("visible_ids"), "visible IDs")
        selected = identifiers(row.get("selected_ids"), "raw selected IDs")
        effective = identifiers(row.get("effective_selected_ids"), "effective IDs")
        returned = identifiers(row.get("returned_ids"), "returned IDs")
        require(set(selected + effective + returned) <= set(visible), "selection outside visible context")
        attempted, status = row.get("selection_attempted"), row.get("selection_status")
        require(type(attempted) is bool, "selection_attempted must be boolean")
        response = row.get("selector_response", {})
        valid = status in {"accepted", "abstained"}
        no_context = not attempted and status == "not_attempted" and not visible
        raw_correct = None
        if valid:
            require(attempted and response.get("status") == "response"
                    and isinstance(response.get("response"), str), "missing raw model response")
            raw = strict_json(response["response"])
            require(isinstance(raw, dict) and set(raw) == {"concept_ids"}, "invalid raw output schema")
            require(identifiers(raw["concept_ids"], "raw response IDs") == selected,
                    "raw selected IDs differ from original response")
            require((status == "accepted") == bool(selected), "raw abstention status mismatch")
            require(returned == effective and row.get("fallback_reason") is None,
                    "successful selection has fallback or altered returned IDs")
            raw_correct = set(selected) == set(gold)
        elif status == "invalid_output":
            require(attempted and response.get("status") in {"response", "invalid_response_type"}
                    and not selected and not effective and bool(row.get("fallback_reason")),
                    "invalid-output diagnostics are inconsistent")
            if response["status"] == "response":
                require(isinstance(response.get("response"), str), "missing invalid raw model response")
                invalid = False
                try:
                    raw = strict_json(response["response"])
                    require(isinstance(raw, dict) and set(raw) == {"concept_ids"}, "invalid raw output schema")
                    require(set(identifiers(raw["concept_ids"], "raw response IDs")) <= set(visible),
                            "unknown raw response ID")
                except (ValueError, TypeError):
                    invalid = True
                require(invalid, "valid raw response mislabeled as invalid")
            raw_correct = False
        elif no_context:
            require(response.get("status") == "not_attempted" and not selected and not effective and not returned
                    and row.get("fallback_reason") is None,
                    "no-context case contains a model response or selection")
        else:
            require(status in {"unavailable", "budget_exhausted", "not_attempted"}, "unknown selection status")
            require(response.get("status") == status and attempted == (status == "unavailable")
                    and not selected and not effective and bool(row.get("fallback_reason")),
                    "failed/not-attempted selection diagnostics are inconsistent")
        pipeline_correct = bool((valid or no_context) and set(effective) == set(gold))
        for field, score in (("selection_scores", raw_correct), ("end_to_end_scores", pipeline_correct)):
            recorded = row.get(field)
            if score is None:
                require(recorded is None, "no model response was scored as raw quality")
            else:
                require(isinstance(recorded, dict) and type(recorded.get("exact_match")) in (int, float)
                        and recorded["exact_match"] == float(score), "stored exact-match score mismatch")
        audit.append({"id": cid, "expected_ids": gold, "raw_selected_ids": selected,
                      "returned_ids": returned, "raw_correct": raw_correct,
                      "pipeline_correct": pipeline_correct, "model_attempted": attempted,
                      "selection_status": status, "empty_context_without_model": no_context})
    raw_rows = [r for r in audit if r["raw_correct"] is not None]
    raw_exact = sum(r["raw_correct"] for r in raw_rows)
    pipeline_exact = sum(r["pipeline_correct"] for r in audit)
    expected_raw = (report.get("selection_quality", {}).get("quality") or {}).get("exact_match")
    expected_pipeline = report.get("end_to_end_quality", {}).get("exact_match")
    if raw_rows:
        require(type(expected_raw) in (int, float) and math.isclose(expected_raw, raw_exact / len(raw_rows), abs_tol=1e-12),
                "aggregate raw score mismatch")
    else:
        require(expected_raw is None, "no completed model response may receive a raw score")
    require(type(expected_pipeline) in (int, float) and math.isclose(expected_pipeline, pipeline_exact / len(audit), abs_tol=1e-12),
            "aggregate pipeline score mismatch")
    return {"schema": "keum.v22-rag-recount.v1", "source_report_sha256": digest(report),
            "benchmark_sha256": digest(benchmark), "case_count": len(audit),
            "raw_evaluated_count": len(raw_rows), "raw_exact_count": raw_exact,
            "pipeline_exact_count": pipeline_exact,
            "without_model_call": sum(r["empty_context_without_model"] for r in audit),
            "wrong_raw_case_ids": [r["id"] for r in audit if r["raw_correct"] is False],
            "wrong_pipeline_case_ids": [r["id"] for r in audit if not r["pipeline_correct"]],
            "all_cases_exact": pipeline_exact == len(audit), "cases": audit,
            "new_model_inference": False, "independent_validation": False,
            "historical_artifacts_modified": False}


def review_queue(audit):
    """Account for every finding in the existing metadata-conflict audit."""
    require(audit.get("schema") == "keum.bibliography.metadata-conflicts.v1", "unknown metadata audit")
    findings = audit.get("findings")
    require(isinstance(findings, list), "missing metadata findings")
    seen, queue, dispositions = set(), [], Counter()
    allowed = {"unresolved", "resolution_stale", "resolved", "documented_variant"}
    actions = {
        "year": "Read publisher dates with explicit online/print/copyright roles; retain each role.",
        "author": "Read the work's publisher byline; distinguish affiliation, spelling, and person identity.",
        "title": "Read the title on the publisher record or title page for this edition and DOI.",
        "doi": "Verify both DOI targets and edition identity before deciding whether records may merge.",
        "edition": "Inspect edition statements and identifiers; keep distinct editions separate.",
        "type": "Inspect publisher publication type; a dataset and a reference entry are not interchangeable.",
    }
    for finding in findings:
        cid, status = finding.get("conflict_id"), finding.get("status")
        require(isinstance(cid, str) and cid and cid not in seen, "duplicate or absent metadata conflict ID")
        require(status in allowed, "unknown metadata disposition")
        seen.add(cid)
        dispositions[status] += 1
        if status not in {"unresolved", "resolution_stale"}:
            continue
        values = finding.get("observed_values")
        require(isinstance(values, list) and values, "unresolved finding lacks original assertions")
        field = finding.get("field")
        require(field in actions, "unknown metadata field")
        classification = finding.get("classification")
        priority = 0 if status == "resolution_stale" else 1 if classification in {"conflict", "invalid_value"} else 2
        queue.append({"conflict_id": cid, "subject": finding["subject"], "field": field,
                      "classification": classification, "status": status, "priority": priority,
                      "evidence_sha256": finding["evidence_sha256"],
                      "finding_sha256": digest(finding), "observed_values": values,
                      "source_urls": sorted({v["source_url"] for v in values if v.get("source_url")}),
                      "next_action": actions[field], "selected_value": None,
                      "resolution_evidence_required": True})
    queue.sort(key=lambda r: (r["priority"], r["field"], r["subject"], r["conflict_id"]))
    summary = audit.get("summary", {})
    contradictions = sum(r["classification"] in {"conflict", "invalid_value"} for r in queue)
    require(summary.get("findings") == len(findings)
            and summary.get("unresolved_findings") == len(queue)
            and summary.get("unresolved_contradictions") == contradictions
            and summary.get("statuses") == dict(dispositions), "metadata audit summary disagrees with findings")
    return {"schema": "keum.v22-bibliography-review-queue.v1", "source_audit_sha256": digest(audit),
            "finding_count": len(findings), "accounted_findings": sum(dispositions.values()),
            "dispositions": dict(sorted(dispositions.items())), "queue_count": len(queue),
            "unresolved_contradictions": contradictions,
            "by_field": dict(sorted(Counter(r["field"] for r in queue).items())),
            "by_classification": dict(sorted(Counter(r["classification"] for r in queue).items())),
            "queue": queue, "source_retrieval_performed": False, "resolutions_applied": 0,
            "canonical_records_changed": 0, "claims_promoted": 0,
            "independent_human_validation": False}


def save(path, value):
    path = Path(path)
    require(not path.exists(), "output already exists; preserve the previous evidence")
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    if path.suffix == ".gz":
        payload = gzip.compress(payload, mtime=0)
    with path.open("xb") as handle:
        handle.write(payload)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    rag = sub.add_parser("rag")
    rag.add_argument("--report", type=Path, required=True)
    rag.add_argument("--benchmark", type=Path, required=True)
    meta = sub.add_parser("bibliography")
    meta.add_argument("--audit", type=Path, required=True)
    for child in (rag, meta):
        child.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        require(not args.output.exists(), "output already exists")
        result = audit_selection_report(read(args.report), read(args.benchmark)) if args.action == "rag" else review_queue(read(args.audit))
        result["input_file_sha256"] = {str(path): hashlib.sha256(path.read_bytes()).hexdigest()
                                      for path in ([args.report, args.benchmark] if args.action == "rag" else [args.audit])}
        result["report_sha256"] = digest(result)
        save(args.output, result)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        print("Evidence audit rejected: " + str(exc), file=sys.stderr)
        return 2
    print(json.dumps({"status": "completed", "output": str(args.output),
                      "new_model_inference": False, "resolutions_applied": 0}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
