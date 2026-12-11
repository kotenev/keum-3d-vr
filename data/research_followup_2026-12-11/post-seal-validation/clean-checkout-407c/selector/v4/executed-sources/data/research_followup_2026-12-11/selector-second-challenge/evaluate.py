#!/usr/bin/env python3
"""Run the sealed second-author challenge without altering its gold.

This evaluator contains no production policy logic. Its only policy operations
are imports and calls to the named production adapters. It never uses expected
labels or rationales to construct the input sent to those adapters.
"""
from __future__ import annotations

import argparse
from collections import Counter
import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time
import traceback

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.dont_write_bytecode = True


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save_new(path, value):
    if not path.resolve().is_relative_to(HERE):
        raise ValueError("All evaluator artifacts must remain in this challenge directory")
    with path.open("x", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def inventory(paths):
    return {path: {"sha256": digest(ROOT / path), "bytes": (ROOT / path).stat().st_size}
            for path in sorted(paths)}


def loaded_project_sources():
    paths = set()
    for module in list(sys.modules.values()):
        raw = getattr(module, "__file__", None)
        if not raw:
            continue
        path = Path(raw).resolve()
        if path.suffix == ".py" and path.is_relative_to(ROOT) and not path.is_relative_to(HERE):
            paths.add(str(path.relative_to(ROOT)))
    return paths


def call_policy(adapter, context, raw):
    try:
        ids, policy = adapter(copy.deepcopy(context), list(raw))
        return {"ids": ids, "policy": policy, "error": None}
    except Exception as exc:
        return {"ids": None, "policy": None,
                "error": {"type": type(exc).__name__, "message": str(exc),
                          "traceback": traceback.format_exc()}}


def score(case, output):
    selected = set(output["ids"] or [])
    expected = set(case["expected_ids"])
    known = set(case["raw_selected_ids"])
    topology_checks = []
    policy = output["policy"] if isinstance(output["policy"], dict) else {}
    for rid, wanted in case.get("expected_topology_asserted", {}).items():
        observed = policy.get("topology_asserted")
        topology_checks.append({"id": rid, "expected": wanted,
                                "observed": observed, "selected": rid in selected,
                                "passed": rid in selected and observed is wanted})
    exact = output["error"] is None and selected == expected
    topology_pass = all(item["passed"] for item in topology_checks)
    return {"exact_ids": exact, "contract_pass": exact and topology_pass,
            "true_positives": sorted(selected & expected),
            "false_positives": sorted(selected - expected),
            "false_negatives": sorted(expected - selected),
            "true_negatives": sorted(known - selected - expected),
            "ids_outside_raw_selection": sorted(selected - known),
            "topology_checks": topology_checks,
            "topology_checks_pass": topology_pass}


def summarize(results, name):
    totals = Counter()
    by_language = {}
    by_feature = {}
    for row in results:
        scored = row["scores"][name]
        for key in ("true_positives", "false_positives", "false_negatives", "true_negatives"):
            totals[key] += len(scored[key])
        for target, key in ((by_language, row["language"]), (by_feature, row["feature"])):
            item = target.setdefault(key, {"cases": 0, "exact_ids": 0, "contract_pass": 0})
            item["cases"] += 1
            item["exact_ids"] += int(scored["exact_ids"])
            item["contract_pass"] += int(scored["contract_pass"])
    pairs = sorted({row["pair_id"] for row in results})
    return {"case_count": len(results),
            "exact_ids": sum(row["scores"][name]["exact_ids"] for row in results),
            "contract_pass": sum(row["scores"][name]["contract_pass"] for row in results),
            "pairs_with_both_languages_exact": sum(all(row["scores"][name]["exact_ids"] for row in results if row["pair_id"] == pair) for pair in pairs),
            "pairs_with_both_languages_contract_pass": sum(all(row["scores"][name]["contract_pass"] for row in results if row["pair_id"] == pair) for pair in pairs),
            "candidate_confusion": dict(totals), "by_language": by_language,
            "by_feature": by_feature,
            "failed_id_cases": [row["case_id"] for row in results if not row["scores"][name]["exact_ids"]],
            "failed_contract_cases": [row["case_id"] for row in results if not row["scores"][name]["contract_pass"]],
            "policy_exception_cases": [row["case_id"] for row in results if row["outputs"][name]["error"] is not None]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=HERE / "results.json")
    parser.add_argument("--require-pass", action="store_true", help="Exit 2 unless v3 passes every sealed case")
    parser.add_argument("--verify-seal", action="store_true", help="Only verify suite bytes and print its frozen counts")
    args = parser.parse_args(argv)
    seal = json.loads((HERE / "seal.json").read_text())
    if digest(HERE / "suite.json") != seal["suite_sha256"]:
        raise ValueError("Frozen suite digest mismatch")
    if digest(HERE / "source_hashes_before.json") != seal["source_hashes_sha256"]:
        raise ValueError("Frozen source inventory digest mismatch")
    suite = json.loads((HERE / "suite.json").read_text())
    if args.verify_seal:
        print(json.dumps({key: seal[key] for key in ("suite_sha256", "case_count", "language_pair_count", "candidate_count", "positive_candidate_count")}, indent=2))
        return 0
    if args.output.exists():
        raise FileExistsError(f"Refusing to overwrite results: {args.output}")
    frozen_inventory = json.loads((HERE / "source_hashes_before.json").read_text())
    current_inventory = inventory(frozen_inventory)
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "concept_engine"))
    from research_tools.selector_referent_matching import apply_policy as baseline
    from research_tools.selector_literal_fields import apply_policy as candidate
    from knowledge_graph import retrieve
    runtime_paths_before = loaded_project_sources()
    runtime_before = inventory(runtime_paths_before)
    changed_since_seal = {path: {"sealed": frozen_inventory[path], "pre_execution": current_inventory[path]}
                          for path in frozen_inventory if frozen_inventory[path] != current_inventory[path]}
    relevant_changes = sorted(set(changed_since_seal) & runtime_paths_before)
    if relevant_changes:
        raise ValueError(f"Executed dependency changed since seal: {relevant_changes}")
    amendment = {
        "recorded_at_utc": now(), "stage": "before any challenge policy execution",
        "original_seal_unchanged": True,
        "scope_clarification": "The original 223-file byte inventory is context. Runtime policy identity is checked for every project source module loaded by importing and executing v2, v3 and retrieve. A concurrent root-authorized bibliography task may change unrelated HTTP source files; changes outside the observed executed dependency set are reported, not silently ignored.",
        "root_authorized_concurrent_paths": ["concept_engine/bibliography_http.py", "concept_engine/discover_bibliography.py", "concept_engine/audit_online_bibliography.py"],
        "source_changes_since_seal": changed_since_seal,
        "runtime_sources_before": runtime_before,
        "runtime_source_changes_since_seal": relevant_changes,
        "evaluator_sha256": digest(Path(__file__)),
    }
    amendment_path = args.output.with_name(args.output.stem + "-pre-execution-amendment.json")
    save_new(amendment_path, amendment)
    started_at = now()
    started = time.monotonic()
    results = []
    for case in suite["cases"]:
        context = copy.deepcopy(case["context"])
        # Documented schema alias only; all semantic text and all gold stay frozen.
        for hit in context["results"]:
            hit["concept"]["label"] = hit["concept"]["name"]
        raw = list(case["raw_selected_ids"])
        v2 = call_policy(baseline, context, raw)
        v3 = call_policy(candidate, context, raw)
        graph = {"schema": "keum.knowledge_graph.v1", "nodes": [copy.deepcopy(hit["concept"]) for hit in context["results"]], "edges": []}
        try:
            retrieved = retrieve(copy.deepcopy(graph), context["query"], k=8)
            visible = [hit["concept"]["id"] for hit in retrieved["results"]]
            retrieval_error = None
            composed = call_policy(candidate, retrieved, visible)
        except Exception as exc:
            retrieved, visible = None, []
            retrieval_error = {"type": type(exc).__name__, "message": str(exc), "traceback": traceback.format_exc()}
            composed = {"ids": None, "policy": None, "error": retrieval_error}
        outputs = {"v2": v2, "v3": v3, "v3_after_synthetic_retrieval": composed}
        results.append({"case_id": case["case_id"], "pair_id": case["pair_id"],
                        "language": case["language"], "feature": case["feature"],
                        "controlled_context": context, "controlled_raw_selected_ids": raw,
                        "expected_ids": case["expected_ids"],
                        "expected_topology_asserted": case.get("expected_topology_asserted", {}),
                        "outputs": outputs,
                        "scores": {name: score(case, value) for name, value in outputs.items()},
                        "synthetic_retrieval": {"graph": graph, "context": retrieved,
                                                "retrieved_ids": visible, "error": retrieval_error,
                                                "expected_positive_evidence_in_context": set(case["expected_ids"]) <= set(visible) if case["expected_ids"] else None,
                                                "scope": "Only the supplied invented graph; not a canonical-corpus retrieval claim."}})
    runtime_paths_after = loaded_project_sources()
    runtime_after = inventory(runtime_paths_after)
    all_after = inventory(frozen_inventory)
    changes_during_execution = {path: {"before": runtime_before.get(path, frozen_inventory.get(path)), "after": runtime_after[path]}
                                for path in runtime_paths_after
                                if runtime_before.get(path, frozen_inventory.get(path)) != runtime_after[path]}
    summary = {name: summarize(results, name) for name in ("v2", "v3", "v3_after_synthetic_retrieval")}
    summary["comparison"] = {
        "v3_id_improvements_over_v2": [row["case_id"] for row in results if row["scores"]["v3"]["exact_ids"] and not row["scores"]["v2"]["exact_ids"]],
        "v3_id_regressions_from_v2": [row["case_id"] for row in results if row["scores"]["v2"]["exact_ids"] and not row["scores"]["v3"]["exact_ids"]],
        "synthetic_positive_cases": sum(bool(row["expected_ids"]) for row in results),
        "synthetic_positive_evidence_retrieved": sum(row["synthetic_retrieval"]["expected_positive_evidence_in_context"] is True for row in results),
        "executed_dependency_identity_preserved": not changes_during_execution,
        "suite_digest_preserved": digest(HERE / "suite.json") == seal["suite_sha256"],
        "strict_v3_contract_acceptance": summary["v3"]["contract_pass"] == len(results) and not changes_during_execution}
    document = {"suite_id": suite["suite_id"], "suite_sha256": seal["suite_sha256"],
                "execution_started_at_utc": started_at, "execution_finished_at_utc": now(),
                "elapsed_seconds": time.monotonic() - started,
                "execution_kind": "deterministic imported production adapters on sealed synthetic text; zero new LLM calls",
                "input_normalization": "On an independent copied concept record, label=name; see input-compatibility-amendment.json. Frozen suite bytes are unchanged.",
                "evaluator_sha256": digest(Path(__file__)),
                "pre_execution_amendment": amendment_path.name,
                "runtime_sources_before": runtime_before, "runtime_sources_after": runtime_after,
                "runtime_source_changes_during_execution": changes_during_execution,
                "all_frozen_source_hashes_after": all_after,
                "summary": summary, "cases": results}
    save_new(args.output, document)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 2 if args.require_pass and not summary["comparison"]["strict_v3_contract_acceptance"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
