"""Conservative opposition checks for separately approved, sourced propositions."""
from collections import defaultdict
from concept_engine.page_review import validate_reviews, _text, _timestamp


def _eligible(claim, evidence):
    fields = ("id", "subject", "predicate", "object", "scope", "source_id", "reviewer")
    if not all(_text(claim.get(k)) for k in fields):
        raise ValueError("Approved claim lacks a normalized proposition or reviewer")
    if type(claim.get("concept_id")) is not int:
        raise ValueError("Claim concept_id must be an integer")
    if claim.get("polarity") not in ("affirm", "deny"):
        raise ValueError("Claim polarity must be affirm or deny")
    if claim.get("claim_kind") not in ("source_statement", "scientific_assertion"):
        raise ValueError("Claim kind must distinguish attribution from scientific assertion")
    _timestamp(claim.get("reviewed_at"))
    ids = claim.get("evidence_ids")
    if not isinstance(ids, list) or not ids or not all(_text(i) for i in ids) or len(ids) != len(set(ids)):
        raise ValueError("Approved claim needs distinct evidence IDs")
    for eid in ids:
        row = evidence.get(eid)
        if row is None:
            raise ValueError("Claim evidence is missing or has not passed passage validation")
        if row["reference_id"] != claim["source_id"] or row["concept_id"] != claim["concept_id"]:
            raise ValueError("Claim and passage refer to different source/concept pairs")
        if claim["claim_kind"] == "scientific_assertion":
            if row["relation"] not in ("supports_claim", "contradicts_claim"):
                raise ValueError("Comparison or author attribution is not scientific support")
            appraisal = claim.get("scientific_appraisal")
            if not isinstance(appraisal, dict) or not all(_text(appraisal.get(k)) for k in ("method", "scope", "limitations", "reviewer")):
                raise ValueError("Scientific assertion lacks separate appraisal")
            _timestamp(appraisal.get("reviewed_at"))
    return claim


def _oppositions(claims):
    groups = defaultdict(list)
    for claim in claims:
        key = tuple(claim[k] for k in ("subject", "predicate", "object", "scope", "claim_kind"))
        groups[key].append(claim)
    return [{"affirm": a, "deny": b, "status": "formal_opposition_requires_interpretation"}
            for rows in groups.values()
            for a in rows if a["polarity"] == "affirm"
            for b in rows if b["polarity"] == "deny"]


def audit_claims(claims, evidence=(), catalog=None, refs=None):
    """Return eligible claims, rejected approvals and scoped formal oppositions.

    Callers should supply catalog and references to enforce repository integrity.
    No evidence is trusted merely because a claim says review_status=approved.
    Pending candidates remain pending even when they cite a located passage.
    """
    verified = validate_reviews(evidence, catalog, refs)
    lookup = {row["id"]: row for row in verified}
    accepted, invalid, seen = [], [], set()
    declared = 0
    for claim in claims:
        cid = claim.get("id")
        if not _text(cid) or cid in seen:
            invalid.append({"id": cid, "reason": "Missing or duplicate claim ID"})
            continue
        seen.add(cid)
        if claim.get("review_status") != "approved":
            continue
        declared += 1
        try:
            accepted.append(_eligible(claim, lookup))
        except ValueError as exc:
            invalid.append({"id": cid, "reason": str(exc)})
    return {"total_claims": len(claims),
            "pending_claims": sum(c.get("review_status") == "pending" for c in claims),
            "declared_approved_claims": declared,
            "approved_claims": len(accepted),
            "invalid_claims": invalid,
            "conflicts": _oppositions(accepted),
            "policy": "Formal opposition compares identical explicit scopes and claim kinds; absence of opposition does not establish consistency or truth."}


def contradictions(claims, evidence=(), catalog=None, refs=None):
    return audit_claims(claims, evidence, catalog, refs)["conflicts"]
