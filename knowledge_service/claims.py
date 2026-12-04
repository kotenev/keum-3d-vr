"""Conservative opposition checks for separately approved, sourced propositions.

Attribution to source A and attribution to source B can disagree without making
either attribution self-contradictory. This module keeps those cases separate.
It checks explicit propositions; it does not infer a proposition from prose.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from concept_engine.page_review import validate_reviews, _text, _timestamp

ROOT = Path(__file__).resolve().parents[1]
STATUSES = {"pending", "approved", "rejected"}


def _eligible(claim, evidence):
    fields = ("id", "subject", "predicate", "object", "scope", "source_id", "reviewer")
    if not all(_text(claim.get(k)) for k in fields):
        raise ValueError("Approved claim lacks a normalized proposition or reviewer")
    if any(claim[k] != claim[k].strip() for k in fields):
        raise ValueError("Normalized proposition fields cannot contain surrounding whitespace")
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
            if appraisal["scope"] != claim["scope"]:
                raise ValueError("Scientific assertion scope differs from its separate appraisal")
            _timestamp(appraisal.get("reviewed_at"))
    return claim


def _oppositions(claims):
    groups = defaultdict(list)
    for claim in claims:
        key = tuple(claim[k] for k in ("subject", "predicate", "object", "scope", "claim_kind"))
        groups[key].append(claim)
    conflicts, disagreements = [], []
    for rows in groups.values():
        for a in rows:
            if a["polarity"] != "affirm":
                continue
            for b in rows:
                if b["polarity"] != "deny":
                    continue
                different_attributions = (a["claim_kind"] == "source_statement"
                                          and a["source_id"] != b["source_id"])
                kind = ("different_source_attributions" if different_attributions else
                        "same_source_attribution_opposition" if a["claim_kind"] == "source_statement"
                        else "scientific_assertion_opposition")
                # Bind the ID to the actual propositions and sources, not to
                # list order, runtime timestamps or mutable evidence IDs alone.
                identity = {"kind": kind, "claims": [
                    {k: c[k] for k in ("id", "subject", "predicate", "object", "scope",
                                       "claim_kind", "source_id", "polarity")}
                    for c in (a, b)]}
                digest = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False,
                                                   separators=(",", ":")).encode()).hexdigest()
                finding = {"id": "CLAIM-OPPOSITION-" + digest[:24],
                           "kind": kind, "affirm": a, "deny": b,
                           "status": ("source_disagreement_requires_interpretation" if different_attributions
                                      else "formal_opposition_requires_interpretation"),
                           "truth_determined": False,
                           "scientific_support_inferred": False}
                (disagreements if different_attributions else conflicts).append(finding)
    return sorted(conflicts, key=lambda x: x["id"]), sorted(disagreements, key=lambda x: x["id"])


def audit_claims(claims, evidence=(), catalog=None, refs=None):
    """Return eligible claims, rejected approvals and scoped formal oppositions.

    Callers should supply catalog and references to enforce repository integrity.
    No evidence is trusted merely because a claim says review_status=approved.
    Pending candidates remain pending even when they cite a located passage.
    """
    if not isinstance(claims, (list, tuple)):
        raise ValueError("Claims must be an explicit list")
    verified = validate_reviews(evidence, catalog, refs)
    lookup = {row["id"]: row for row in verified}
    accepted, invalid = [], []
    counts = Counter(c.get("id") for c in claims if isinstance(c, dict) and _text(c.get("id")))
    declared = 0
    for index, claim in enumerate(claims):
        if not isinstance(claim, dict):
            invalid.append({"index": index, "id": None, "reason": "Claim must be an object"})
            continue
        cid = claim.get("id")
        if not _text(cid) or counts[cid] > 1:
            invalid.append({"index": index, "id": cid, "reason": "Missing or duplicate claim ID"})
            continue
        if not isinstance(claim.get("review_status"), str) or claim["review_status"] not in STATUSES:
            invalid.append({"index": index, "id": cid, "reason": "Unknown claim review status"})
            continue
        if claim.get("review_status") != "approved":
            continue
        declared += 1
        try:
            accepted.append(_eligible(claim, lookup))
        except ValueError as exc:
            invalid.append({"id": cid, "reason": str(exc)})
    conflicts, disagreements = _oppositions(accepted)
    return {"schema": "keum.claim-opposition-audit.v3", "total_claims": len(claims),
            "pending_claims": sum(isinstance(c, dict) and c.get("review_status") == "pending" for c in claims),
            "declared_approved_claims": declared,
            "approved_claims": len(accepted),
            "invalid_claims": invalid,
            "conflicts": conflicts,
            "source_disagreements": disagreements,
            "truth_determined": False,
            "policy": "Formal opposition compares identical explicit scopes and claim kinds. Source attributions conflict only within the same source; differing sources are reported separately as disagreements. Invalid duplicate IDs exclude every affected row. Absence of opposition does not establish consistency or truth."}


def contradictions(claims, evidence=(), catalog=None, refs=None):
    return audit_claims(claims, evidence, catalog, refs)["conflicts"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--claims", type=Path, default=ROOT / "data/knowledge_claims.json")
    parser.add_argument("--evidence", type=Path, default=ROOT / "data/page_attributions.json")
    parser.add_argument("--catalog", type=Path, default=ROOT / "data/catalog.json")
    parser.add_argument("--references", type=Path, default=ROOT / "data/references.json")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--fail-on-conflict", action="store_true")
    args = parser.parse_args(argv)
    inputs = {"claims": args.claims, "evidence": args.evidence,
              "catalog": args.catalog, "references": args.references}
    if args.output and args.output.resolve() in {p.resolve() for p in inputs.values()}:
        parser.error("The audit cannot overwrite an input ledger")
    try:
        # Reuse the repository's strict JSON decoder: duplicate keys and
        # nonfinite numbers must not silently alter an approval declaration.
        from concept_engine.research_registry import _json
        raw = {name: path.read_bytes() for name, path in inputs.items()}
        data = {name: _json(body, name) for name, body in raw.items()}
        report = audit_claims(data["claims"]["claims"], data["evidence"]["reviews"],
                              data["catalog"], data["references"])
        report["input_sha256"] = {name: hashlib.sha256(body).hexdigest() for name, body in raw.items()}
        failed = bool(report["invalid_claims"] or (args.fail_on_conflict and report["conflicts"]))
        report["status"] = "requires_review" if failed else "valid_structure_and_bindings"
    except (ValueError, KeyError, TypeError, OSError) as exc:
        report = {"schema": "keum.claim-opposition-audit.v3", "status": "invalid_input",
                  "error": str(exc), "truth_determined": False}
        failed = True
    output = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output, encoding="utf-8")
    print(output, end="")
    return 2 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
