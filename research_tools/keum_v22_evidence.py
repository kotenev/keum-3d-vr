"""Auditable frozen regression and bibliography triage; never approves evidence."""
from collections import Counter
import math

BASELINE_FAILURES=frozenset(("isolated-ai-20261204-028","isolated-20261206-002",
"isolated-20261206-019","isolated-20261206-021","isolated-20261206-027",
"isolated-20261206-034","isolated-20261206-039","n29"))

def regression_report(expected, actual):
    """Mappings case ID -> canonical selected ID; missing and extra cases fail."""
    missing=sorted(expected.keys()-actual.keys())
    extra=sorted(actual.keys()-expected.keys())
    wrong=sorted(k for k in expected.keys() & actual.keys() if expected[k]!=actual[k])
    failures=set(missing+wrong)
    return dict(missing=missing,extra=extra,wrong=wrong,
                historical_failures_remaining=sorted(failures & BASELINE_FAILURES),
                historical_cases_absent=sorted(BASELINE_FAILURES-expected.keys()),
                passed=bool(expected) and not (missing or extra or wrong),
                independent_validation=False)

def metadata_conflicts(records):
    """Exact source identifier + field conflicts; do not merge on title similarity."""
    groups={}
    for record in records:
        source=record["source_id"]
        field=record["field"]
        value=record["value"]
        if not all(isinstance(v,str) and v.strip() for v in (source,field,value)):
            raise ValueError("nonempty strings required")
        groups.setdefault((source,field),set()).add(value.strip())
    return [{"source_id":s,"field":f,"values":sorted(v),"status":"needs_review"}
            for (s,f),v in sorted(groups.items()) if len(v)>1]
