"""Prepare blind gold review and audit preregistered paired selector repeats.

No inference is performed. New files are exclusive-create; historical gold and
gates are never rewritten. Reviewer independence is an attestation, not identity
authentication. Runtime audits verify retained observations, not the absence of
unrecorded experiments. Full policy replay remains evidence_tools.bundle's job.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import random
import re

from evidence_tools.bundle import read, require, safe_path, sha, timestamp
from evidence_tools.selector_transition import canonical_sha, case_index, counted_case
from knowledge_service.runtime_state import DEFAULT_OLLAMA_IMAGE, audit_ollama_runtime_evidence


PRIORITY_CASES = frozenset({"isolated-20261206-019", "isolated-20261206-027", "isolated-20261206-040"})
CONTRACT_FIELDS = ("benchmark_sha256", "registry_text_sha256", "retrieval_mode", "k",
                   "retrieval_configuration", "context_configuration", "evaluation_timeout_seconds",
                   "configured_gates", "input_files_sha256", "benchmark_file_sha256")
CASE_BINDINGS = ("id", "query", "expected_ids", "visible_ids", "retrieved_ids", "selector_context_sha256")
GATES = {"min_exact_match", "min_end_to_end_exact_match", "max_invalid_rate", "max_unavailable_rate",
         "max_fallback_rate", "min_correct_abstention_rate", "max_false_abstention_rate"}


def write_new(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as handle:
        handle.write(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def registry_records(catalog):
    records = [{"id": "concept:" + str(row["id"]), "label": row["name"],
                "description": row.get("description", "")} for row in catalog]
    require(len({row["id"] for row in records}) == len(records), "Duplicate registry IDs")
    return sorted(records, key=lambda row: row["id"])


def question_contract(cases):
    """Gold publication may change metadata, never silently change reviewed input."""
    return sorted(({key: row.get(key) for key in ("id", "query", "language", "pair_id")} for row in cases),
                  key=lambda row: row["id"])


def prepare_review(benchmark, records):
    """Use the entire registry, avoiding gold/cardinality/ranking hints in a packet."""
    require(benchmark.get("schema") == "keum.rag_selection_benchmark.v1", "Unknown benchmark schema")
    require(benchmark.get("registry_text_sha256_at_authoring") == canonical_sha(records), "Registry binding differs")
    rows = benchmark.get("cases", [])
    require(rows and len({row["id"] for row in rows}) == len(rows), "Missing or duplicate benchmark cases")
    known = {row["id"] for row in records}
    for row in rows:
        require(isinstance(row.get("query"), str) and row["query"].strip(), "Empty review query")
        require(isinstance(row.get("relevant_ids"), list) and len(set(row["relevant_ids"])) == len(row["relevant_ids"])
                and set(row["relevant_ids"]).issubset(known), "Unknown or duplicate proposed gold")
    packet = {"schema": "keum.selector-gold-review-packet.v1", "registry": records,
              "instructions": "Select the smallest sufficient set of registry descriptions. Distinguish the requested subject from context. State alternative readings explicitly; do not infer missing facts. Registry relevance is not scientific truth. Complete independently before seeing predictions, proposed gold, or the other review.",
              "cases": [{"id": row["id"], "query": row["query"], "language": row.get("language"), "pair_id": row.get("pair_id"),
                         "scope_review_required": row["id"] in PRIORITY_CASES or
                         (row.get("gold_review") or {}).get("ambiguity") is True} for row in rows]}
    binding = {"schema": "keum.selector-gold-review-binding.v1", "packet_sha256": canonical_sha(packet),
               "benchmark_sha256": canonical_sha(benchmark), "registry_text_sha256": canonical_sha(records),
               "original_gold": {row["id"]: row["relevant_ids"] for row in rows},
               "historical_gold_mutation_allowed": False}
    blank = {"schema": "keum.selector-gold-review.v1", "packet_sha256": canonical_sha(packet),
             "reviewer": {"id": None, "actor_kind": None, "independent_of_authoring_and_implementation": None,
                          "predictions_seen": None, "proposed_gold_seen": None, "other_review_seen": None},
             "completed_at": None,
             "cases": [{"id": row["id"], "decision": None, "relevant_ids": None,
                        "scope_interpretation": None, "rationale": None, "evidence": []} for row in rows]}
    return packet, binding, blank


def review_actor(actor, adjudicator=False):
    require(isinstance(actor, dict) and isinstance(actor.get("id"), str) and actor["id"].strip(), "Missing reviewer identity")
    require(actor.get("actor_kind") in {"human", "ai"}, "Declare reviewer actor kind")
    require(actor.get("independent_of_authoring_and_implementation") is True, "Reviewer is not independent by attestation")
    for field in ("predictions_seen", "proposed_gold_seen") + (() if adjudicator else ("other_review_seen",)):
        require(actor.get(field) is False, "Review is not blinded: " + field)
    return actor["id"]


def review_decision(row, registry):
    require(row.get("decision") in {"label", "ambiguous"}, "Review decision must be label or ambiguous")
    for name in ("rationale", "scope_interpretation"):
        require(isinstance(row.get(name), str) and row[name].strip(), "Review needs " + name)
    ids = row.get("relevant_ids")
    if row["decision"] == "ambiguous":
        require(ids is None, "Ambiguous review must not silently choose a gold set")
        return None
    require(isinstance(ids, list) and all(isinstance(cid, str) for cid in ids)
            and len(set(ids)) == len(ids) and set(ids).issubset(registry), "Invalid reviewed IDs")
    citations = row.get("evidence")
    require(isinstance(citations, list), "Evidence must be a list")
    cited = set()
    for item in citations:
        require(isinstance(item, dict) and item.get("id") in registry, "Unknown evidence record")
        excerpt = item.get("excerpt")
        node = registry[item["id"]]
        require(isinstance(excerpt, str) and excerpt.strip() and
                excerpt in node["label"] + "\n" + node["description"], "Evidence excerpt is not literal registry text")
        cited.add(item["id"])
    require(set(ids).issubset(cited), "Every selected record needs literal supporting evidence")
    return sorted(ids)


def validate_reviews(packet, binding, reviews, adjudication=None):
    require(packet.get("schema") == "keum.selector-gold-review-packet.v1" and
            binding.get("schema") == "keum.selector-gold-review-binding.v1", "Unknown review packet/binding")
    packet_sha = canonical_sha(packet)
    require(binding["packet_sha256"] == packet_sha and
            binding["registry_text_sha256"] == canonical_sha(packet["registry"]), "Review packet changed")
    require(binding.get("historical_gold_mutation_allowed") is False, "Historical gold must remain immutable")
    cases = {row["id"]: row for row in packet["cases"]}
    require(len(cases) == len(packet["cases"]) and set(cases) == set(binding["original_gold"]), "Review cohort differs")
    registry = {row["id"]: row for row in packet["registry"]}
    require(len(registry) == len(packet["registry"]), "Duplicate review registry records")
    require(len(reviews) == 2, "Exactly two independent reviews are required")
    identities, indexed = [], []
    for review in reviews:
        require(review.get("schema") == "keum.selector-gold-review.v1" and
                review.get("packet_sha256") == packet_sha, "Review binds another packet")
        identities.append(review_actor(review.get("reviewer")))
        timestamp(review["completed_at"])
        rows = review.get("cases", [])
        require(len(rows) == len(cases) and {row["id"] for row in rows} == set(cases), "Incomplete or duplicate review cases")
        indexed.append({row["id"]: review_decision(row, registry) for row in rows})
    require(len(set(identities)) == 2, "Reviewers must have distinct identities")
    unresolved = {cid for cid in cases if indexed[0][cid] is None or indexed[1][cid] is None
                  or indexed[0][cid] != indexed[1][cid] or cases[cid]["scope_review_required"]}
    resolved = {}
    human = all(review["reviewer"]["actor_kind"] == "human" for review in reviews)
    if adjudication is not None:
        require(adjudication.get("schema") == "keum.selector-gold-adjudication.v1" and
                adjudication.get("packet_sha256") == packet_sha and
                adjudication.get("review_sha256") == [canonical_sha(review) for review in reviews],
                "Adjudication does not bind both original reviews")
        identity = review_actor(adjudication.get("reviewer"), adjudicator=True)
        require(identity not in identities, "Adjudicator must be a third person or agent")
        when = timestamp(adjudication["completed_at"])
        require(all(when >= timestamp(review["completed_at"]) for review in reviews), "Adjudication precedes reviews")
        rows = adjudication.get("cases", [])
        require(len({row["id"] for row in rows}) == len(rows) and
                {row["id"] for row in rows} == unresolved, "Adjudicate exactly all unresolved/priority cases")
        resolved = {row["id"]: review_decision(row, registry) for row in rows}
        human &= adjudication["reviewer"]["actor_kind"] == "human"
    pending = sorted(cid for cid in unresolved if resolved.get(cid) is None)
    gold = {cid: resolved.get(cid, indexed[0][cid]) for cid in cases if cid not in pending}
    return {"schema": "keum.selector-gold-review-result.v1",
            "status": "blocked_unresolved" if pending else "completed_human_attested" if human else "completed_ai_assisted",
            "packet_sha256": packet_sha, "original_benchmark_sha256": binding["benchmark_sha256"],
            "registry_text_sha256": canonical_sha(packet["registry"]),
            "reviewed_questions_sha256": canonical_sha(question_contract(packet["cases"])),
            "review_sha256": [canonical_sha(review) for review in reviews],
            "adjudication_sha256": canonical_sha(adjudication) if adjudication is not None else None,
            "pending_case_ids": pending, "reviewed_gold": gold,
            "changed_gold_case_ids": sorted(cid for cid, ids in gold.items() if ids != sorted(binding["original_gold"][cid])),
            "independent_human_validation": bool(human and not pending),
            "identity_verification": "attested_not_authenticated", "scientific_validation": False,
            "historical_gold_changed": False,
            "publication_rule": "Changed labels require a new version and separate rescoring; preserve original totals and report both label versions."}


def holdout_eligibility(benchmark, review_result, freeze, exposure):
    """A draft, missing human labels, or an exposed set cannot acquire first-use status."""
    require(benchmark.get("evaluation_status") == "reviewed_frozen_for_first_use", "Draft holdout is blocked pending gold review and implementation freeze")
    require(benchmark.get("annotation_status") == "independently_human_reviewed_registry_relevance" and
            benchmark.get("independent_human_validation") is True,
            "Reviewed successor must replace proposed annotation metadata explicitly")
    require(review_result.get("schema") == "keum.selector-gold-review-result.v1" and
            review_result.get("status") == "completed_human_attested" and
            review_result.get("independent_human_validation") is True and not review_result.get("pending_case_ids"),
            "Two completed independent human attestations and all adjudications are required")
    require(benchmark.get("gold_review_result_sha256") == canonical_sha(review_result) and
            benchmark.get("gold_review_source_benchmark_sha256") == review_result["original_benchmark_sha256"],
            "Reviewed benchmark must bind its original draft and complete review result")
    rows = benchmark.get("cases", [])
    require(benchmark.get("registry_text_sha256_at_authoring") == review_result.get("registry_text_sha256") and
            benchmark.get("registry_policy") == "require_exact_snapshot",
            "Reviewed successor changed or unbound the reviewed registry snapshot")
    require(review_result.get("reviewed_questions_sha256") == canonical_sha(question_contract(rows)),
            "Changed question, language, or pair grouping requires a new review packet")
    require(rows and all((row.get("gold_review") or {}).get("status") in {"reviewed", "adjudicated"} for row in rows),
            "All successor cases require completed gold review metadata")
    require(len({row["id"] for row in rows}) == len(rows) and
            {row["id"]: sorted(row["relevant_ids"]) for row in rows} == review_result["reviewed_gold"],
            "Reviewed gold does not match the new benchmark version")
    require(freeze.get("schema") == "keum.rag_implementation_freeze.v1" and
            isinstance(freeze.get("implementation_files_sha256"), dict) and freeze["implementation_files_sha256"] and
            freeze.get("implementation_digest_sha256") == canonical_sha(freeze["implementation_files_sha256"]),
            "Complete implementation freeze is required")
    require((benchmark.get("pre_registration") or {}).get("implementation_digest_sha256") == freeze["implementation_digest_sha256"],
            "Holdout does not bind the frozen implementation")
    require(exposure.get("schema") == "keum.selector-holdout-exposure.v1" and
            exposure.get("benchmark_sha256") == canonical_sha(benchmark) and type(exposure.get("prior_evaluation_count")) is int and
            exposure["prior_evaluation_count"] == 0 and
            exposure.get("selector_outputs_seen") is False and exposure.get("retrieval_outputs_seen") is False,
            "First-use holdout status is blocked by missing exposure attestation or previous use")
    return {"status": "eligible_for_first_scoring_by_attestation", "benchmark_sha256": canonical_sha(benchmark),
            "review_result_sha256": canonical_sha(review_result), "implementation_digest_sha256": freeze["implementation_digest_sha256"],
            "independent_holdout": False, "authorship_blinding": "not_established_for_published_draft",
            "scientific_validation": False, "after_first_output": "exposed_regression_only"}


def _arm(report):
    return {"implementation_sha256": report["implementation_sha256"],
            "selection_policy_version": report["pipeline_policy"]["version"],
            "request_analysis_sha256": {row["id"]: row["selector_request_analysis_sha256"] for row in report["cases"]}}


def repeat_schedule(suites, repeats, order_seed):
    require(type(repeats) is int and 2 <= repeats <= 100 and repeats % 2 == 0, "Use an even repeat count between 2 and 100")
    require(type(order_seed) is int, "Order seed must be an integer")
    rng = random.Random(order_seed)
    orders = [False] * (repeats // 2) + [True] * (repeats // 2)
    rng.shuffle(orders)
    schedule = []
    for repeat, reverse in enumerate(orders, 1):
        names = sorted(suites)
        rng.shuffle(names)
        for name in names:
            for arm in (("candidate", "baseline") if reverse else ("baseline", "candidate")):
                schedule.append({"run_id": f"r{repeat:02d}-{name}-{arm}", "repeat": repeat, "suite": name, "arm": arm})
    return schedule


def ledger_template(plan):
    return {"schema": "keum.selector-repeat-ledger.v1", "plan_sha256": canonical_sha(plan),
            "attempts": [{**slot, "status": None, "started_at": None, "finished_at": None,
                          "failure_reason": None, "report": None, "log": {"path": None, "sha256": None},
                          "runtime_directory": None, "runtime_files_sha256": None, "host_fingerprint": None,
                          "model_metadata": {"path": None, "sha256": None}} for slot in plan["schedule"]]}


def make_plan(baselines, candidates, repeats=6, order_seed=20261208):
    """Bind live v10 reports and no-inference v11 preflights before any new run."""
    require(type(repeats) is int and 2 <= repeats <= 100 and repeats % 2 == 0, "Use an even repeat count between 2 and 100")
    require(type(order_seed) is int, "Order seed must be an integer")
    require(baselines and set(baselines) == set(candidates), "Baseline and candidate cohorts differ")
    suites = {}
    for name in sorted(baselines):
        require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", name) is not None, "Invalid suite name")
        before, after = baselines[name], candidates[name]
        require(before.get("schema") == after.get("schema") == "keum.rag_selection_evaluation.v1" and
                before.get("mode") == "live" and after.get("mode") in {"offline", "replay"},
                "Plan requires original live baseline and no-inference candidate preflight")
        old, new = case_index(before), case_index(after)
        require(list(old) == list(new), "Preflight case order/cohort differs")
        for field in CONTRACT_FIELDS:
            require(before.get(field) == after.get(field), "Preflight contract differs: " + field)
        gates = before["configured_gates"]
        require(isinstance(gates, dict) and set(gates) == GATES and any(v is not None for v in gates.values()), "Missing original gates")
        for value in gates.values():
            require(value is None or type(value) in {int, float} and 0 <= value <= 1, "Invalid original gate")
        for cid in old:
            require(all(old[cid][field] == new[cid][field] for field in CASE_BINDINGS), "Preflight changed question, gold, retrieval, or context: " + cid)
        identity = before.get("model_identity") or {}
        require(isinstance(identity.get("name"), str) and identity["name"] and
                re.fullmatch(r"[0-9a-f]{64}", identity.get("digest", "")) is not None, "Missing pinned model identity")
        config = {k: v for k, v in before["model_configuration"].items() if k != "selection_policy_version"}
        require(config.get("retries") == 0, "Controlled plan requires zero automatic retries")
        suites[name] = {"contract": {k: before[k] for k in CONTRACT_FIELDS},
                        "model_identity": {k: identity[k] for k in ("name", "digest")}, "model_configuration": config,
                        "cases": [{k: row[k] for k in CASE_BINDINGS} for row in before["cases"]],
                        "arms": {"baseline": _arm(before), "candidate": _arm(after)}}
    schedule = repeat_schedule(suites, repeats, order_seed)
    return {"schema": "keum.selector-repeat-plan.v1", "created_at": datetime.now(timezone.utc).isoformat(),
            "repeats": repeats, "order_seed": order_seed, "suites": suites, "schedule": schedule,
            "source_reports_sha256": {name: {"baseline": canonical_sha(baselines[name]),
                                             "candidate_preflight": canonical_sha(candidates[name])} for name in sorted(suites)},
            "runtime_image": DEFAULT_OLLAMA_IMAGE, "model_seed_control": "not_supported_by_existing_evaluator_do_not_claim_seeded_inference",
            "case_order": "unchanged_within_each_suite", "warmup": "one_identical_unscored_request_before_each_run",
            "retry_policy": "none_all_attempts_retained_no_best_of_no_replacement",
            "stopping_rule": "complete_the_registered_schedule_even_after_quality_failure",
            "analysis": "report_each_repeat_raw_and_pipeline_separately_and_paired_deltas_no_causal_claim_for_individual_edits",
            "independent_holdout": False, "scientific_validation": False}


def _case_counts(row):
    status = row["selection_status"]
    attempted = status in {"accepted", "abstained", "invalid_output", "unavailable"}
    require(status in {"accepted", "abstained", "invalid_output", "unavailable", "budget_exhausted", "not_attempted"}, "Unknown selection status")
    require(row.get("selection_attempted") is attempted, "Selection attempt flag contradicts status")
    require(not attempted or bool(row["visible_ids"]), "Model attempt with empty visible context")
    require(status != "not_attempted" or not row["visible_ids"], "Unexplained missing model attempt for visible context")
    if status in {"accepted", "abstained", "not_attempted"}:
        return counted_case(row)
    require(row["selected_ids"] == [] and row["effective_selected_ids"] == [] and
            row["end_to_end_scores"]["exact_match"] == 0.0, "Transport, format, and budget failures receive no selection credit")
    require(row["answer_status"] in {"registry_fallback", "insufficient_evidence"}, "Failure has a grounded answer status")
    completed = status == "invalid_output"
    require((completed and isinstance(row["selection_scores"], dict) and row["selection_scores"].get("exact_match") == 0.0) or
            (not completed and row["selection_scores"] is None), "Failure raw denominator or score differs")
    allowed = {"response", "invalid_response_type"} if completed else {status}
    require(row["selector_response"].get("status") in allowed, "Failure response capture disagrees with status")
    return {"raw_completed": int(completed), "raw_exact": 0, "pipeline_exact": 0,
            "positive_raw_denominator": int(completed and bool(row["expected_ids"])),
            "negative_raw_denominator": int(completed and not row["expected_ids"]),
            "correct_raw_abstention": 0, "false_raw_abstention": 0, "no_model_call": int(not attempted),
            "invalid": int(completed), "unavailable": int(status == "unavailable"),
            "budget_exhausted": int(status == "budget_exhausted"), "fallback": int(row["answer_status"] == "registry_fallback")}


def _counts(report):
    """Independent exact counts and original acceptance thresholds, including failures."""
    counts = Counter(case_count=report["case_count"])
    for row in case_index(report).values():
        counts.update(_case_counts(row))
        counts["attempted"] += bool(row["selection_attempted"])
    ratio = lambda n, d: counts[n] / counts[d] if counts[d] else None
    metrics = {"min_exact_match": ratio("raw_exact", "raw_completed"),
               "min_end_to_end_exact_match": ratio("pipeline_exact", "case_count"),
               "max_invalid_rate": ratio("invalid", "raw_completed"),
               "max_unavailable_rate": ratio("unavailable", "attempted"),
               "max_fallback_rate": ratio("fallback", "case_count"),
               "min_correct_abstention_rate": ratio("correct_raw_abstention", "negative_raw_denominator"),
               "max_false_abstention_rate": ratio("false_raw_abstention", "positive_raw_denominator")}
    failures = [key for key, threshold in report["configured_gates"].items() if threshold is not None and
                (metrics[key] is None or (metrics[key] < threshold if key.startswith("min_") else metrics[key] > threshold))]
    passed = not failures and report["status"] in {"evaluated", "partial_model_unavailable"}
    require(report.get("gates_passed") is passed, "Gate outcome differs from original thresholds and independent counts")
    return {**dict(counts), "gates_passed": passed, "failed_gate_names": failures}


def validate_run_report(report, suite, arm):
    require(report.get("schema") == "keum.rag_selection_evaluation.v1" and report.get("mode") == "live" and
            report.get("model_execution") == "configured_endpoint", "Repeat evidence requires new live reports")
    for key, value in suite["contract"].items():
        require(report.get(key) == value, "Run contract changed: " + key)
    expected = suite["arms"][arm]
    require(report.get("implementation_sha256") == expected["implementation_sha256"], "Unregistered implementation")
    require(report.get("model_configuration") == {**suite["model_configuration"],
            "selection_policy_version": expected["selection_policy_version"]}, "Unregistered model configuration")
    require({k: (report.get("model_identity") or {}).get(k) for k in ("name", "digest")} == suite["model_identity"], "Model identity drift")
    rows = case_index(report)
    require([{k: row[k] for k in CASE_BINDINGS} for row in rows.values()] == suite["cases"], "Run cohort/order/context/gold changed")
    require({cid: row["selector_request_analysis_sha256"] for cid, row in rows.items()} == expected["request_analysis_sha256"], "Unregistered selector request hints")
    return _counts(report)


def _bound(root, spec):
    require(isinstance(spec, dict) and set(spec) == {"path", "sha256"}, "Artifact requires a path and SHA256")
    path = safe_path(root, spec["path"])
    raw = path.read_bytes()
    require(sha(raw) == spec["sha256"], "Retained artifact bytes changed")
    return path


def validate_attempts(plan, ledger, root):
    require(plan.get("schema") == "keum.selector-repeat-plan.v1" and
            ledger.get("schema") == "keum.selector-repeat-ledger.v1" and
            ledger.get("plan_sha256") == canonical_sha(plan), "Ledger must bind the preregistered plan")
    attempts = ledger.get("attempts", [])
    require(plan["schedule"] == repeat_schedule(plan["suites"], plan["repeats"], plan["order_seed"]),
            "Plan schedule is not the complete registered counterbalanced design")
    require([row.get("run_id") for row in attempts] == [row["run_id"] for row in plan["schedule"]],
            "Every registered attempt, including failures, is required exactly once in order")
    results, previous_end, host = [], timestamp(plan["created_at"]), None
    for slot, attempt in zip(plan["schedule"], attempts):
        require(all(attempt.get(k) == v for k, v in slot.items()), "Attempt identity differs from schedule")
        start, end = timestamp(attempt["started_at"]), timestamp(attempt["finished_at"])
        require(previous_end <= start <= end, "Attempt timestamps violate preregistration or execution order")
        previous_end = end
        require(attempt.get("status") in {"completed", "failed"}, "Unexecuted attempt cannot count as completed")
        _bound(root, attempt["log"])
        if attempt["status"] == "failed":
            require(isinstance(attempt.get("failure_reason"), str) and attempt["failure_reason"].strip(), "Failed attempt requires a reason")
        if attempt.get("report") is None:
            require(attempt["status"] == "failed", "Completed attempt has no report")
            results.append({**slot, "status": "failed", "case_count": len(plan["suites"][slot["suite"]]["cases"]),
                            "raw_completed": 0, "raw_exact": 0, "pipeline_exact": 0, "gates_passed": False})
            continue
        runtime = audit_ollama_runtime_evidence(safe_path(root, attempt["runtime_directory"]), expected_image=plan["runtime_image"])
        require(runtime["files_sha256"] == attempt.get("runtime_files_sha256"), "Runtime evidence binding differs")
        identity = attempt.get("host_fingerprint")
        require(isinstance(identity, str) and identity.strip(), "Missing same-host attestation")
        host = host or identity
        require(identity == host, "Repeated experiment changed host")
        metadata = read(_bound(root, attempt["model_metadata"]))
        suite = plan["suites"][slot["suite"]]
        model = suite["model_identity"]
        matches = [row for row in metadata.get("models", []) if model["name"] in {row.get("name"), row.get("model")}]
        require(len(matches) == 1 and matches[0].get("digest") == model["digest"], "Observed model digest differs")
        report = read(_bound(root, attempt["report"]))
        require(start <= timestamp(report["generated_at"]) <= end, "Live report timestamp lies outside its registered attempt")
        require(report["model_identity"].get("metadata_sha256") == canonical_sha(metadata) and
                report.get("model_metadata_file_sha256") == attempt["model_metadata"]["sha256"], "Report and observed metadata differ")
        counts = validate_run_report(report, suite, slot["arm"])
        results.append({**slot, "status": attempt["status"], **counts})
    totals = {}
    for arm in ("baseline", "candidate"):
        rows = [row for row in results if row["arm"] == arm]
        totals[arm] = {key: sum(row.get(key, 0) for row in rows) for key in ("case_count", "raw_completed", "raw_exact", "pipeline_exact")}
        totals[arm].update(attempts=len(rows), failed_attempts=sum(row["status"] == "failed" for row in rows),
                           all_original_gates_passed=all(row["gates_passed"] and row["status"] == "completed" for row in rows))
    paired = []
    for repeat in range(1, plan["repeats"] + 1):
        for name in plan["suites"]:
            rows = {row["arm"]: row for row in results if row["repeat"] == repeat and row["suite"] == name}
            paired.append({"repeat": repeat, "suite": name,
                           "pipeline_exact_delta": rows["candidate"]["pipeline_exact"] - rows["baseline"]["pipeline_exact"],
                           "raw_exact_delta": rows["candidate"]["raw_exact"] - rows["baseline"]["raw_exact"],
                           "raw_denominators_equal": rows["candidate"]["raw_completed"] == rows["baseline"]["raw_completed"]})
    return {"schema": "keum.selector-repeat-audit.v1", "status": "complete_schedule_audited",
            "plan_sha256": canonical_sha(plan), "attempts": results, "totals": totals, "paired_deltas": paired,
            "new_inference_by_auditor": False, "hidden_attempts_excluded": "operator_retention_attestation_not_authenticated",
            "policy_replay_verified": False, "causal_effect_of_individual_edits": "not_established",
            "scientific_validation": False}


def _named_reports(values):
    result = {}
    for value in values:
        name, separator, path = value.partition("=")
        require(separator and name not in result, "Use unique SUITE=REPORT arguments")
        result[name] = read(Path(path))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prepare = commands.add_parser("prepare-review")
    prepare.add_argument("--benchmark", type=Path, required=True)
    prepare.add_argument("--catalog", type=Path, default=Path("data/catalog.json"))
    prepare.add_argument("--out", type=Path, required=True)
    review = commands.add_parser("validate-review")
    review.add_argument("--packet", type=Path, required=True)
    review.add_argument("--binding", type=Path, required=True)
    review.add_argument("--review", type=Path, action="append", required=True)
    review.add_argument("--adjudication", type=Path)
    review.add_argument("--out", type=Path, required=True)
    plan = commands.add_parser("plan-repeats")
    plan.add_argument("--baseline", action="append", required=True, help="SUITE=original-live-report.json")
    plan.add_argument("--candidate", action="append", required=True, help="SUITE=offline-or-replay-preflight.json")
    plan.add_argument("--repeats", type=int, default=6)
    plan.add_argument("--order-seed", type=int, default=20261208)
    plan.add_argument("--out", type=Path, required=True)
    plan.add_argument("--ledger-template", type=Path)
    audit = commands.add_parser("validate-attempts")
    audit.add_argument("--plan", type=Path, required=True)
    audit.add_argument("--ledger", type=Path, required=True)
    audit.add_argument("--root", type=Path, required=True)
    audit.add_argument("--out", type=Path, required=True)
    eligible = commands.add_parser("check-holdout")
    eligible.add_argument("--benchmark", type=Path, required=True)
    eligible.add_argument("--review-result", type=Path, required=True)
    eligible.add_argument("--freeze", type=Path, required=True)
    eligible.add_argument("--exposure", type=Path, required=True)
    eligible.add_argument("--repository", type=Path, default=Path("."))
    eligible.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "prepare-review":
        require(not args.out.exists(), "Use a new review directory; never replace an earlier packet")
        packet, binding, blank = prepare_review(read(args.benchmark), registry_records(read(args.catalog)))
        for name, value in (("reviewer-packet.json", packet), ("operator-binding.json", binding),
                            ("reviewer-a-template.json", blank), ("reviewer-b-template.json", blank)):
            write_new(args.out / name, value)
        write_new(args.out / "adjudication-template.json", {
            "schema": "keum.selector-gold-adjudication.v1", "packet_sha256": canonical_sha(packet),
            "review_sha256": [None, None], "reviewer": {**blank["reviewer"], "other_review_seen": True},
            "completed_at": None, "cases": [],
            "instructions": "After both independent reviews are locked, include every disputed/ambiguous/priority case. Bind both review hashes; a third independent adjudicator must resolve each scope and cite literal registry text."})
        result = {"status": "awaiting_two_independent_reviews", "packet_sha256": canonical_sha(packet),
                  "case_count": len(packet["cases"]), "independent_human_validation": False}
    elif args.command == "validate-review":
        result = validate_reviews(read(args.packet), read(args.binding), [read(path) for path in args.review],
                                  read(args.adjudication) if args.adjudication else None)
        write_new(args.out, result)
    elif args.command == "plan-repeats":
        result = make_plan(_named_reports(args.baseline), _named_reports(args.candidate), args.repeats, args.order_seed)
        write_new(args.out, result)
        if args.ledger_template:
            write_new(args.ledger_template, ledger_template(result))
        result = {"status": "preregistered_no_inference", "plan_sha256": canonical_sha(result), "attempt_count": len(result["schedule"])}
    elif args.command == "check-holdout":
        freeze = read(args.freeze)
        result = holdout_eligibility(read(args.benchmark), read(args.review_result), freeze, read(args.exposure))
        for name, expected in freeze["implementation_files_sha256"].items():
            require(sha(safe_path(args.repository, name).read_bytes()) == expected, "Frozen implementation bytes changed: " + name)
        write_new(args.out, result)
    else:
        result = validate_attempts(read(args.plan), read(args.ledger), args.root)
        write_new(args.out, result)
    print(json.dumps({key: value for key, value in result.items() if key not in {"reviewed_gold", "attempts", "paired_deltas"}}, ensure_ascii=False))
    return 1 if result.get("status") == "blocked_unresolved" else 0


if __name__ == "__main__":
    raise SystemExit(main())
