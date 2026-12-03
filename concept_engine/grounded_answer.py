"""Extractive answers: the model may select evidence, never invent propositions."""
import json
from knowledge_platform import synthesize, LLMUnavailable

def evidence(context):
    rows=[]
    for hit in context.get("results",[])[:5]:
        n=hit["concept"]
        desc=str(n.get("description") or "").strip()
        if desc:
            rows.append({"concept_id":n["id"],"label":n["label"],"excerpt":desc[:1200],
                         "status":"registry_description_not_independent_evidence"})
    return rows

def grounded_answer(context, selector=None):
    rows=evidence(context)
    if not rows:
        return {"answer":"No matching registry description is available.","answer_status":"insufficient_evidence","evidence":[]}
    selected=rows[:1]
    status="registry_fallback"
    reason="selector_unavailable"
    if selector is not None:
        try:
            raw=selector(context)
            obj=json.loads(raw)
            ids=obj["concept_ids"]
            if not isinstance(ids,list) or not ids or any(not isinstance(i,str) for i in ids):
                raise ValueError("Invalid selection")
            if len(set(ids))!=len(ids) or any(i not in {r["concept_id"] for r in rows} for i in ids):
                raise ValueError("Unknown or duplicate evidence")
            if set(obj)!={"concept_ids"} or rows[0]["concept_id"] not in ids:
                raise ValueError("Unsupported selection")
            selected=[r for r in rows if r["concept_id"] in ids]
            status="grounded_selection"
            reason=None
        except (LLMUnavailable,ValueError,TypeError,KeyError):
            reason="selector_invalid_or_unavailable"
    answer="\n".join(f'{r["label"]} [{r["concept_id"]}]: {r["excerpt"]}' for r in selected)
    answer+="\nRegistry descriptions are not independent scientific verification."
    return {"answer":answer,"answer_status":status,"fallback_reason":reason,"evidence":selected}

def select_evidence(context):
    return synthesize(context, selection_only=True)
