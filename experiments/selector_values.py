"""Opt-in RU/EN exact quantities over v4's owned evidence. No model calls."""
from decimal import Decimal
import re
import unicodedata

from research_tools import selector_explicit_constraints as v4

VERSION = "owned_values.v5-development"
literal = v4.spatial
# Preserve SI prefix case. A casefold would make MHz and mHz indistinguishable.
UNITS = {
    "nm": -9, "нм": -9, "μm": -6, "um": -6, "мкм": -6,
    "mm": -3, "мм": -3, "cm": -2, "см": -2, "m": 0, "м": 0, "km": 3, "км": 3,
    "Hz": 0, "hz": 0, "Гц": 0, "гц": 0, "kHz": 3, "khz": 3, "кГц": 3,
    "MHz": 6, "МГц": 6, "GHz": 9, "ГГц": 9, "mHz": -3, "мГц": -3,
}
for prefix, exponent in (("", 0), ("centi", -2), ("milli", -3), ("micro", -6), ("nano", -9)):
    for suffix in ("meter", "metre", "meters", "metres"):
        UNITS[prefix + suffix] = exponent
UNITS.update(dict.fromkeys(("hertz", "герц", "герца", "герцев"), 0))

QUANTITY = re.compile(r"(?<![\w.+-])(\d+(?:[.,]\d+)?(?:[eE][+-]?\d+)?)\s*("
                      + v4._LENGTH_UNIT + "|" + v4._FREQUENCY_UNIT + r")(?!\w)", re.I)
UNSUPPORTED = re.compile(r"\b(?:colou?r|цвет\w*|approximately|about|roughly|between|"
                         r"more|less|least|most|около|примерно|более|менее|больше|меньше)\b|[<>±≈]", re.I)


def quantity(match):
    digits, unit = match.groups()
    if unit not in UNITS or len(digits) > 24:
        raise ValueError("Unsupported unit or precision")
    value = Decimal(digits.replace(",", "."))
    if abs(value.as_tuple().exponent) > 100:
        raise ValueError("Exponent out of range")
    kind = "frequency" if re.fullmatch(v4._FREQUENCY_UNIT, unit, re.I) else "length"
    return kind, value.scaleb(UNITS[unit])


def owned_values(description, subject, field):
    values = set()
    for evidence in v4.measurement_evidence(description, subject, field):
        excerpt = unicodedata.normalize("NFKC", evidence["excerpt"])
        matches = [m for m in QUANTITY.finditer(excerpt)
                   if v4.normalized(m[0]) == evidence["literal_value"]]
        if len(matches) != 1 or UNSUPPORTED.search(excerpt):
            raise ValueError("Ambiguous measurement")
        # Reject alternatives such as 'radius ... 4 mm or 7 mm' even when
        # only the first value has a grammatical owner in the earlier filter.
        measured = quantity(matches[0])
        same_dimension = {v for v in map(quantity, QUANTITY.finditer(excerpt)) if v[0] == measured[0]}
        fields = sum(bool(re.search(r"\b" + f + r"\b", excerpt, re.I)) for f in v4._FIELD.values())
        if len(same_dimension) > 1 and fields == 1:
            raise ValueError("Multiple values for one field")
        values.add(measured)
    return values


def apply_policy(context, raw_ids):
    ids, policy = v4.apply_policy(context, raw_ids)
    wanted = policy["generic_contract"]
    info = dict(policy, version=VERSION, prior_version=v4.VERSION, production_policy_promoted=False)
    if not wanted or not wanted["fields"]:
        return ids, info
    query = unicodedata.normalize("NFKC", context["query"])
    matches = list(QUANTITY.finditer(query))
    fields = wanted["fields"]
    # Ignore digits inside a registered name or a supported printed-page locator.
    residual = re.sub(re.escape(wanted["subject"]), " ", query, flags=re.I)
    residual = QUANTITY.sub(" ", v4._PAGE.sub(" ", residual))
    unsupported = bool(UNSUPPORTED.search(query) or (matches and len(fields) != 1))
    if (matches or policy["generic_rule_applied"]) and re.search(r"\d", residual):
        unsupported = True
    if not matches and not policy["generic_rule_applied"] and not unsupported:
        return ids, info
    accepted, reasons = [], {}
    for row in literal.visible_records(context):
        if row["id"] not in ids:
            continue
        try:
            if unsupported:
                raise ValueError("Unsupported additional condition")
            for field in fields:
                values = owned_values(row["description"], wanted["subject"], field)
                if len(values) != 1:
                    raise ValueError("Missing or conflicting owned measurement")
                if matches and {quantity(m) for m in matches} != values:
                    raise ValueError("Quantity differs from request")
            accepted.append(row["id"])
        except (ValueError, ArithmeticError) as error:
            reasons[row["id"]] = str(error)
    info.update(effective_ids=accepted, prior_ids=ids, quantity_rejections=reasons)
    if not accepted:
        info.update(selection_evidence_kind="none", topology_asserted=False,
                    reason="insufficient_unambiguous_quantity_evidence")
    return accepted, info


def render(context, raw_ids):
    ids, info = apply_policy(context, raw_ids)
    result = v4.render(context, raw_ids)
    evidence = [item for item in result["evidence"] if item["concept_id"] in ids]
    if ids != result["effective_concept_ids"]:
        text = "\n".join(f'{r["label"]} [{r["concept_id"]}]: {r["excerpt"]}' for r in evidence)
        result["answer"] = text or "No unambiguous matching quantity in the supplied descriptions."
        if not ids:
            result["answer_status"] = "insufficient_evidence"
    return dict(result, evidence=evidence, effective_concept_ids=ids, selection_policy=info)
