"""Create review-only candidates; located evidence never auto-approves a claim."""
import argparse
import json
from pathlib import Path
import sys
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from concept_engine.page_review import ROOT, validate_reviews


def candidates(graph, evidence=()):
    by_concept = {}
    for row in validate_reviews(evidence):
        by_concept.setdefault(row["concept_id"], []).append(row["id"])
    result = []
    for node in graph["nodes"]:
        if node["kind"] != "concept":
            continue
        concept_id = int(node["id"].split(":")[-1])
        result.append({"concept_id": node["id"], "subject": node["label"],
                       "predicate": None, "object": None, "scope": None,
                       "polarity": None, "source_id": None,
                       "evidence_candidate_ids": sorted(by_concept.get(concept_id, [])),
                       "raw_text": node.get("description", ""), "review_status": "pending",
                       "reason": "Requires normalized proposition and scope review; associated passages do not automatically support the registry description."})
    return result


def main():
    from concept_engine.knowledge_graph import build
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build/knowledge/claim_candidates.json")
    args = parser.parse_args()
    evidence = json.loads((ROOT / "data/page_attributions.json").read_text(encoding="utf-8"))["reviews"]
    rows = candidates(build(), evidence)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # This file is a generated suggestion set, never the canonical reviewed ledger.
    if args.output.resolve() == (ROOT / "data/knowledge_claims.json").resolve():
        raise SystemExit("Refusing to overwrite the reviewed claim ledger")
    args.output.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"candidates": len(rows), "approved": 0}))


if __name__ == "__main__":
    main()
