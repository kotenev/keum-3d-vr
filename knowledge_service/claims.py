"""Conservative contradiction detection for explicitly normalized claims."""
from collections import defaultdict
def contradictions(claims):
    groups=defaultdict(list)
    for c in claims:
        if c.get("review_status")!="approved": continue
        if not all(c.get(k) for k in ("subject","predicate","object","scope","source_id")): continue
        if c.get("polarity") not in ("affirm","deny"): continue
        groups[tuple(c[k] for k in ("subject","predicate","object","scope"))].append(c)
    return [{"affirm":a,"deny":b,"status":"formal_opposition_requires_interpretation"} for rows in groups.values() for a in rows if a["polarity"]=="affirm" for b in rows if b["polarity"]=="deny"]
