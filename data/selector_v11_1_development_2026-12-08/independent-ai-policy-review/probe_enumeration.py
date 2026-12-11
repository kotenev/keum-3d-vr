"""Independent read-only policy probes; every response is explicit synthetic []."""
import copy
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

RU = "Какие две словарные позиции отдельно называют проявление и деманифестацию в разделе символических циклов?"
EN = "Which two registry records individually define manifestation and demanifestation in the symbolic cycles category?"


def node(cid, label, category="Category: symbolic cycles."):
    return {"id": cid, "kind": "concept", "label": label,
            "description": category + " Term: " + label + "."}


def synthetic(query=EN, all_nodes=None, visible=None):
    if all_nodes is None:
        all_nodes = [node("concept:91001", "Manifestation"), node("concept:91002", "De-manifestation")]
    if visible is None:
        visible = all_nodes
    graph = {"nodes": all_nodes, "edges": []}
    raw_context = {"query": query, "results": [{"score": 1, "concept": row, "neighbors": []} for row in visible]}
    # For missing/duplicate guards the source scope is complete, but only the
    # requested visible window is retained after producing that metadata.
    context = graph_module.preserve_named_results(graph, raw_context, k=8)
    context["results"] = raw_context["results"]
    return context


nodes = [node("concept:91001", "Manifestation"), node("concept:91002", "De-manifestation")]
duplicates = nodes + [node("concept:91999", "Проявление")]
long_nodes = [node("concept:91003", "Manifestation Transduction Sequence"), nodes[1]]
wrong_category = [node(row["id"], row["label"], "Category: geometric patterns.") for row in nodes]
negative_category = [node(row["id"], row["label"], "Category: non-symbolic cycles.") for row in nodes]
actual = graph_module.retrieve(graph_module.build(), RU, k=8)
cases = [
    ("actual_ru_query_on_built_graph", actual, {"concept:68", "concept:69"}),
    ("en_rewording_unrelated_synthetic_ids", synthetic(), {"concept:91001", "concept:91002"}),
    ("one_requested_record_missing_from_visible_window", synthetic(all_nodes=nodes, visible=nodes[:1]), set()),
    ("alias_duplicate_outside_visible_window", synthetic(all_nodes=duplicates, visible=nodes), set()),
    ("longer_title_cannot_substitute_exact_title", synthetic(all_nodes=long_nodes), set()),
    ("de_prefix_cannot_supply_positive_name", synthetic(all_nodes=nodes[1:]), set()),
    ("unsupported_category", synthetic(all_nodes=wrong_category), set()),
    ("opposite_non_symbolic_category", synthetic(all_nodes=negative_category), set()),
    ("additional_conversion_requirement", synthetic(query=EN.rstrip("?") + " and provide a measured conversion factor?"), set()),
    ("alternative_or_is_not_two_separate_targets", synthetic(query=EN.replace("manifestation and demanifestation", "manifestation or demanifestation and accretion")), set()),
]
results = []
for name, context, expected in cases:
    effective, diagnostic = policy.apply_selection_contract(context, [])
    results.append({"name": name, "expected_ids": sorted(expected), "observed_ids": effective,
                    "passed": set(effective) == expected, "synthetic_raw_ids": [],
                    "reason": diagnostic["reason"], "subject_scope": diagnostic["contract"]["subject_scope"],
                    "query": context["query"]})
receipt = {"schema": "keum.selector-v11-1-independent-policy-probes.v1",
           "status": "passed" if all(row["passed"] for row in results) else "findings",
           "source_files_sha256": {name: hashlib.sha256((CANDIDATE / name).read_bytes()).hexdigest()
                                   for name in ("concept_engine/selection_policy.py", "concept_engine/knowledge_graph.py")},
           "probes": results, "passed": sum(row["passed"] for row in results), "total": len(results),
           "actual_graph_positive_checked": True, "new_model_inference_performed": False,
           "new_holdout_used": False, "frozen_v11_modified": False, "candidate_files_modified": False}
destination = OUT / (sys.argv[1] if len(sys.argv) > 1 else "probes-01.json")
with destination.open("x") as handle:
    json.dump(receipt, handle, ensure_ascii=False, indent=2)
    handle.write("\n")
print(json.dumps({"status": receipt["status"], "passed": receipt["passed"], "total": len(results),
                  "findings": [row for row in results if not row["passed"]]}, ensure_ascii=False))
