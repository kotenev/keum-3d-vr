"""Opt-in registry selection extension and captured-response evaluation.

The frozen v10 selector, prompt, retrieval, model configuration and old reports
are left intact. This module adds narrow text-selection rules after a valid
model response, renders the original excerpts, and measures that pipeline
separately. It never uses case IDs, gold labels or retrieval scores to select.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
# The historical engine is also used directly by its existing CLI entry points.
if str(ROOT / "concept_engine") not in sys.path:
    sys.path.insert(0, str(ROOT / "concept_engine"))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evaluate_selection import (evaluate, fixture_context, replay_responses,
                                score_ids, validate_benchmark)
from grounded_answer import evidence, grounded_answer, select_evidence, validate_selection
from knowledge_graph import build, retrieve
from lexical_retrieval import terms
from selection_policy import apply_selection_contract, selection_contract, visible_records
from research_tools.keum_v22_evidence import (audit_selection_report, digest, read,
                                           require, save)

VERSION = "explicit_registry_locators.v22.1"
VALID = {"accepted", "abstained"}
_PAGE = re.compile(r"\b(?:printed\s+page|page|печатная\s+страница|страница)\s*[:№]?\s*(\d+)\b", re.I)
_NEGATIVE_PAGE = re.compile(r"\b(?:no|not|unknown|missing|нет|не|неизвест\w*|отсутств\w*)\b", re.I)
_DOI = re.compile(r"\b10\.\d{4,9}/[^\s<>\"]+", re.I)
_DOI_REQUEST = re.compile(r"\b(?:what|which|give|provide|cite|find|show|укажи|укажите|приведи|приведите|дай|дайте|найди|найдите|покажи|какой|каков)\b[^.!?\n]{0,80}\bdoi\b", re.I)
_DOI_CANCELLED = re.compile(r"\b(?:without|no|not)\s+(?:a\s+)?doi\b|\bdoi\s+(?:is\s+)?not\s+(?:needed|required)\b|\bбез\s+doi\b|\bdoi\s+не\s+(?:нужен|требуется)\b", re.I)
_PROOF_REQUEST = re.compile(r"\b(?:independent(?:ly)?|replication|proven|validated|подтвержден\w*|доказан\w*|репликац\w*|независим\w*)\b", re.I)
_RU_CLASSIFICATION = re.compile(r"\bк\s+как(?:ой|ому|им)\b[^.!?]{0,100}\b(?:области|категории|классу|группе)\b[^.!?]{0,60}\b(?:отнесен\w*|относят\w*|относит\w*|принадлеж\w*)", re.I)
_PAGE_LOCATORS = [
    re.compile(r"(?:ищу|найди|найдите)\s+(?:источниковедческ\w+\s+)?(?:карточк\w+|запис\w*)\s+(?:о|об|про)\s+(?P<topic>.+?)\s+на\s+(?:печатной\s+)?странице\s+(?P<page>\d+)[.!?]?(?:\s*какая\s+запись\s+соответствует\??)?", re.I),
    re.compile(r"(?:find|locate)\s+(?:the\s+|a\s+)?(?:source\s+|registry\s+)?(?:record|card|entry)\s+about\s+(?P<topic>.+?)\s+on\s+(?:printed\s+)?page\s+(?P<page>\d+)[.!?]?", re.I),
]
_STATUS_LOCATOR = re.compile(r"how\s+does\s+(?:the\s+)?(?:catalog|catalogue|registry)\s+qualify\s+the\s+scientific\s+status\s+of\s+(?P<topic>.+?)\??", re.I)
_STATUS_TEXT = re.compile(r"\b(?:scientific\s+(?:validity|accuracy)\s+(?:is\s+)?(?:not\s+established|unverified)|научная\s+достоверность\s+не\s+установлена)\b", re.I)
_PAIR_LOCATOR = re.compile(r"(?:find|locate|show)\s+both\s+(?P<scope>[\w -]+)\s+records:\s*one\s+(?:linking|about)\s+(?P<left>.+?),\s*and\s+one\s+(?:linking|about)\s+(?P<right>.+?)\.\s*(?:which|what)\s+printed\s+page\s+is\s+cited\s+for\s+each\??", re.I)


def label_terms(text):
    """Use explicit bilingual lexical aliases; never fuzzy cross-script ranking."""
    text = re.sub(r"[’']s\b", "", text, flags=re.I)
    # The frozen search stemmer strips -ие before -е but only -и from -ии,
    # leaving Russian -ение nouns with unequal search stems. Normalize their
    # regular oblique endings before applying its existing bilingual aliases.
    text = re.sub(r"\b([а-яё]{4,})ени(?:и|я|ю|ем|ями|ям|ях)\b", r"\1ение", text, flags=re.I)
    return set(terms(text))


def page_statements(description):
    """Return literal page spans, excluding a negated/unknown page sentence."""
    result = []
    for sentence in re.split(r"(?<=[.!?;])\s+|\n", description):
        if _NEGATIVE_PAGE.search(sentence):
            continue
        for match in _PAGE.finditer(sentence):
            result.append({"page": match.group(1), "excerpt": match.group(0)})
    return result


def locator(context):
    """Recognize a small grammar of record locators, not open-ended semantics.

    Every descriptor term must occur in the visible label through inspectable
    lexical normalization. A complete unique conjunction is required; matching
    one word, a score margin, or being the first retrieved hit never suffices.
    An unrecognized grammar returns None and leaves v10 in charge.
    """
    query = context.get("query", "").strip()
    rows = visible_records(context)
    for pattern in _PAGE_LOCATORS:
        match = pattern.fullmatch(query)
        if match:
            requested = label_terms(match["topic"])
            if len(requested) < 2:
                return None
            matches = [r for r in rows if requested <= label_terms(r["label"])
                       and any(p["page"] == match["page"] for p in page_statements(r["description"]))]
            return {"kind": "unique_conjunctive_page_locator", "ids": [r["id"] for r in matches] if len(matches) == 1 else [],
                    "unique": len(matches) == 1, "topic_terms": sorted(requested),
                    "printed_page": match["page"], "candidate_ids": [r["id"] for r in matches]}
    match = _STATUS_LOCATOR.fullmatch(query)
    if match:
        requested = label_terms(match["topic"])
        if len(requested) < 2:
            return None
        matches = [r for r in rows if requested <= label_terms(r["label"])
                   and _STATUS_TEXT.search(r["description"])]
        return {"kind": "unique_literal_scientific_status_locator", "ids": [r["id"] for r in matches] if len(matches) == 1 else [],
                "unique": len(matches) == 1, "topic_terms": sorted(requested),
                "candidate_ids": [r["id"] for r in matches],
                "scientific_validity_assessed": False}
    match = _PAIR_LOCATOR.fullmatch(query)
    if match:
        common = label_terms(match["scope"])
        clauses = [label_terms(match[part]) | common for part in ("left", "right")]
        if not common or any(len(clause - common) < 2 for clause in clauses):
            return None
        matches = [[r["id"] for r in rows if clause <= label_terms(r["label"])
                    and page_statements(r["description"])] for clause in clauses]
        unique = all(len(ids) == 1 for ids in matches) and matches[0] != matches[1]
        return {"kind": "two_unique_conjunctive_page_locators", "ids": [ids[0] for ids in matches] if unique else [],
                "unique": unique, "clauses": [sorted(c) for c in clauses], "candidate_ids_per_clause": matches}
    return None


def apply_policy(context, raw_ids):
    """Extend v10 only after schema validation; keep each raw decision intact."""
    validate_selection(json.dumps({"concept_ids": raw_ids}), evidence(context))
    effective, baseline_policy = apply_selection_contract(context, raw_ids)
    contract = baseline_policy["contract"]
    query = context.get("query", "")
    rows = visible_records(context)
    changed_from_baseline = None
    details = None
    # A DOI in graph neighbors is not a DOI in the supplied answer evidence.
    # Presence is only a necessary cue, never a claim that replication occurred.
    if _DOI_REQUEST.search(query) and not _DOI_CANCELLED.search(query):
        scope = set(contract["required_named_ids"] or effective or [r["id"] for r in rows])
        if not any(r["id"] in scope and _DOI.search(r["description"]) for r in rows):
            effective, changed_from_baseline = [], "missing_literal_requested_doi"
            details = {"scope_ids": sorted(scope), "doi_identity_or_replication_verified": False}
    elif (contract["required_named_ids"] and not contract["requested_fields"]
          and not _PROOF_REQUEST.search(query)
          and (contract["descriptive_goal"] == "registry_classification" or _RU_CLASSIFICATION.search(query))):
        if contract["ambiguous_names"]:
            effective, changed_from_baseline = [], "ambiguous_classification_subject"
        elif contract["missing_visible_named_ids"]:
            effective, changed_from_baseline = [], "incomplete_classification_subject_context"
        else:
            effective = list(contract["required_named_ids"])
            changed_from_baseline = "exact_named_registry_classification_subjects"
        details = {"answer_scope": "existing_description_of_named_subjects",
                   "new_category_or_scientific_claim_inferred": False}
    elif not baseline_policy["changed"] and contract["intent"] == "other":
        found = locator(context)
        if found is not None:
            effective = found["ids"]
            changed_from_baseline = found["kind"] if found["unique"] else "locator_not_unique_or_unsupported"
            details = found
    return effective, {"version": VERSION, "applied": True,
                       "changed": set(effective) != set(raw_ids),
                       "changed_from_baseline": set(effective) != set(baseline_policy["effective_ids"]),
                       "reason": changed_from_baseline,
                       "details": details, "baseline_policy": baseline_policy,
                       "model_selected_ids": list(raw_ids), "effective_ids": effective,
                       "scientific_validation": False}


def render(context, raw_ids):
    ids, policy = apply_policy(context, raw_ids)
    by_id = {r["concept_id"]: r for r in evidence(context)}
    rows = [by_id[cid] for cid in ids]
    text = "\n".join(f'{r["label"]} [{r["concept_id"]}]: {r["excerpt"]}' for r in rows)
    if rows:
        text += "\nRegistry descriptions are not independent scientific verification."
    else:
        text = "The supplied registry descriptions do not contain enough information to answer this question."
    return {"answer": text, "evidence": rows, "effective_concept_ids": ids, "selection_policy": policy,
            "answer_status": "policy_grounded_selection" if rows else "insufficient_evidence"}


def answer(context, selector=None):
    """Drop-in answer adapter using the same actual endpoint and bounded text."""
    original = grounded_answer(context, selector)
    if original["selection_status"] not in VALID:
        return {**original, "extension_applied": False, "extension_version": VERSION}
    return {**original, **render(context, original["selected_concept_ids"]),
            "extension_applied": True, "extension_version": VERSION}


def evaluate_captured(graph, benchmark, report, *, new_model_inference=False):
    """Evaluate retained outputs or a just-completed live baseline run.

    Reuse the frozen evaluator's context/gold/source bindings and recount its
    scores. This extension cannot retroactively change raw LLM correctness.
    """
    require(type(new_model_inference) is bool, "new_model_inference must be boolean")
    if new_model_inference:
        require(report.get("mode") == "live", "new inference requires a live report")
    validate_benchmark(benchmark, graph)
    baseline = audit_selection_report(report, benchmark)
    replay_responses(report, graph, benchmark, report["retrieval_mode"], report["k"])
    cases = {case["id"]: case for case in benchmark["cases"]}
    audited = {row["id"]: row for row in baseline["cases"]}
    rows = []
    for original in report["cases"]:
        cid = original["id"]
        case = cases[cid]
        context = fixture_context(graph, case) if report["retrieval_mode"] == "fixture" else retrieve(graph, case["query"], report["k"])
        valid = original["selection_status"] in VALID
        if valid:
            result = render(context, original["selected_ids"])
            require(result["selection_policy"]["baseline_policy"]["effective_ids"] == original["effective_selected_ids"],
                    "frozen baseline policy differs from captured report: " + cid)
            ids = result["effective_concept_ids"]
            score = score_ids(ids, original["expected_ids"])
        else:
            ids, score, result = original["effective_selected_ids"], original["end_to_end_scores"], None
        baseline_correct = audited[cid]["pipeline_correct"]
        candidate_correct = bool(score["exact_match"])
        rows.append({"id": cid, "query": case["query"], "expected_ids": case["relevant_ids"],
                     "selector_response": original["selector_response"], "selection_status": original["selection_status"],
                     "selector_context_sha256": original["selector_context_sha256"],
                     "raw_selected_ids": original["selected_ids"], "raw_correct": audited[cid]["raw_correct"],
                     "baseline_effective_ids": original["effective_selected_ids"],
                     "candidate_effective_ids": ids, "baseline_correct": baseline_correct,
                     "candidate_correct": candidate_correct,
                     "transition": "improved" if candidate_correct and not baseline_correct else "regressed" if baseline_correct and not candidate_correct else "unchanged",
                     "candidate_scores": score, "candidate_answer": result})
    result = {"schema": "keum.v22-selector-evaluation.v1", "policy_version": VERSION,
              "mode": "live_with_candidate_policy" if new_model_inference else "captured_response_policy_replay",
              "source_report_sha256": digest(report), "benchmark_sha256": digest(benchmark),
              "registry_text_sha256": report["registry_text_sha256"],
              "model_identity": report.get("model_identity"),
              "model_configuration": report.get("model_configuration"),
              "retrieval_configuration": report.get("retrieval_configuration"),
              "context_configuration": report.get("context_configuration"),
              "original_implementation_sha256": report.get("implementation_sha256"),
              "extension_implementation_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "source_gates_passed": report.get("gates_passed"),
              "original_raw_gates_changed": False,
              "case_count": len(rows), "raw_evaluated_count": baseline["raw_evaluated_count"],
              "raw_exact_count": baseline["raw_exact_count"],
              "baseline_pipeline_exact_count": baseline["pipeline_exact_count"],
              "candidate_pipeline_exact_count": sum(r["candidate_correct"] for r in rows),
              "improved_case_ids": [r["id"] for r in rows if r["transition"] == "improved"],
              "regressed_case_ids": [r["id"] for r in rows if r["transition"] == "regressed"],
              "wrong_candidate_case_ids": [r["id"] for r in rows if not r["candidate_correct"]],
              "rule_counts": dict(Counter(r["candidate_answer"]["selection_policy"]["reason"]
                                          for r in rows if r["candidate_answer"] and r["candidate_answer"]["selection_policy"]["reason"])),
              "cases": rows, "new_model_inference": new_model_inference,
              "new_model_calls": sum(r["model_attempted"] for r in baseline["cases"]) if new_model_inference else 0,
              "independent_human_validation": False,
              "exposed_regression_not_new_blinded_holdout": True,
              "historical_artifacts_modified": False, "gold_annotations_modified": False}
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    replay = sub.add_parser("replay")
    replay.add_argument("--report", type=Path, required=True)
    live = sub.add_parser("live")
    live.add_argument("--timeout", type=float, default=1800)
    live.add_argument("--request-timeout", type=float, default=60)
    live.add_argument("--model-metadata", type=Path, required=True,
                      help="Captured endpoint metadata with model name and digest")
    live.add_argument("--retrieval", choices=("lexical", "fixture"), default="lexical")
    for child in (replay, live):
        child.add_argument("--benchmark", type=Path, required=True)
    query = sub.add_parser("query")
    query.add_argument("--query", required=True)
    query.add_argument("--response", help="Recorded JSON response; omit to call configured KEUM endpoint")
    for child in (replay, live, query):
        child.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        require(not args.output.exists(), "output already exists; preserve the previous evidence")
        graph = build()
        if args.action == "query":
            context = retrieve(graph, args.query, 8)
            result = answer(context, (lambda _context: args.response) if args.response is not None else select_evidence)
            result.update(schema="keum.v22-selector-answer.v1", query=args.query,
                          response_source="supplied_response" if args.response is not None else "configured_endpoint",
                          model_endpoint_requested=args.response is None and result["selection_attempted"],
                          new_model_inference=args.response is None and result["selection_status"] in VALID | {"invalid_output"},
                          independent_human_validation=False)
        else:
            benchmark = read(args.benchmark)
            report = read(args.report) if args.action == "replay" else evaluate(
                graph, benchmark, mode="live", retrieval=args.retrieval,
                timeout=args.timeout, request_timeout=args.request_timeout,
                model_metadata=read(args.model_metadata))
            result = evaluate_captured(graph, benchmark, report, new_model_inference=args.action == "live")
            # Keep raw output and model provenance in the actual live deliverable.
            if args.action == "live":
                result["original_live_report"] = report
        result["generated_at"] = datetime.now(timezone.utc).isoformat()
        result["report_sha256"] = digest(result)
        save(args.output, result)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        print("Selector evaluation rejected: " + str(exc), file=sys.stderr)
        return 2
    print(json.dumps({"status": "completed", "output": str(args.output),
                      "new_model_inference": result.get("new_model_inference", False)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
