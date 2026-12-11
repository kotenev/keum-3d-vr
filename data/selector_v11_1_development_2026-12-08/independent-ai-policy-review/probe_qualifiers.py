"""Finite independent qualifier probes; synthetic raw abstention, no inference."""
import hashlib
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[4]
OUT = Path(__file__).resolve().parent
CANDIDATE = ROOT / "build/selector-v11-publication/candidate-v11-1"
sys.path.insert(0, str(CANDIDATE / "concept_engine"))
import knowledge_graph as graph_module
import selection_policy as policy

EN = "Which two registry records individually define manifestation and demanifestation in the symbolic cycles category?"
FILES = ("concept_engine/selection_policy.py", "concept_engine/knowledge_graph.py")


def hashes():
    return {name: hashlib.sha256((CANDIDATE / name).read_bytes()).hexdigest() for name in FILES}


def rows(category="Category: symbolic cycles."):
    return [{"id": cid, "kind": "concept", "label": label,
             "description": category + " Term: " + label + "."}
            for cid, label in (("probe:a", "Manifestation"), ("probe:b", "De-manifestation"))]


def context(query=EN, records=None):
    records = rows() if records is None else records
    return graph_module.preserve_named_results(
        {"nodes": records, "edges": []},
        {"query": query, "results": [{"concept": row} for row in records]}, k=8)


one_wrong = rows()
one_wrong[1]["description"] = "Category: geometric patterns. Term: De-manifestation."
same_id = rows()
same_id[1]["id"] = same_id[0]["id"]
wrong_term = rows()
wrong_term[0]["description"] = "Category: symbolic cycles. Term: Accretion."
checks = [
    ("whole_query_additional_unverified_qualifier", context(query=EN.replace("symbolic cycles category", "symbolic cycles with verified experimental evidence category")), []),
    ("whole_query_negative_subject_prefix", context(query=EN.replace("define manifestation", "define non-manifestation")), []),
    ("whole_query_extra_sentence", context(query=EN + " Also give the measured frequency."), []),
    ("each_target_has_own_category_binding", context(records=one_wrong), []),
    ("category_head_cannot_be_a_nested_reference", context(records=rows("Classification: historical models of symbolic cycles.")), []),
    ("one_id_cannot_supply_two_entries", context(records=same_id), []),
    ("own_term_marker_must_match", context(records=wrong_term), []),
    ("category_limited_to_different_entry", context(records=rows("Category: symbolic cycles limited to Accretion.")), []),
    ("future_reclassification_is_not_current_membership", context(records=rows("Category: symbolic cycles after future reclassification.")), []),
    ("explicit_non_symbolic_category_preserves_requested_prefix", context(query=EN.replace("symbolic cycles", "non-symbolic cycles"), records=rows("Category: non-symbolic cycles.")), ["probe:a", "probe:b"]),
]
before = hashes()
results = []
for name, ctx, expected in checks:
    observed, diagnostic = policy.apply_selection_contract(ctx, [])
    results.append({"name": name, "query": ctx["query"], "visible_records": [row["concept"] for row in ctx["results"]],
                    "synthetic_raw_ids": [], "expected_ids": expected, "observed_ids": observed,
                    "passed": set(expected) == set(observed), "reason": diagnostic["reason"],
                    "subject_scope": diagnostic["contract"]["subject_scope"]})
after = hashes()
assert before == after, "Candidate source changed during independent probes"
receipt = {"schema": "keum.selector-v11-1-independent-qualifier-probes.v1",
           "status": "passed" if all(row["passed"] for row in results) else "findings",
           "source_files_sha256": after, "probes": results,
           "passed": sum(row["passed"] for row in results), "total": len(results),
           "new_model_inference_performed": False, "new_holdout_used": False,
           "frozen_v11_modified": False, "candidate_files_modified": False}
destination = OUT / (sys.argv[1] if len(sys.argv) > 1 else "qualifiers-01.json")
with destination.open("x") as handle:
    json.dump(receipt, handle, ensure_ascii=False, indent=2)
    handle.write("\n")
print(json.dumps({"status": receipt["status"], "passed": receipt["passed"], "total": len(results),
                  "findings": [row["name"] for row in results if not row["passed"]]}))
