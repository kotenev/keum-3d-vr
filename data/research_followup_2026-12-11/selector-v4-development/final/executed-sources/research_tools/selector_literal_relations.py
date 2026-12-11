"""Opt-in directed-containment selection from literal registry statements.

This separate development policy leaves frozen v11.1 and v22 unchanged. A
recognized request requires one uniquely supported directed predicate. Generic
co-occurrence, titles, 'with', scores, and gold labels never supply a relation.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "concept_engine") not in sys.path:
    sys.path.insert(0, str(ROOT / "concept_engine"))

from grounded_answer import evidence, grounded_answer, validate_selection
from selection_policy import apply_selection_contract, visible_records

VERSION = "literal_directed_containment.v1.1-development"
VALID_SELECTION = {"accepted", "abstained"}
_FORMS = (
    ("eye", "глаз", "глаза", "глазу", "глазом", "глазе"),
    ("triangle", "треугольник", "треугольника", "треугольнику", "треугольником", "треугольнике"),
    ("circle", "круг", "круга", "кругу", "кругом", "круге", "окружность", "окружности"),
    ("square", "квадрат", "квадрата", "квадрату", "квадратом", "квадрате"),
    ("dot", "точка", "точки", "точку", "точкой", "точке"),
    ("star", "звезда", "звезды", "звезду", "звездой", "звезде"),
    ("ring", "кольцо", "кольца", "кольцу", "кольцом", "кольце"),
    ("cube", "куб", "куба", "кубу", "кубом", "кубе"),
    ("sphere", "сфера", "сферы", "сферу", "сферой", "сфере"),
    ("red", "красная", "красной", "красную", "красный", "красного", "красном"),
    ("blue", "синяя", "синей", "синюю", "синий", "синего", "синем"),
    ("central", "центральная", "центральной", "центральную", "центральный", "центрального", "центральном"),
)
_ALIASES = {form: group[0] for group in _FORMS for form in group}
_ARTICLES = {"a", "an", "the"}
_NEGATION = {"not", "no", "without", "не", "нет", "без"}
_UNCERTAIN = {"if", "might", "could", "may", "can", "would", "perhaps", "possibly", "probably", "allegedly", "alleged", "claimed", "claims",
              "reported", "supposed", "hypothetical", "imagine", "imagined", "unknown", "uncertain", "missing",
              "если", "возможно", "может", "предположительно", "якобы", "неизвестно"}
_RESERVED = _NEGATION | _UNCERTAIN | {
    "and", "or", "but", "with", "inside", "within", "outside", "contains", "contain", "is", "are", "does",
    "depicts", "says", "said", "states", "there", "of", "which", "what", "prove", "show", "find",
    "и", "или", "но", "с", "со", "в", "внутри", "снаружи", "вне", "содержит", "находится", "что", "как",
    "утверждает", "говорит", "описание", "изображение", "изображением", "докажи", "покажи", "найди",
}
_RELATIONS = {"inside": "inside", "within": "inside", "внутри": "inside",
              "outside": "outside", "снаружи": "outside", "вне": "outside"}
_PREDICATES = (
    (r"(?P<subject>.+?)\s+(?:(?:is\s+located|is|lies|sits)\s+)?(?P<negative>not\s+)?(?P<relation>inside|within|outside)\s+(?P<object>.+)", False),
    (r"(?P<subject>.+?)\s+(?P<negative>не\s+)?(?:(?:находится|расположен|расположена|лежит|изображен|изображён|изображена)\s+)?(?P<postnegative>не\s+)?(?P<relation>внутри|снаружи|вне)\s+(?P<object>.+)", False),
    (r"(?P<object>.+?)\s+(?:does\s+)?(?P<negative>not\s+)?contains?\s+(?P<subject>.+)", True),
    (r"(?P<object>.+?)\s+(?P<negative>не\s+)?содержит\s+(?P<subject>.+)", True),
    (r"(?P<relation>inside|within|outside)\s+(?P<object>.+?)\s+is\s+(?P<subject>.+)", False),
)
_REQUESTS = (
    r"(?:find|show|locate)\s+(?:me\s+)?(?:a\s+|the\s+)?(?P<framing>central\s+)?(?:record|entry|card|diagram|drawing|symbol)\s+(?:where|depicting|describing|with|about|that\s+depicts)\s+(?P<predicate>.+)",
    r"(?:which|what)\s+(?:record|entry|card|diagram)\s+(?:describes|depicts|shows|records|states)\s+(?P<predicate>.+)",
    r"(?:ищу|найди|найдите|покажи|покажите)\s+(?:запись|карточку|диаграмму|рисунок|символ|знак)\s*,?\s*(?:где|описывающую|изображающую)\s+(?P<predicate>.+)",
    r"какая\s+(?:запись|карточка|диаграмма)\s+(?:описывает|изображает|показывает)\s+(?P<predicate>.+)",
    r"(?:ищу|найди|найдите)\s+(?P<framing>центральный\s+)?(?:знак|символ|рисунок|элемент)(?:\s+композиции)?\s*:\s*(?P<predicate>.+?)\.\s*какая\s+(?:запись|карточка)\s+описывает\s+(?:этот\s+)?(?:знак|символ|рисунок|элемент)",
)


def tokens(value):
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", str(value)).casefold())


def phrase(value):
    # Keep every modifier and preserve order. Generic 'with a picture of' is
    # deliberately not a containment predicate or an alias of its depicted noun.
    words = [word for word in tokens(value) if word not in _ARTICLES]
    if not 1 <= len(words) <= 6 or set(words) & _RESERVED:
        return None
    if re.search(r"[,:;.!?\"'“”«»]", value):
        return None
    return [_ALIASES.get(word, word) for word in words]


def predicate(text, *, statement=True):
    if statement and text.strip().endswith("?"):
        return None
    text = text.strip().rstrip(".!?;").strip()
    if not text or set(tokens(text)) & _UNCERTAIN:
        return None
    for pattern, contains in _PREDICATES:
        match = re.fullmatch(pattern, text, re.I)
        if match:
            subject, object_ = phrase(match["subject"]), phrase(match["object"])
            if subject is None or object_ is None or subject == object_:
                continue
            negative, postnegative = match.groupdict().get("negative"), match.groupdict().get("postnegative")
            if negative and postnegative:
                continue
            return {"subject": subject, "relation": "inside" if contains else _RELATIONS[match["relation"].casefold()],
                    "object": object_, "affirmed": not bool(negative or postnegative)}
    return None


def requested_relation(query):
    text = str(query).strip().rstrip(".!?").strip()
    for pattern in _REQUESTS:
        match = re.fullmatch(pattern, text, re.I)
        if match:
            result = predicate(match["predicate"], statement=False)
            if result:
                return {**result, "framing_terms": ["central"] if match.groupdict().get("framing") else []}
    return None


def _satisfies(fact, wanted):
    if fact is None or fact["relation"] != wanted["relation"] or fact["affirmed"] != wanted["affirmed"]:
        return False
    required = wanted["framing_terms"]
    # A requested central drawing requires 'central' in that same direct
    # relation clause. Never erase red/blue or other entity modifiers.
    if required and not set(required) <= set(fact["subject"] + fact["object"]):
        return False
    return all([word for word in fact[key] if word not in required] ==
               [word for word in wanted[key] if word not in required] for key in ("subject", "object"))


def _opposes(left, right):
    framing = right.get("framing_terms", [])
    normalized_left = {key: [word for word in left[key] if word not in framing] for key in ("subject", "object")}
    normalized_right = {key: [word for word in right[key] if word not in framing] for key in ("subject", "object")}
    if (left["relation"] == right["relation"] == "inside" and left["affirmed"] and right["affirmed"]
            and normalized_left["subject"] == normalized_right["object"]
            and normalized_left["object"] == normalized_right["subject"]):
        return True
    if any([word for word in left[key] if word not in framing] !=
           [word for word in right[key] if word not in framing] for key in ("subject", "object")):
        return False
    return ((left["relation"] == right["relation"] and left["affirmed"] != right["affirmed"])
            or (left["relation"] != right["relation"] and left["affirmed"] and right["affirmed"]))


def relation_contract(context):
    wanted = requested_relation(context.get("query", ""))
    if wanted is None:
        return None
    candidates, rejected, matches = [], [], []
    for row in visible_records(context):
        support, conflicts, uncertain = [], [], []
        for clause in re.split(r"(?<=[.!?;])\s+|\n+", row["description"]):
            fact = predicate(clause)
            if _satisfies(fact, wanted):
                support.append(clause.strip())
            elif fact and _opposes(fact, wanted):
                conflicts.append(clause.strip())
            elif fact is None and (set(tokens(clause)) & (_NEGATION | _UNCERTAIN)):
                # Unparsed denials/modals mentioning the requested subject do
                # not become positive evidence through a different sentence.
                normalized = {_ALIASES.get(word, word) for word in tokens(clause)}
                if set(wanted["subject"]) <= normalized:
                    uncertain.append(clause.strip())
        item = {"concept_id": row["id"], "literal_support": support,
                "conflicting_statements": conflicts, "unresolved_subject_scope": uncertain}
        candidates.append(item)
        if support and not conflicts and not uncertain:
            matches.append(row["id"])
        elif conflicts or uncertain:
            rejected.append(row["id"])
    return {"request": wanted, "matching_ids": matches, "rejected_conflicted_ids": rejected,
            "records": candidates, "unique": len(matches) == 1,
            "scope": "Directed literal description predicate only; title, co-occurrence and retrieval rank do not establish containment."}


def apply_policy(context, raw_ids):
    validate_selection(json.dumps({"concept_ids": raw_ids}), evidence(context))
    baseline, baseline_policy = apply_selection_contract(context, raw_ids)
    contract = relation_contract(context)
    if contract is None:
        effective, reason = baseline, "outside_supported_relation_grammar"
    elif baseline_policy["contract"]["requested_fields"]:
        effective, reason = baseline, "additional_factual_requirements_preserve_baseline"
    else:
        effective = list(contract["matching_ids"]) if contract["unique"] else []
        reason = ("unique_literal_directed_relation" if contract["unique"] else
                  "ambiguous_literal_directed_relation" if contract["matching_ids"] else "no_literal_directed_relation")
    return effective, {"version": VERSION, "relation_contract": contract, "reason": reason,
                       "model_selected_ids": list(raw_ids), "baseline_effective_ids": baseline,
                       "effective_ids": effective, "changed_from_baseline": set(effective) != set(baseline),
                       "baseline_policy_version": baseline_policy["version"],
                       "evaluation_role": "development_regression_only", "scientific_validation": False}


def render(context, raw_ids):
    ids, policy = apply_policy(context, raw_ids)
    by_id = {row["concept_id"]: row for row in evidence(context)}
    selected = [by_id[key] for key in ids]
    text = "\n".join(f'{row["label"]} [{row["concept_id"]}]: {row["excerpt"]}' for row in selected)
    if not text:
        text = "The supplied registry descriptions do not uniquely state the requested relation."
    return {"answer": text, "evidence": selected, "effective_concept_ids": ids, "selection_policy": policy,
            "answer_status": "policy_grounded_selection" if selected else "insufficient_evidence"}


def answer(context, selector=None):
    original = grounded_answer(context, selector)
    if original["selection_status"] not in VALID_SELECTION:
        return {**original, "extension_applied": False, "extension_version": VERSION}
    return {**original, **render(context, original["selected_concept_ids"]),
            "extension_applied": True, "extension_version": VERSION}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", type=Path, required=True)
    parser.add_argument("--selection", required=True, help="Retained JSON model response; no endpoint is invoked")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    context = json.loads(args.context.read_bytes())
    result = answer(context, lambda _: args.selection)
    result.update(new_model_inference=False, independent_human_validation=False)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.write("\n")
    print(json.dumps({"output": str(args.output), "status": result["answer_status"],
                      "extension_version": VERSION}, ensure_ascii=False))


if __name__ == "__main__":
    main()
