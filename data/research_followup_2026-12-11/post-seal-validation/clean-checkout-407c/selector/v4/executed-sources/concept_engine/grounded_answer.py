"""Extractive answers: the model may select registry text, never add propositions.

Selection validity, selection relevance, and scientific verification are distinct.
An accepted selection is syntactically valid; relevance is measured by the benchmark.
"""
import json
import os
from knowledge_platform import synthesize, LLMUnavailable
from selection_policy import POLICY_VERSION, apply_selection_contract, visible_records


class InvalidSelection(ValueError):
    """A machine-readable output violates the selection contract."""


def evidence(context):
    return [{"concept_id": row["id"], "label": row["label"], "excerpt": row["description"],
             "status": "registry_description_not_independent_evidence"}
            for row in visible_records(context)]


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InvalidSelection("duplicate_json_key")
        result[key] = value
    return result


def validate_selection(raw, rows):
    """Return selected IDs, including [] for explicit abstention.

    This checks the response structure and supplied IDs, not semantic relevance.
    No result is forced into the selection merely because it was retrieved first.
    """
    if not isinstance(raw, str):
        raise InvalidSelection("invalid_response_type")
    try:
        obj = json.loads(raw, object_pairs_hook=_unique_keys)
    except (json.JSONDecodeError, RecursionError) as exc:
        raise InvalidSelection("invalid_json") from exc
    if not isinstance(obj, dict) or set(obj) != {"concept_ids"}:
        raise InvalidSelection("invalid_schema")
    ids = obj["concept_ids"]
    if not isinstance(ids, list) or any(not isinstance(i, str) for i in ids):
        raise InvalidSelection("invalid_id_list")
    if len(set(ids)) != len(ids):
        raise InvalidSelection("duplicate_concept_id")
    if any(i not in {r["concept_id"] for r in rows} for i in ids):
        raise InvalidSelection("unknown_concept_id")
    return ids


def grounded_answer(context, selector=None):
    rows = evidence(context)
    diagnostics = {"selection_attempted": False,
                   "selection_status": "not_attempted",
                   "selected_concept_ids": [], "effective_concept_ids": [],
                   "selection_policy": {"version": POLICY_VERSION, "applied": False,
                                        "changed": False, "reason": "no_valid_model_selection"}}
    if not rows:
        return {"answer": "No matching registry description is available.",
                "answer_status": "insufficient_evidence", "fallback_reason": None,
                "evidence": [], **diagnostics}
    selected = rows[:1]
    status = "registry_fallback"
    reason = "selector_not_configured"
    if selector is not None:
        diagnostics["selection_attempted"] = True
        try:
            ids = validate_selection(selector(context), rows)
            # Keep raw model decisions observable. Policy completion/refusal is
            # a pipeline operation, never silently counted as model correctness.
            diagnostics["selected_concept_ids"] = ids
            diagnostics["selection_status"] = "accepted" if ids else "abstained"
            effective, policy = apply_selection_contract(context, ids)
            diagnostics["effective_concept_ids"] = effective
            diagnostics["selection_policy"] = policy
            if not effective:
                return {"answer": "The supplied registry descriptions do not contain enough information to answer this question.",
                        "answer_status": "policy_abstention" if policy["changed"] else "insufficient_evidence",
                        "fallback_reason": None, "evidence": [], **diagnostics}
            selected = [r for cid in effective for r in rows if r["concept_id"] == cid]
            status = "policy_grounded_selection" if policy["changed"] else "grounded_selection"
            reason = None
        except LLMUnavailable:
            diagnostics["selection_status"] = "unavailable"
            reason = "selector_unavailable"
        except InvalidSelection as exc:
            diagnostics["selection_status"] = "invalid_output"
            reason = str(exc)
    answer = "\n".join(f'{r["label"]} [{r["concept_id"]}]: {r["excerpt"]}' for r in selected)
    answer += "\nRegistry descriptions are not independent scientific verification."
    return {"answer": answer, "answer_status": status, "fallback_reason": reason,
            "evidence": selected, **diagnostics}


def select_evidence(context):
    if not os.getenv("KEUM_LLM_BASE_URL") or not os.getenv("KEUM_LLM_MODEL"):
        raise LLMUnavailable("LLM endpoint and model must be configured")
    return synthesize(context, selection_only=True)
