"""Reproducible registry retrieval and evidence-selection evaluation.

Offline mode evaluates deterministic retrieval/fallback only. Live mode measures
an actual configured selector; replay mode scores recorded selector responses.
All reference labels concern registry relevance, not scientific verification.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import sys
import time

from grounded_answer import evidence, grounded_answer, select_evidence
from knowledge_graph import ROOT, build, retrieve
from knowledge_platform import LLMUnavailable
from selection_policy import (CONTEXT_VERSION, MAX_DESCRIPTION_CHARACTERS, MAX_VISIBLE_RECORDS,
                              POLICY_VERSION, selector_request_hints)
from lexical_retrieval import VERSION as LEXICAL_VERSION, PARAMETERS as LEXICAL_PARAMETERS


SCHEMA = "keum.rag_selection_evaluation.v1"
VALID_SELECTION = {"accepted", "abstained"}
IMPLEMENTATION_FILES = ("grounded_answer.py", "knowledge_platform.py", "knowledge_graph.py",
                        "lexical_retrieval.py", "selection_policy.py", "evaluate_selection.py")
QUALITY_GATES = {"min_exact_match", "max_invalid_rate", "max_fallback_rate", "max_unavailable_rate",
                 "min_correct_abstention_rate", "max_false_abstention_rate", "min_end_to_end_exact_match"}


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":")).encode()).hexdigest()


def registry_text(graph):
    return sorted(({k: n.get(k, "") for k in ("id", "label", "description")}
                   for n in graph["nodes"] if n["kind"] == "concept"),
                  key=lambda n: n["id"])


def validate_registry_binding(benchmark, graph):
    """New reviewed snapshots fail closed; historical fixtures remain replayable."""
    if benchmark.get("registry_policy") == "require_exact_snapshot":
        if benchmark.get("registry_text_sha256_at_authoring") != digest(registry_text(graph)):
            raise ValueError("Pinned registry text differs; review and version the benchmark explicitly")


def model_identity(metadata, model_name):
    """Bind a live report to the captured model digest without saving credentials."""
    if metadata is None:
        return None
    if not isinstance(metadata, dict) or not isinstance(metadata.get("models"), list) or \
            not isinstance(model_name, str) or not model_name.strip():
        raise ValueError("Captured model metadata requires a configured model and models list")
    matches = [row for row in metadata.get("models", [])
               if isinstance(row, dict) and model_name in {row.get("name"), row.get("model")}]
    if len(matches) != 1 or not isinstance(matches[0].get("digest"), str) or not matches[0]["digest"]:
        raise ValueError("Captured model metadata must contain one digest for the configured model")
    return {"name": model_name, "digest": matches[0]["digest"],
            "metadata_sha256": digest(metadata)}


def validate_benchmark(benchmark, graph):
    """Validate file and programmatic benchmarks before retrieval or model calls."""
    if not isinstance(benchmark, dict) or benchmark.get("schema") != "keum.rag_selection_benchmark.v1":
        raise ValueError("Unsupported benchmark schema")
    validate_registry_binding(benchmark, graph)
    nodes = {n["id"]: n for n in graph["nodes"] if n["kind"] == "concept"}
    seen = set()
    if not isinstance(benchmark.get("cases"), list) or not benchmark["cases"]:
        raise ValueError("The benchmark must contain cases")
    for case in benchmark["cases"]:
        if not isinstance(case, dict) or not isinstance(case.get("id"), str) or not case["id"].strip() or case["id"] in seen:
            raise ValueError("Case IDs must be unique strings")
        seen.add(case["id"])
        if not isinstance(case.get("query"), str) or not case["query"].strip():
            raise ValueError("Each case requires a nonempty query")
        for field in ("relevant_ids", "candidate_ids"):
            ids = case.get(field)
            if not isinstance(ids, list) or any(not isinstance(i, str) for i in ids):
                raise ValueError("Expected an ID list in " + field)
            if len(set(ids)) != len(ids) or any(i not in nodes for i in ids):
                raise ValueError("Duplicate or unknown ID in " + field)
        if len(case["candidate_ids"]) > 5:
            raise ValueError("Fixtures must fit the five-concept selector context")
        if not set(case["relevant_ids"]).issubset(case["candidate_ids"]):
            raise ValueError("Fixture omits a relevant concept")
        if any(not nodes[i].get("description") for i in case["candidate_ids"]):
            raise ValueError("Fixture concept lacks a description")
        expected_labels = case.get("relevant_labels")
        if expected_labels is not None and expected_labels != [nodes[i]["label"] for i in case["relevant_ids"]]:
            raise ValueError("Relevant label drift requires benchmark review: " + case["id"])
        annotations = case.get("annotation_source_sha256", {})
        if not isinstance(annotations, dict):
            raise ValueError("Annotation source hashes must be an object: " + case["id"])
        for cid, expected in annotations.items():
            if cid not in nodes or digest({k: nodes[cid].get(k, "")
                                          for k in ("id", "label", "description")}) != expected:
                raise ValueError("Annotation source text changed: " + case["id"])
    return benchmark


def load_benchmark(path, graph):
    return validate_benchmark(json.loads(Path(path).read_text(encoding="utf-8")), graph)


def governed_benchmark(benchmark):
    registration = benchmark.get("pre_registration") or {}
    return (str(benchmark.get("version", "")).startswith("v11-prospective-bilingual") or
            bool(registration.get("required_before_first_use")) or
            any((case.get("gold_review") or {}).get("requires_blinded_independent_review")
                for case in benchmark.get("cases", [])))


def authorize_benchmark_evaluation(benchmark, authorization=None):
    """Keep proposed prospective labels out of scoring, including offline use.

    Static schema validation is deliberately separate. A governed reviewed
    successor must carry the bound result of the gold/freeze/exposure preflight;
    changing one status string does not turn its proposed labels into gold.
    The authorization records attestations, not authenticated human identities.
    """
    status = benchmark.get("evaluation_status", "")
    registration = benchmark.get("pre_registration") or {}
    cases = benchmark.get("cases", [])
    if str(status).startswith("blocked"):
        raise ValueError("Prospective holdout is blocked pending independent gold review and implementation freeze")
    if not governed_benchmark(benchmark):
        return False
    annotations = [benchmark.get("annotation_status", "")] + [case.get("annotation_status", "") for case in cases]
    pending = any(any(marker in str(value).casefold() for marker in ("draft", "pending", "proposed"))
                  for value in annotations)
    pending |= any((case.get("gold_review") or {}).get("status") not in {"reviewed", "adjudicated"} for case in cases)
    if pending or status != "reviewed_frozen_for_first_use" or \
            benchmark.get("annotation_status") != "independently_human_reviewed_registry_relevance" or \
            benchmark.get("independent_human_validation") is not True:
        raise ValueError("Prospective holdout is blocked: publish a separately reviewed successor")
    if not isinstance(authorization, dict) or \
            authorization.get("status") != "eligible_for_first_scoring_by_attestation" or \
            authorization.get("benchmark_sha256") != digest(benchmark) or \
            authorization.get("review_result_sha256") != benchmark.get("gold_review_result_sha256") or \
            authorization.get("implementation_digest_sha256") != registration.get("implementation_digest_sha256"):
        raise ValueError("A bound check-holdout authorization is required before prospective scoring")
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from validation.current_rag import verify
    frozen = verify(ROOT)
    if authorization["implementation_digest_sha256"] != frozen["implementation_digest_sha256"]:
        raise ValueError("Holdout authorization differs from the current frozen implementation")
    return True


def governed_evaluation_controls(benchmark, mode, retrieval, k, suite, limit, timeout, request_timeout, metadata):
    registration = benchmark["pre_registration"]
    if suite != "full" or limit is not None or len(benchmark["cases"]) != registration.get("case_count") or \
            any("full" not in case.get("suites", ["full"]) for case in benchmark["cases"]) or \
            retrieval != registration.get("retrieval") or k != registration.get("k") or \
            timeout != registration.get("evaluation_timeout_seconds") or \
            request_timeout != registration.get("request_timeout_seconds"):
        raise ValueError("Prospective scoring requires the complete preregistered cohort, retrieval and budgets")
    gates = registration.get("thresholds")
    if not isinstance(gates, dict) or set(gates) != QUALITY_GATES or \
            any(type(value) not in {int, float} or not math.isfinite(value) or not 0 <= value <= 1
                for value in gates.values()):
        raise ValueError("Prospective scoring requires all original preregistered quality gates")
    if mode == "live":
        model = os.getenv("KEUM_LLM_MODEL")
        identity = model_identity(metadata, model)
        if model != registration.get("model") or not identity or identity["digest"] != registration.get("model_digest") or \
                os.getenv("KEUM_LLM_RETRIES", "1") != "0" or \
                os.getenv("KEUM_LLM_RESPONSE_FORMAT", "json_schema") != "json_schema":
            raise ValueError("Prospective scoring requires the pinned model digest, JSON schema and zero retries")


def new_evaluation_output(path):
    """Reject protected locations and old reports before retrieval or inference."""
    path = Path(path).resolve()
    if path.is_relative_to(ROOT) and not path.is_relative_to(ROOT / "build"):
        raise ValueError("Evaluation outputs inside the repository must use build/, preserving frozen inputs and history")
    for output in (path, path.with_suffix(".md")):
        if output.exists():
            raise ValueError("Preserve existing evaluation output; use a new path: " + str(output))
    if path == path.with_suffix(".md"):
        raise ValueError("Evaluation JSON output must differ from its Markdown report path")
    return path


def score_ids(predicted, expected):
    predicted, expected = set(predicted), set(expected)
    correct = len(predicted & expected)
    precision = correct / len(predicted) if predicted else float(not expected)
    recall = correct / len(expected) if expected else float(not predicted)
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1,
            "exact_match": float(predicted == expected)}


def mean(values):
    # Built-in sum changed float accumulation in Python 3.12. fsum makes
    # cross-version report replays stable without changing any quality gate.
    return math.fsum(values) / len(values) if values else None


def mean_scores(rows, key):
    values = [r[key] for r in rows if r.get(key) is not None]
    return ({name: mean([r[name] for r in values]) for name in
             ("precision", "recall", "f1", "exact_match")} if values else None)


def fixture_context(graph, case):
    nodes = {n["id"]: n for n in graph["nodes"]}
    return {"query": case["query"], "retrieval": "fixed editor-labelled candidate fixture",
            "results": [{"concept": nodes[i], "neighbors": []}
                        for i in case["candidate_ids"]]}


def replay_selector(responses, case_id):
    def select(_context):
        response = responses.get(case_id)
        if isinstance(response, str):
            return response
        if isinstance(response, dict) and response.get("status") == "unavailable":
            raise LLMUnavailable("Recorded model unavailability")
        if isinstance(response, dict) and response.get("status") == "invalid_response_type":
            return None
        if isinstance(response, dict) and isinstance(response.get("response"), str):
            return response["response"]
        raise ValueError("Missing or invalid replay response for " + case_id)
    return select


def replay_responses(payload, graph, benchmark, retrieval, k):
    """Accept a case-response map or a captured live/replay report.

    Report replay rejects changed gold, registry text and candidate mode. It
    reproduces recorded response outcomes, never makes a fresh model request.
    Raw responses are stored without request headers, URLs or exception text.
    """
    if not isinstance(payload, dict):
        raise ValueError("Replay requires a response map or a captured evaluation report")
    if payload.get("schema") != SCHEMA:
        return payload
    if payload.get("mode") not in {"live", "replay"}:
        raise ValueError("An offline baseline contains no model responses to replay")
    if payload.get("benchmark_sha256") != digest(benchmark):
        raise ValueError("Replay benchmark differs from the recorded benchmark")
    if payload.get("registry_text_sha256") != digest(registry_text(graph)):
        raise ValueError("Replay registry text differs from the recorded registry")
    if payload.get("retrieval_mode") != retrieval or payload.get("k") != k:
        raise ValueError("Replay candidate mode/k differs from the recorded evaluation")
    rows = payload.get("cases")
    if not isinstance(rows, list):
        raise ValueError("Evaluation report has no recorded cases")
    captured = {}
    cases_by_id = {case["id"]: case for case in benchmark["cases"]}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or row["id"] in captured:
            raise ValueError("Malformed or duplicate recorded case")
        response = row.get("selector_response")
        if not isinstance(response, dict) or response.get("status") not in {
                "response", "unavailable", "not_attempted", "budget_exhausted", "invalid_response_type"}:
            raise ValueError("Report does not contain raw response capture for " + row["id"])
        if response["status"] == "response" and not isinstance(response.get("response"), str):
            raise ValueError("Recorded model response must be a string")
        if row["id"] not in cases_by_id:
            raise ValueError("Recorded case is absent from the benchmark")
        case = cases_by_id[row["id"]]
        context = fixture_context(graph, case) if retrieval == "fixture" else retrieve(graph, case["query"], k)
        visible = evidence(context)
        if row.get("retrieved_ids") != [hit["concept"]["id"] for hit in context["results"]] or \
                row.get("visible_ids") != [hit["concept_id"] for hit in visible]:
            raise ValueError("Replay retrieval/visible context differs for " + row["id"])
        context_digest = digest({"query": case["query"], "evidence": visible})
        if row.get("selector_context_sha256", context_digest) != context_digest:
            raise ValueError("Replay selector context differs for " + row["id"])
        analysis_digest = row.get("selector_request_analysis_sha256")
        if analysis_digest is not None and analysis_digest != digest(selector_request_hints(context)):
            raise ValueError("Replay request analysis differs for " + row["id"])
        captured[row["id"]] = response
    return captured


def evaluate(graph, benchmark, *, mode="offline", retrieval="lexical", k=8,
             suite="full", selector=None, responses=None, limit=None, timeout=None, request_timeout=None,
             model_metadata=None, holdout_authorization=None):
    validate_benchmark(benchmark, graph)
    governed = authorize_benchmark_evaluation(benchmark, holdout_authorization)
    if governed:
        governed_evaluation_controls(benchmark, mode, retrieval, k, suite, limit, timeout, request_timeout, model_metadata)
        if mode == "live" and selector is not None:
            raise ValueError("Governed live evaluation requires the configured endpoint, not a custom selector")
    if mode not in {"offline", "live", "replay"}:
        raise ValueError("Unknown evaluation mode")
    if retrieval not in {"lexical", "fixture"}:
        raise ValueError("Unknown retrieval mode")
    if not 1 <= k <= 20:
        raise ValueError("k must be in [1, 20]")
    cases = [c for c in benchmark["cases"] if suite in c.get("suites", ["full"])]
    if limit is not None:
        if limit < 1:
            raise ValueError("limit must be positive")
        cases = cases[:limit]
    if not cases:
        raise ValueError("The requested suite has no cases")
    identity = model_identity(model_metadata, os.getenv("KEUM_LLM_MODEL")) if mode == "live" else None
    if mode == "replay" and isinstance(responses, dict) and responses.get("schema") == SCHEMA:
        identity = responses.get("model_identity")
    replay_source_sha256 = None
    replay_source_implementation = None
    if mode == "replay":
        if isinstance(responses, dict) and responses.get("schema") == SCHEMA:
            replay_source_sha256 = digest(responses)
            replay_source_implementation = responses.get("implementation_sha256")
        responses = replay_responses(responses, graph, benchmark, retrieval, k)
        missing = [c["id"] for c in cases if c["id"] not in responses]
        if missing:
            raise ValueError("Replay has missing cases: " + ", ".join(missing))
    if timeout is not None and timeout <= 0:
        raise ValueError("timeout must be positive")
    if request_timeout is not None and request_timeout <= 0:
        raise ValueError("request timeout must be positive")
    deadline = time.monotonic() + timeout if timeout is not None else None
    per_case = []
    for case in cases:
        context = fixture_context(graph, case) if retrieval == "fixture" else retrieve(graph, case["query"], k)
        retrieved = [r["concept"]["id"] for r in context["results"]]
        available_rows = evidence(context)
        visible = [r["concept_id"] for r in available_rows]
        expected = case["relevant_ids"]
        choose = None
        recorded_status = None
        if mode == "live":
            choose = selector or select_evidence
        elif mode == "replay":
            recorded = responses[case["id"]]
            recorded_status = recorded.get("status") if isinstance(recorded, dict) else None
            if recorded_status not in {"not_attempted", "budget_exhausted"}:
                choose = replay_selector(responses, case["id"])
        started = time.monotonic()
        budget_exhausted = recorded_status == "budget_exhausted" or (
            deadline is not None and started >= deadline and mode != "offline")
        captured = {"status": "not_attempted"}

        def capture_choice(context):
            try:
                raw = choose(context)
            except LLMUnavailable:
                # Exception messages may contain endpoint/credential information.
                captured["status"] = "unavailable"
                raise
            if isinstance(raw, str):
                captured.update(status="response", response=raw)
            else:
                captured["status"] = "invalid_response_type"
            return raw

        previous_timeout = os.environ.get("KEUM_LLM_TIMEOUT")
        if choose is not None and not budget_exhausted:
            request_budget = request_timeout or float(previous_timeout or "120")
            if deadline is not None:
                request_budget = min(request_budget, max(0.001, deadline - started))
            os.environ["KEUM_LLM_TIMEOUT"] = str(request_budget)
        try:
            answer = grounded_answer(context, capture_choice if choose is not None and not budget_exhausted else None)
        finally:
            if previous_timeout is None:
                os.environ.pop("KEUM_LLM_TIMEOUT", None)
            else:
                os.environ["KEUM_LLM_TIMEOUT"] = previous_timeout
        if budget_exhausted:
            answer["selection_status"] = "budget_exhausted"
            answer["fallback_reason"] = "evaluation_budget_exhausted"
            captured["status"] = "budget_exhausted"
        latency = time.monotonic() - started
        status = answer["selection_status"]
        output_ids = [r["concept_id"] for r in answer["evidence"]]
        selection_scores = None
        if status in VALID_SELECTION:
            selection_scores = score_ids(answer["selected_concept_ids"], expected)
        elif status == "invalid_output":
            selection_scores = dict.fromkeys(("precision", "recall", "f1", "exact_match"), 0.0)
        # A retrieved empty pool is a real pipeline outcome, not a model response.
        # All positive misses and transport/format failures count as zero here.
        pipeline_scores = None
        if mode != "offline":
            if status in VALID_SELECTION or (not visible and status == "not_attempted"):
                pipeline_scores = score_ids(answer["effective_concept_ids"], expected)
            else:
                pipeline_scores = dict.fromkeys(("precision", "recall", "f1", "exact_match"), 0.0)
        available_lookup = {r["concept_id"]: r for r in available_rows}
        correct_citations = sum(
            r == available_lookup.get(r["concept_id"])
            and f'[{r["concept_id"]}]' in answer["answer"]
            and r["excerpt"] in answer["answer"] for r in answer["evidence"])
        gold = set(expected)
        per_case.append({
            "id": case["id"], "kind": case.get("kind"), "query": case["query"],
            "expected_ids": expected, "retrieved_ids": retrieved, "visible_ids": visible,
            "retrieval_recall": len(gold & set(retrieved)) / len(gold) if gold else None,
            "retrieval_precision": len(gold & set(retrieved)) / len(retrieved) if retrieved and gold else (0.0 if gold else None),
            "reciprocal_rank": next((1.0 / (i + 1) for i, cid in enumerate(retrieved) if cid in gold), 0.0) if gold else None,
            "visible_recall": len(gold & set(visible)) / len(gold) if gold else None,
            "context_complete": gold.issubset(visible),
            "selection_attempted": answer["selection_attempted"], "selection_status": status,
            "selector_response": captured,
            "selector_context_sha256": digest({"query": case["query"], "evidence": available_rows}),
            "selector_request_analysis_sha256": digest(selector_request_hints(context)),
            "selected_ids": answer["selected_concept_ids"], "selection_scores": selection_scores,
            "effective_selected_ids": answer["effective_concept_ids"],
            "selection_policy": answer["selection_policy"],
            "end_to_end_scores": pipeline_scores,
            "answer_status": answer["answer_status"], "fallback_reason": answer["fallback_reason"],
            "returned_ids": output_ids, "returned_evidence_scores": score_ids(output_ids, expected),
            "citation_count": len(output_ids), "valid_registry_citations": correct_citations,
            "latency_seconds": round(latency, 6),
        })
    answerable = [r for r in per_case if r["expected_ids"]]
    unanswerable = [r for r in per_case if not r["expected_ids"]]
    attempts = [r for r in per_case if r["selection_attempted"]]
    completed = [r for r in attempts if r["selection_status"] != "unavailable"]
    valid = [r for r in attempts if r["selection_status"] in VALID_SELECTION]
    counts = Counter(r["selection_status"] for r in per_case)
    citations = sum(r["citation_count"] for r in per_case)
    llm = None
    if mode != "offline":
        negative_attempts = [r for r in completed if not r["expected_ids"]]
        positive_attempts = [r for r in completed if r["expected_ids"]]
        llm = {
            "attempted_cases": len(attempts), "completed_responses": len(completed),
            "valid_responses": len(valid), "invalid_outputs": counts["invalid_output"],
            "unavailable_cases": counts["unavailable"],
            "invalid_output_rate": counts["invalid_output"] / len(completed) if completed else None,
            "unavailable_rate": counts["unavailable"] / len(attempts) if attempts else None,
            "quality": mean_scores(completed, "selection_scores"),
            "quality_given_complete_context": mean_scores([r for r in completed if r["context_complete"]], "selection_scores"),
            "complete_context_evaluated_cases": sum(r["context_complete"] for r in completed),
            "valid_output_quality": mean_scores(valid, "selection_scores"),
            "correct_abstention_rate": mean([float(r["selection_status"] == "abstained") for r in negative_attempts]),
            "false_abstention_rate": mean([float(r["selection_status"] == "abstained") for r in positive_attempts]),
            "latency_p50_seconds": statistics.median([r["latency_seconds"] for r in attempts]) if attempts else None,
            "latency_max_seconds": max((r["latency_seconds"] for r in attempts), default=None),
        }
    status = "baseline_only" if mode == "offline" else (
        "budget_exhausted" if counts["budget_exhausted"] else
        "model_unavailable" if attempts and not completed else
        "partial_model_unavailable" if counts["unavailable"] else
        "no_model_calls" if not attempts else "evaluated")
    registry_sha = digest(registry_text(graph))
    report = {
        "schema": SCHEMA, "generated_at": datetime.now(timezone.utc).isoformat(),
        "mode": mode, "status": status, "retrieval_mode": retrieval, "k": k,
        "suite": suite, "case_count": len(per_case), "answerable_cases": len(answerable),
        "unanswerable_cases": len(unanswerable), "benchmark_version": benchmark.get("version"),
        "benchmark_sha256": digest(benchmark), "registry_text_sha256": registry_sha,
        "registry_drift": registry_sha != benchmark.get("registry_text_sha256_at_authoring"),
        "annotation_status": benchmark.get("annotation_status"),
        "model": os.getenv("KEUM_LLM_MODEL") if mode == "live" else None,
        "model_identity": identity,
        "implementation_sha256": {name: hashlib.sha256((ROOT / "concept_engine" / name).read_bytes()).hexdigest()
                                  for name in IMPLEMENTATION_FILES},
        "retrieval_configuration": {"version": LEXICAL_VERSION, **LEXICAL_PARAMETERS,
                                    "embedding_model": None, "translation_model": None}
                                   if retrieval == "lexical" else {"version": "fixed_annotated_candidates.v1"},
        "context_configuration": {"version": CONTEXT_VERSION, "max_records": MAX_VISIBLE_RECORDS,
                                  "max_description_characters": MAX_DESCRIPTION_CHARACTERS},
        "model_configuration": {"temperature": 0, "max_tokens": 96,
                                "selection_policy_version": POLICY_VERSION,
                                "response_format": os.getenv("KEUM_LLM_RESPONSE_FORMAT", "json_schema"),
                                "request_timeout_seconds": request_timeout or float(os.getenv("KEUM_LLM_TIMEOUT", "120")),
                                "retries": max(0, min(2, int(os.getenv("KEUM_LLM_RETRIES", "1"))))} if mode == "live" else None,
        "model_execution": {"offline": "not_run", "live": "configured_endpoint", "replay": "recorded_responses_not_live"}[mode],
        "replay_source_report_sha256": replay_source_sha256,
        "replay_source_implementation_sha256": replay_source_implementation,
        "replay_scope": "recorded_model_responses_scored_with_current_pipeline_policy_not_a_new_model_run" if mode == "replay" else None,
        "retrieval": {
            "mean_precision_at_k": mean([r["retrieval_precision"] for r in answerable]),
            "mean_recall_at_k": mean([r["retrieval_recall"] for r in answerable]),
            "mrr_at_k": mean([r["reciprocal_rank"] for r in answerable]),
            "visible_context_recall": mean([r["visible_recall"] for r in answerable]),
            "complete_visible_context_rate": mean([float(r["context_complete"]) for r in answerable]),
        },
        "selection_status_counts": dict(counts), "selection_quality": llm,
        "end_to_end_quality": mean_scores(per_case, "end_to_end_scores"),
        "pipeline_policy": {"version": POLICY_VERSION,
                            "applied_cases": sum(r["selection_policy"]["applied"] for r in per_case),
                            "corrected_cases": sum(r["selection_policy"]["changed"] for r in per_case),
                            "correction_reasons": dict(Counter(r["selection_policy"]["reason"] for r in per_case
                                                               if r["selection_policy"]["changed"]))},
        "no_context_cases": sum(not r["visible_ids"] for r in per_case),
        "registry_binding_policy": benchmark.get("registry_policy", "historical_drift_reported"),
        "benchmark_independent_human_validation": benchmark.get("independent_human_validation", False),
        "holdout_authorization": holdout_authorization,
        "evaluation_timeout_seconds": timeout,
        "budget_exhausted_cases": counts["budget_exhausted"],
        "fallback_count": sum(r["answer_status"] == "registry_fallback" for r in per_case),
        "fallback_rate": mean([float(r["answer_status"] == "registry_fallback") for r in per_case]),
        "returned_evidence_quality": mean_scores(per_case, "returned_evidence_scores"),
        "registry_citation_coverage": sum(r["valid_registry_citations"] for r in per_case) / citations if citations else None,
        "rendered_citation_count": citations,
        "scientific_source_attribution": "not_evaluated_registry_ids_are_not_page_level_citations",
        "metric_policy": "Retrieval averages use answerable cases. LLM quality averages raw completed model selections before deterministic policy: invalid outputs count as zero, unavailable responses are reported separately. Exact-name scope completion and dimensional-calibration refusals never improve a raw model metric or its existing gate. They are logged separately and affect end-to-end quality only after a valid model response. End-to-end quality uses every case: positive retrieval misses and model/transport/budget failures score zero; an empty retrieved context can correctly abstain at the pipeline level but never counts as a model abstention. Fallback evidence never enters LLM or end-to-end quality. Offline mode has no end-to-end LLM score. Conditional quality requires all relevant IDs in visible context. Empty gold with nonempty context requires explicit model abstention for the LLM metric; policy abstention is a distinct pipeline result. Fixture metrics concern the fixed candidate pool, not retrieval performance. Replay scores recorded model responses with the current pipeline policy, retaining the source report and implementation digests; it is not a new inference or a rewrite of a historical report.",
        "cases": per_case,
    }
    if governed:
        report["configured_gates"] = dict(benchmark["pre_registration"]["thresholds"])
        report["gate_failures"] = check_gates(report, **report["configured_gates"])
        report["gates_passed"] = not report["gate_failures"] and report["status"] in {"evaluated", "partial_model_unavailable"}
    return report


def check_gates(report, *, min_exact_match=None, max_invalid_rate=None,
                max_fallback_rate=None, max_unavailable_rate=None,
                min_correct_abstention_rate=None, max_false_abstention_rate=None,
                min_end_to_end_exact_match=None):
    failures = []
    quality = report.get("selection_quality") or {}
    metrics = [
        ("selection exact match", (quality.get("quality") or {}).get("exact_match"), min_exact_match, "min"),
        ("invalid output rate", quality.get("invalid_output_rate"), max_invalid_rate, "max"),
        ("fallback rate", report.get("fallback_rate"), max_fallback_rate, "max"),
        ("unavailable rate", quality.get("unavailable_rate"), max_unavailable_rate, "max"),
        ("correct abstention rate", quality.get("correct_abstention_rate"), min_correct_abstention_rate, "min"),
        ("false abstention rate", quality.get("false_abstention_rate"), max_false_abstention_rate, "max"),
        ("end-to-end exact match", (report.get("end_to_end_quality") or {}).get("exact_match"),
         min_end_to_end_exact_match, "min"),
    ]
    for name, value, threshold, direction in metrics:
        if threshold is None:
            continue
        if not 0 <= threshold <= 1:
            raise ValueError("Gate thresholds must be between 0 and 1")
        if value is None:
            failures.append(name + " is not measured")
        elif (direction == "min" and value < threshold) or (direction == "max" and value > threshold):
            failures.append(f"{name} = {value:.4f}, required {direction} {threshold:.4f}")
    return failures


def markdown_report(report):
    def fmt(x):
        return "not measured" if x is None else f"{x:.3f}"
    quality = report.get("selection_quality") or {}
    selected = quality.get("quality") or {}
    rows = [
        "# KEUM registry selection evaluation", "",
        f"Mode: **{report['mode']}**; status: **{report['status']}**; candidate source: **{report['retrieval_mode']}**.", "",
        "This benchmark tests selection of registry descriptions. It does not validate scientific claims or page-level source attribution.", "",
        f"Cases: {report['case_count']} ({report['answerable_cases']} answerable; {report['unanswerable_cases']} requiring abstention).",
        f"Annotation: `{report['annotation_status']}`. Registry text drift: `{report['registry_drift']}`.", "",
        "| Metric | Value |", "| --- | ---: |",
        f"| Retrieval recall in returned pool | {fmt(report['retrieval']['mean_recall_at_k'])} |",
        f"| Recall in bounded visible context | {fmt(report['retrieval']['visible_context_recall'])} |",
        f"| LLM selection precision | {fmt(selected.get('precision'))} |",
        f"| LLM selection recall | {fmt(selected.get('recall'))} |",
        f"| LLM selection F1 | {fmt(selected.get('f1'))} |",
        f"| LLM selection exact match | {fmt(selected.get('exact_match'))} |",
        f"| End-to-end exact match, all cases | {fmt((report.get('end_to_end_quality') or {}).get('exact_match'))} |",
        f"| Deterministic policy corrections | {report.get('pipeline_policy', {}).get('corrected_cases', 0)} |",
        f"| Invalid output rate among responses | {fmt(quality.get('invalid_output_rate'))} |",
        f"| Unavailable rate among attempts | {fmt(quality.get('unavailable_rate'))} |",
        f"| Correct model abstention rate | {fmt(quality.get('correct_abstention_rate'))} |",
        f"| False model abstention rate | {fmt(quality.get('false_abstention_rate'))} |",
        f"| Deterministic fallback rate | {fmt(report['fallback_rate'])} |",
        f"| Rendered registry citation coverage | {fmt(report['registry_citation_coverage'])} |", "",
        "Fallback results do not contribute to any LLM quality metric. Policy corrections affect the pipeline metric only; all selection and abstention gates still use the raw model output. An offline run has no LLM score.", "",
        "## Cases", "", "| Case | Expected IDs | Raw selected IDs | Returned IDs | Selector status | Policy correction | Exact raw selection |",
        "| --- | --- | --- | --- | --- | --- | ---: |",
    ]
    for case in report["cases"]:
        policy = case.get("selection_policy", {})
        rows.append(f"| {case['id']} | {', '.join(case['expected_ids']) or 'abstain'} | {', '.join(case['selected_ids']) or 'none'} | {', '.join(case['returned_ids']) or 'none'} | {case['selection_status']} | {policy.get('reason') if policy.get('changed') else 'none'} | {fmt((case.get('selection_scores') or {}).get('exact_match'))} |")
    rows += ["", "## Metric definitions", "", report["metric_policy"], "",
             "## Reproduction", "", f"Benchmark SHA-256: `{report['benchmark_sha256']}`.",
             f"Registry text SHA-256: `{report['registry_text_sha256']}`.", ""]
    if report.get("gate_failures"):
        rows += ["## Failed gates", ""] + ["- " + f for f in report["gate_failures"]] + [""]
    return "\n".join(rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", type=Path, default=ROOT / "data/rag_selection_benchmark_current.json")
    parser.add_argument("--mode", choices=("offline", "live", "replay"), default="offline")
    parser.add_argument("--retrieval", choices=("lexical", "fixture"), default="lexical")
    parser.add_argument("--suite", default="full")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--k", type=int, default=8)
    parser.add_argument("--timeout", type=float, help="Total selection-evaluation budget in seconds")
    parser.add_argument("--request-timeout", type=float, help="Per-request LLM timeout, also capped by the remaining total budget")
    parser.add_argument("--responses", type=Path, help="Replay a captured live/replay report or a JSON map of case IDs to raw responses/statuses")
    parser.add_argument("--model-metadata", type=Path,
                        help="Captured Ollama /api/tags JSON; bind the report to the configured model digest")
    parser.add_argument("--holdout-authorization", type=Path,
                        help="Bound check-holdout result required for a reviewed prospective successor")
    parser.add_argument("--preregistered-gates", action="store_true",
                        help="Use the frozen benchmark gate/retrieval contract; reject overrides and subsets")
    parser.add_argument("--out", type=Path, default=ROOT / "build/rag-evaluation/report.json")
    parser.add_argument("--min-exact-match", type=float)
    parser.add_argument("--min-end-to-end-exact-match", type=float)
    parser.add_argument("--max-invalid-rate", type=float)
    parser.add_argument("--max-fallback-rate", type=float)
    parser.add_argument("--max-unavailable-rate", type=float)
    parser.add_argument("--min-correct-abstention-rate", type=float,
                        help="Minimum explicit abstention rate on completed unanswerable cases")
    parser.add_argument("--max-false-abstention-rate", type=float,
                        help="Maximum explicit abstention rate on completed answerable cases")
    args = parser.parse_args(argv)
    try:
        args.out = new_evaluation_output(args.out)
        graph = build()
        benchmark = load_benchmark(args.benchmark, graph)
        if governed_benchmark(benchmark) and not args.preregistered_gates:
            raise ValueError("Prospective scoring requires --preregistered-gates")
        if args.preregistered_gates:
            registration = benchmark.get("pre_registration", {})
            thresholds = registration.get("thresholds")
            allowed = {"min_exact_match", "max_invalid_rate", "max_fallback_rate", "max_unavailable_rate",
                       "min_correct_abstention_rate", "max_false_abstention_rate", "min_end_to_end_exact_match"}
            if not isinstance(thresholds, dict) or set(thresholds) != allowed:
                raise ValueError("Pre-registration must define every quality gate")
            if args.retrieval != registration.get("retrieval") or args.k != registration.get("k") or \
                    args.limit is not None or args.suite != "full":
                raise ValueError("Pre-registered retrieval, k and complete suite cannot be overridden")
            for name, value in thresholds.items():
                if getattr(args, name) not in (None, value):
                    raise ValueError("Pre-registered quality gates cannot be overridden")
                setattr(args, name, value)
        responses = json.loads(args.responses.read_text(encoding="utf-8")) if args.responses else None
        metadata = json.loads(args.model_metadata.read_text(encoding="utf-8")) if args.model_metadata else None
        authorization = json.loads(args.holdout_authorization.read_text(encoding="utf-8")) if args.holdout_authorization else None
        report = evaluate(graph, benchmark, mode=args.mode, retrieval=args.retrieval, k=args.k,
                          suite=args.suite, responses=responses, limit=args.limit,
                          timeout=args.timeout, request_timeout=args.request_timeout, model_metadata=metadata,
                          holdout_authorization=authorization)
        report["input_files_sha256"] = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                                         for name in ("data/catalog.json", "data/references.json")}
        report["benchmark_file_sha256"] = hashlib.sha256(args.benchmark.read_bytes()).hexdigest()
        if args.model_metadata:
            report["model_metadata_file_sha256"] = hashlib.sha256(args.model_metadata.read_bytes()).hexdigest()
        report["configured_gates"] = {name: getattr(args, name) for name in (
            "min_exact_match", "max_invalid_rate", "max_fallback_rate", "max_unavailable_rate",
            "min_correct_abstention_rate", "max_false_abstention_rate", "min_end_to_end_exact_match")}
        report["gate_failures"] = check_gates(report, min_exact_match=args.min_exact_match,
                                              max_invalid_rate=args.max_invalid_rate,
                                              max_fallback_rate=args.max_fallback_rate,
                                              max_unavailable_rate=args.max_unavailable_rate,
                                              min_correct_abstention_rate=args.min_correct_abstention_rate,
                                              max_false_abstention_rate=args.max_false_abstention_rate,
                                              min_end_to_end_exact_match=args.min_end_to_end_exact_match)
        report["gates_passed"] = (not report["gate_failures"] and report["status"] in {"evaluated", "partial_model_unavailable"}
                                  if any(v is not None for v in report["configured_gates"].values()) else None)
    except (ValueError, KeyError, OSError) as exc:
        parser.error(str(exc))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as output:
        output.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    with args.out.with_suffix(".md").open("x", encoding="utf-8") as output:
        output.write(markdown_report(report))
    print(json.dumps({key: report[key] for key in ("mode", "status", "case_count", "fallback_rate", "selection_quality", "gate_failures")}, ensure_ascii=False))
    if report["status"] in {"model_unavailable", "no_model_calls", "budget_exhausted"} and args.mode != "offline":
        return 2
    return 1 if report["gate_failures"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
