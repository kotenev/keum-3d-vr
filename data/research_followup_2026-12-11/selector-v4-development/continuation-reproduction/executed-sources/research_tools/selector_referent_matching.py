"""Opt-in record identification with separate depiction and topology evidence.

A record describing ``host with an image of subject`` can identify a drawing
whose user-supplied description mentions that subject and host. It cannot prove
that the subject is inside the host. This distinction is returned explicitly,
including in the rendered answer. Exact spatial-fact requests keep the stricter
literal-relation policy. No registry descriptions, frozen policies, or gold
labels are changed.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re

from research_tools import keum_v22_selector as locators
from research_tools import selector_literal_relations as literal

VERSION = "registry_referent_and_literal_relation.v2-development"
_DEPICTIONS = (
    r"(?P<object>.+?)\s+with\s+(?:(?:a|an|the)\s+)?(?:picture|image|drawing|depiction)\s+of\s+(?P<subject>.+)",
    r"(?P<object>.+?)\s+(?:bearing|displaying)\s+(?:(?:a|an|the)\s+)?(?:picture|image|drawing|depiction)\s+of\s+(?P<subject>.+)",
    r"(?P<object>.+?)\s+с\s+изображением\s+(?P<subject>.+)",
)
_REFERENT_FRAMING = (
    r"(?:find|show|locate)\s+(?:me\s+)?(?:a\s+|the\s+)?(?:central\s+)?(?:diagram|drawing|symbol)\b",
    r"(?:ищу|найди|найдите|покажи|покажите)\s+(?:центральный\s+)?(?:знак|символ|рисунок|элемент|диаграмму)\b",
)


def depiction(text):
    """Return depicted subject and its host, without a containment relation."""
    if text.strip().endswith("?"):
        return None
    text = text.strip().rstrip(".!;").strip()
    if set(literal.tokens(text)) & (literal._NEGATION | literal._UNCERTAIN):
        return None
    for pattern in _DEPICTIONS:
        match = re.fullmatch(pattern, text, re.I)
        if not match:
            continue
        subject, host = literal.phrase(match["subject"]), literal.phrase(match["object"])
        if subject is not None and host is not None and subject != host:
            return {"subject": subject, "object": host, "relation": "depicted_with",
                    "affirmed": True, "topology_asserted": False}
    return None


def identifies_drawing(query):
    """Only a drawing/symbol lookup permits a qualified referent fallback."""
    return any(re.match(pattern, str(query).strip(), re.I) for pattern in _REFERENT_FRAMING)


def referent_contract(context, strict):
    if strict is None:
        return None
    wanted = strict["request"]
    # Depiction does not establish outside, a negated predicate, or absence.
    permitted = (identifies_drawing(context.get("query", ""))
                 and wanted["relation"] == "inside" and wanted["affirmed"])
    rejected = set(strict["rejected_conflicted_ids"])
    records, matches = [], []
    if permitted:
        for row in literal.visible_records(context):
            support = []
            for clause in re.split(r"(?<=[.!?;])\s+|\n+", row["description"]):
                fact = depiction(clause)
                # This reuses phrase/modifier matching only; the surrogate is
                # never emitted as a fact. The emitted evidence stays depicted_with.
                if fact and literal._satisfies({**fact, "relation": wanted["relation"]}, wanted):
                    support.append({"excerpt": clause.strip(), "parsed": fact})
            if support:
                blocked = row["id"] in rejected
                records.append({"concept_id": row["id"], "depiction_support": support,
                                "blocked_by_explicit_conflict_or_uncertainty": blocked})
                if not blocked:
                    matches.append(row["id"])
    return {"permitted_for_record_identification": permitted, "matching_ids": matches,
            "records": records, "topology_asserted": False,
            "scope": "Role-aligned depiction can identify a registry drawing; it does not entail the user's spatial description."}


def apply_policy(context, raw_ids):
    effective, locator_policy = locators.apply_policy(context, raw_ids)
    baseline = locator_policy["baseline_policy"]
    strict = literal.relation_contract(context)
    referent = referent_contract(context, strict)
    kind, reason = "existing_registry_policy", locator_policy["reason"]
    if strict is not None and not baseline["contract"]["requested_fields"]:
        if strict["unique"]:
            effective, kind, reason = list(strict["matching_ids"]), "literal_relation", "unique_literal_directed_relation"
        elif strict["matching_ids"]:
            effective, kind, reason = [], "none", "ambiguous_literal_directed_relation"
        elif len(referent["matching_ids"]) == 1:
            effective, kind, reason = list(referent["matching_ids"]), "depiction_referent", "unique_role_aligned_depiction_topology_unasserted"
        else:
            effective, kind = [], "none"
            reason = "ambiguous_depiction_referent" if referent["matching_ids"] else "no_supported_relation_or_referent"
    return effective, {"version": VERSION, "reason": reason, "selection_evidence_kind": kind,
        "literal_relation_contract": strict, "depiction_referent_contract": referent,
        "topology_asserted": kind == "literal_relation",
        "model_selected_ids": list(raw_ids), "effective_ids": effective,
        "baseline_effective_ids": baseline["effective_ids"],
        "changed_from_baseline": set(effective) != set(baseline["effective_ids"]),
        "locator_policy": locator_policy,
        "evidence_precedence": ["explicit_literal_relation", "qualified_depiction_referent"],
        "evaluation_role": "exposed_development_regression_only", "scientific_validation": False}


def render(context, raw_ids):
    ids, policy = apply_policy(context, raw_ids)
    by_id = {row["concept_id"]: row for row in literal.evidence(context)}
    selected = [by_id[key] for key in ids]
    text = "\n".join(f'{row["label"]} [{row["concept_id"]}]: {row["excerpt"]}' for row in selected)
    qualified = policy["selection_evidence_kind"] == "depiction_referent"
    if qualified:
        text += ("\nПодобрана запись с указанными изображёнными объектами. Их пространственное отношение в описании явно не установлено."
                 if re.search(r"[А-Яа-яЁё]", context.get("query", "")) else
                 "\nThe record matches the depicted objects. Their spatial relationship is not explicitly established by its description.")
    elif not selected:
        text = "The supplied registry descriptions do not uniquely identify the requested relation or drawing."
    return {"answer": text, "evidence": selected, "effective_concept_ids": ids, "selection_policy": policy,
            "answer_status": "qualified_registry_match" if qualified else "policy_grounded_selection" if selected else "insufficient_evidence"}


def answer(context, selector=None):
    original = literal.grounded_answer(context, selector)
    if original["selection_status"] not in literal.VALID_SELECTION:
        return {**original, "extension_applied": False, "extension_version": VERSION}
    return {**original, **render(context, original["selected_concept_ids"]),
            "extension_applied": True, "extension_version": VERSION}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", type=Path, required=True)
    parser.add_argument("--selection", required=True, help="Retained JSON response; no endpoint is invoked")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    result = answer(json.loads(args.context.read_bytes()), lambda _: args.selection)
    result.update(new_model_inference=False, independent_human_validation=False, production_policy_promoted=False)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")
    print(json.dumps({"output": str(args.output), "status": result["answer_status"], "extension_version": VERSION}))


if __name__ == "__main__":
    main()
