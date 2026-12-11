"""Execute a previously sealed synthetic contract challenge without an LLM.

This is a deterministic policy experiment on new authored text. Supplied raw
selections are explicit test inputs, not recorded or newly generated model
responses. A digest is useful for detecting changes, not for proving author
independence or trusted timing. Negative contract outcomes remain negative.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DIR = ROOT / "data/research_followup_2026-12-11/selector"


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def save_new(path, document):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as handle:
        json.dump(document, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")


def load_sealed(challenge_path, seal_path, root=ROOT):
    challenge_path, seal_path, root = Path(challenge_path), Path(seal_path), Path(root)
    seal = read(seal_path)
    if seal.get("schema") != "keum.synthetic-selector-challenge-seal.v1":
        raise ValueError("unsupported seal schema")
    if sha256(challenge_path) != seal.get("challenge_sha256"):
        raise ValueError("challenge bytes differ from the preregistered digest")
    if challenge_path.resolve() != (root / seal["challenge_path"]).resolve():
        raise ValueError("challenge path differs from the seal")
    if seal.get("execution_started") is not False:
        raise ValueError("seal did not precede execution")
    for source, expected in seal["implementation"].items():
        if sha256(root / source) != expected:
            raise ValueError(f"sealed implementation changed: {source}")
    suite = read(challenge_path)
    validate_suite(suite)
    if seal["cases"] != len(suite["cases"]):
        raise ValueError("sealed case count differs")
    if seal["translation_pairs"] != len({row["pair_id"] for row in suite["cases"]}):
        raise ValueError("sealed pair count differs")
    return suite, seal


def validate_suite(suite):
    if suite.get("schema") != "keum.synthetic-selector-contract-challenge.v1":
        raise ValueError("unsupported challenge schema")
    cases = suite.get("cases", [])
    if not cases or len({row["id"] for row in cases}) != len(cases):
        raise ValueError("missing cases or duplicate case IDs")
    pairs = {}
    for row in cases:
        if not isinstance(row["query"], str) or not row["query"].strip():
            raise ValueError("empty query")
        ids = [record["id"] for record in row["records"]]
        if len(set(ids)) != len(ids) or not ids:
            raise ValueError("duplicate or missing record IDs")
        if any(not isinstance(record.get("description"), str) or not record["description"].strip()
               for record in row["records"]):
            raise ValueError("missing literal description")
        for field in ("raw_selected_ids", "expected_ids"):
            if len(set(row[field])) != len(row[field]) or not set(row[field]) <= set(ids):
                raise ValueError(f"invalid {field}")
        pairs.setdefault(row["pair_id"], []).append(row["language"])
    if any(sorted(languages) != ["en", "ru"] for languages in pairs.values()):
        raise ValueError("each translation pair must contain exactly ru and en")
    if suite["scope"]["new_model_inference"] is not False:
        raise ValueError("this runner performs no model inference")
    return True


def case_context(row):
    # Deliberately excludes labels, rationale, expected IDs, and evaluation IDs.
    return {"query": row["query"],
            "results": [{"concept": {**record, "kind": "concept"}, "neighbors": []}
                        for record in row["records"]]}


def evaluate(suite, baseline, candidate, retrieve):
    results = []
    for row in suite["cases"]:
        context = case_context(row)
        raw = list(row["raw_selected_ids"])
        # Both call real code on the same fresh synthetic text and controlled
        # input; neither operation sees expected IDs or rationale.
        baseline_ids, baseline_policy = baseline(context, list(raw))
        candidate_ids, candidate_policy = candidate(context, list(raw))
        graph = {"schema": "keum.knowledge_graph.v1",
                 "nodes": [{**record, "kind": "concept"} for record in row["records"]],
                 "edges": []}
        retrieved = retrieve(graph, row["query"], k=8)
        visible_ids = [hit["concept"]["id"] for hit in retrieved["results"]]
        expected = set(row["expected_ids"])
        qualified_ok = (not row.get("expected_qualified_match") or
                        (candidate_policy.get("selection_evidence_kind") == "depiction_referent"
                         and candidate_policy.get("topology_asserted") is False))
        results.append({"id": row["id"], "pair_id": row["pair_id"],
                        "language": row["language"], "facet": row["facet"],
                        "query": row["query"], "context": context,
                        "controlled_raw_selection": {"concept_ids": raw},
                        "expected_ids": row["expected_ids"],
                        "baseline_ids": baseline_ids, "candidate_ids": candidate_ids,
                        "baseline_policy": baseline_policy, "candidate_policy": candidate_policy,
                        "baseline_exact": set(baseline_ids) == expected,
                        "candidate_exact": set(candidate_ids) == expected,
                        "qualified_match_contract_met": qualified_ok,
                        "candidate_pass": set(candidate_ids) == expected and qualified_ok,
                        "synthetic_retrieval": {
                            "context": retrieved, "retrieved_ids": visible_ids,
                            "expected_positive_evidence_in_context": expected <= set(visible_ids) if expected else None,
                            "scope": "small supplied synthetic graph only; no canonical-corpus retrieval claim"},
                        "rationale": row["rationale"]})
    return results


def summarize(results):
    baseline = sum(row["baseline_exact"] for row in results)
    candidate = sum(row["candidate_exact"] for row in results)
    passed = sum(row["candidate_pass"] for row in results)
    pairs = {row["pair_id"] for row in results}
    failed_pairs = {row["pair_id"] for row in results if not row["candidate_pass"]}
    positives = [row for row in results if row["expected_ids"]]
    return {
        "case_count": len(results), "translation_pair_count": len(pairs),
        "baseline_exact": baseline, "candidate_exact": candidate,
        "candidate_contract_pass": passed,
        "pairs_with_both_languages_passing": len(pairs - failed_pairs),
        "contract_acceptance": passed == len(results),
        "improvements": [row["id"] for row in results if row["candidate_exact"] and not row["baseline_exact"]],
        "regressions": [row["id"] for row in results if row["baseline_exact"] and not row["candidate_exact"]],
        "failed_cases": [row["id"] for row in results if not row["candidate_pass"]],
        "failed_facets": dict(Counter(row["facet"] for row in results if not row["candidate_pass"])),
        "synthetic_positive_retrieval_cases": len(positives),
        "synthetic_positive_evidence_retrieved": sum(row["synthetic_retrieval"]["expected_positive_evidence_in_context"] for row in positives),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--challenge", type=Path, default=DEFAULT_DIR / "challenge-sealed.json")
    parser.add_argument("--seal", type=Path, default=DEFAULT_DIR / "seal.json")
    parser.add_argument("--output", type=Path, default=DEFAULT_DIR / "baseline-evaluation.json")
    parser.add_argument("--registration", type=Path, default=DEFAULT_DIR / "execution-registration.json")
    parser.add_argument("--require-all", action="store_true", help="Return nonzero if any semantic contract case fails")
    args = parser.parse_args(argv)
    if args.output.exists() or args.registration.exists():
        raise FileExistsError("retained outputs are never overwritten; select new output and registration paths")
    suite, seal = load_sealed(args.challenge, args.seal)
    implementation = dict(seal["implementation"])
    for path in ("concept_engine/knowledge_graph.py", "concept_engine/lexical_retrieval.py",
                 "scripts/selector_independent_challenge.py"):
        implementation[path] = sha256(ROOT / path)
    registration = {"schema": "keum.synthetic-selector-execution-registration.v1",
                    "registered_at": datetime.now(timezone.utc).isoformat(),
                    "challenge_sha256": sha256(args.challenge), "seal_sha256": sha256(args.seal),
                    "implementation": implementation, "command_argv": sys.argv,
                    "execution_started": False, "new_model_inference": False}
    save_new(args.registration, registration)
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    if str(ROOT / "concept_engine") not in sys.path:
        sys.path.insert(0, str(ROOT / "concept_engine"))
    from selection_policy import apply_selection_contract
    from research_tools.selector_referent_matching import apply_policy
    from knowledge_graph import retrieve
    results = evaluate(suite, apply_selection_contract, apply_policy, retrieve)
    for path, digest in implementation.items():
        if sha256(ROOT / path) != digest:
            raise ValueError(f"source changed during execution: {path}")
    report = {"schema": "keum.synthetic-selector-contract-evaluation.v1",
              "completed_at": datetime.now(timezone.utc).isoformat(),
              "execution_completed": True,
              "challenge_sha256": registration["challenge_sha256"],
              "seal_sha256": registration["seal_sha256"],
              "registration_sha256": sha256(args.registration),
              "implementation": implementation,
              "scope": {**suite["scope"], "supplementary_synthetic_retrieval_evaluated": True,
                        "historical_answers_replayed": False,
                        "independent_human_validation": False,
                        "production_policy_promoted": False,
                        "limitations": ["AI-proposed labels need independent review.",
                                        "The author saw historical examples in contract documentation.",
                                        "Translation partners and controlled selections are not independent LLM observations.",
                                        "After this first evaluation, this suite is exposed development data."]},
              "summary": summarize(results), "results": results}
    save_new(args.output, report)
    print(json.dumps({"output": str(args.output), **report["summary"]}, ensure_ascii=False))
    return int(args.require_all and not report["summary"]["contract_acceptance"])


if __name__ == "__main__":
    raise SystemExit(main())
