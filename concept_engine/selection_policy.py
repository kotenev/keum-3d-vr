"""Conservative, inspectable contracts for extractive registry answers.

This module knows labels and descriptions, not evaluation cases or gold IDs.
It can complete an unambiguous request to quote named records, and refuse a
physical conversion whose unit-bearing calibration is missing. Other semantic
questions remain the selector's responsibility. None of these checks verifies
the scientific truth of a registry description.
"""
import math
import re
import unicodedata


POLICY_VERSION = "named_registry_scope_units_and_attribution.v3"
CONTEXT_VERSION = "eight_records_1200_characters.v2"
MAX_VISIBLE_RECORDS = 8
MAX_DESCRIPTION_CHARACTERS = 1200


def words(text):
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", str(text)).casefold())


def visible_records(context):
    """The identical bounded text is used by the model, validator and renderer."""
    rows = []
    for hit in context.get("results", []):
        node = hit["concept"]
        description = str(node.get("description") or "").strip()
        if description:
            rows.append({"id": node["id"], "label": node["label"],
                         "description": description[:MAX_DESCRIPTION_CHARACTERS]})
            if len(rows) == MAX_VISIBLE_RECORDS:
                break
    return rows


def named_entities(query, concepts):
    """Match complete label token sequences, retaining independent mentions.

    A shorter label inside a longer named label is not a second request. A
    separate occurrence of that short label still is. Duplicate labels and
    partially overlapping names are ambiguous; no arbitrary winner is chosen.
    Punctuation/case/Unicode presentation may differ; words cannot be omitted.
    """
    query_words = words(query)
    labels = {}
    for node in concepts:
        label = tuple(words(node.get("label", "")))
        if label:
            labels.setdefault(label, []).append({"id": node["id"], "label": node["label"]})
    found = []
    for label, records in labels.items():
        for start in range(len(query_words) - len(label) + 1):
            if tuple(query_words[start:start + len(label)]) == label:
                found.append({"start": start, "end": start + len(label), "records": records})
    maximal = [match for match in found if not any(
        other["start"] <= match["start"] and match["end"] <= other["end"]
        and (other["start"], other["end"]) != (match["start"], match["end"])
        for other in found)]
    maximal.sort(key=lambda match: (match["start"], -match["end"]))
    ambiguous = any(len(match["records"]) != 1 for match in maximal)
    ambiguous |= any(left["end"] > right["start"] for left, right in zip(maximal, maximal[1:]))
    mentioned, covered = [], set()
    for match in maximal:
        covered.update(range(match["start"], match["end"]))
        for record in match["records"]:
            if record["id"] not in {row["id"] for row in mentioned}:
                mentioned.append(record)
    starts = {match["start"] for match in maximal}
    masked = ["<entity>" if index in starts else word for index, word in enumerate(query_words)
              if index in starts or index not in covered]
    return {"records": mentioned, "ambiguous": bool(ambiguous), "masked_words": masked,
            "residual_words": [word for index, word in enumerate(query_words) if index not in covered]}


# A narrow bilingual grammar, deliberately limited to requests for the text of
# named records. Unrecognized substantive words prevent deterministic completion.
# In particular numbers, scientific claims, formulas, pages and measurements are
# not treated as harmless framing. Numbers *inside a matched name* are masked.
# Exact noun forms supplement the existing quotation verbs. Deliberately avoid
# stemming: substantive near-matches such as "цитатология" remain unrecognized.
_RUSSIAN_QUOTE_NOUNS = {
    "цитата", "цитаты", "цитате", "цитату", "цитатой", "цитатою",
    "цитат", "цитатам", "цитатами", "цитатах",
}
_FRAME_WORDS = set("""
    a an the this that these those its their it them each both and or with versus
    vs for of from in on at to by about according using use only please me us
    what which how is are was were does do says say state states stated describe
    describes described description descriptions definition definitions define
    record records recorded registry register catalog catalogue entry entries
    quote quotes quoting show give provide explain compare comparison contrast
    list tell term terms name names named mean means meaning corresponding
    в во из для о об по с со и или а у к на за только пожалуйста мне нам его её
    ее их этой этого эти это этот тот ту данного данной соответствующее базового
    что как какой какое какая какие именно означает означают сказано говорит
    сообщает гласит названо называется описан описана описано описаны записан
    записана записано записаны указано указаны приведено приведены запись записи
    реестр реестра реестре реестру каталог каталога каталоге каталогу описание
    описания описании определение определения понятие понятия термин термина
    термины дай дайте приведи приведите покажи покажите процитируй процитируйте
    опиши опишите объясни объясните сравни сравните сопоставь сопоставьте
""".split()) | _RUSSIAN_QUOTE_NOUNS
_COMPARE_WORDS = {"compare", "comparison", "contrast", "versus", "vs", "сравни", "сравните", "сопоставь", "сопоставьте"}
_TEXT_REQUEST_WORDS = {"quote", "quotes", "quoting", "describe", "describes", "described", "description",
                       "descriptions", "definition", "definitions", "define", "meaning", "mean", "means",
                       "recorded", "says", "state", "states", "stated", "say", "entry", "entries",
                       "процитируй", "процитируйте", "описание", "описания", "описании", "опиши", "опишите",
                       "описан", "описана", "описано", "описаны", "определение", "определения", "запись",
                       "записи", "означает", "означают", "названо", "называется", "записан", "записана",
                       "записано", "записаны", "сообщает", "гласит", "сказано", "говорит"} | _RUSSIAN_QUOTE_NOUNS
_YES_NO_STARTS = {"is", "are", "was", "were", "does", "do", "can", "could", "will", "would", "should",
                  "ли", "является", "являются", "есть", "были", "было"}


def _simple_text_request(names):
    residual = names["residual_words"]
    count = len(names["records"])
    if not count or not set(residual).issubset(_FRAME_WORDS) or {"or", "или"}.intersection(residual):
        return False
    # A relationship question is not a request for both definitions. Preserve
    # entity positions, so a word such as "from" cannot be erased by a bag of
    # otherwise harmless framing words.
    if residual and residual[0] in _YES_NO_STARTS:
        return False
    masked = names["masked_words"]
    positions = [index for index, word in enumerate(masked) if word == "<entity>"]
    compare = bool(_COMPARE_WORDS.intersection(residual))
    relational = {"from", "of", "in", "on", "at", "by", "for", "из", "в", "на", "у", "от", "для"}
    if not compare:
        relational |= {"with", "to", "с", "со", "к"}
    if any(relational.intersection(masked[left + 1:right]) for left, right in zip(positions, positions[1:])):
        return False
    if compare:
        return count >= 2
    # In a multi-name text lookup the names must form an enumeration. "How
    # does X describe Y?" asks for a relation even though "describe" is also a
    # normal lookup cue. A semantic verb between names cannot become a joiner.
    if any(not set(masked[left + 1:right]).issubset({"and", "и"})
           for left, right in zip(positions, positions[1:])):
        return False
    bare_names = set(residual).issubset({"and", "и", "please", "пожалуйста"})
    definition_question = residual[:2] in (["what", "is"], ["what", "are"])
    return bare_names or definition_question or bool(_TEXT_REQUEST_WORDS.intersection(residual))


_ATTRIBUTION_WORDS = {"attribution", "provenance", "authorship", "source", "identity",
                      "атрибуция", "атрибуции", "происхождение", "происхождения", "авторство", "авторства", "источника"}
_LIMITATION_WORDS = {"limitation", "limitations", "uncertainty", "uncertainties", "caveat", "caveats",
                    "ограничение", "ограничения", "ограничении", "неопределенность", "неопределённость", "оговорка", "оговорки"}
_REGISTRY_WORDS = {"registry", "catalog", "catalogue", "реестр", "реестра", "реестре", "каталог", "каталога", "каталоге"}
_ATTRIBUTION_LIMITATION = re.compile(
    r"\b(?:unknown|unverified|unestablished)\s+(?:attribution|authorship|source(?:\s+identity)?)\b"
    r"|\b(?:attribution|authorship|source\s+identity)\s+(?:is\s+)?(?:unknown|unverified|unestablished|not\s+(?:known|identified|established|verified))\b"
    r"|\b(?:no|without)\s+(?:(?:recorded|known|verified)\s+)?(?:attribution|source\s+identity)\b"
    r"|\b(?:неизвестн\w*|неустановленн\w*|неподтвержд[её]нн\w*)\s+(?:атрибуц\w*|авторств\w*|источник\w*)"
    r"|\b(?:атрибуц\w*|авторств\w*|источник\w*)\s+(?:не\s+(?:установлен\w*|извест\w*|подтвержд[её]н\w*)|отсутству\w*)", re.I)
_DENIED_ATTRIBUTION_LIMITATION = re.compile(
    r"\b(?:not|never)\s+(?:unknown|unverified|unestablished|unattributed)\b"
    r"|\b(?:false\s+that|does\s+not\s+state|does\s+not\s+record)\b"
    r"|\bне\s+(?:неизвестн\w*|неустановленн\w*|неподтвержд[её]нн\w*)|нет\s+указания", re.I)


def _attribution_request(names):
    residual = names["residual_words"]
    terms = set(residual)
    if not names["records"] or not (terms & _ATTRIBUTION_WORDS and terms & _LIMITATION_WORDS and terms & _REGISTRY_WORDS):
        return False
    if not terms.issubset(_FRAME_WORDS | _ATTRIBUTION_WORDS | _LIMITATION_WORDS) or terms & {"or", "или"}:
        return False
    if residual and residual[0] in _YES_NO_STARTS:
        return False
    positions = [i for i, word in enumerate(names["masked_words"]) if word == "<entity>"]
    return all(set(names["masked_words"][left + 1:right]).issubset({"and", "и"})
               for left, right in zip(positions, positions[1:]))


def _attribution_statements(description):
    # These are literal limitations recorded for this entry, never a new
    # attribution or an appraisal of the source's claims. Other entities,
    # examples and explicit negations cannot supply a missing limitation.
    return [sentence.strip() for sentence in re.split(r"(?<=[.!?;])\s+|\n+", description)
            if _ATTRIBUTION_LIMITATION.search(sentence) and
            not _DENIED_ATTRIBUTION_LIMITATION.search(sentence) and
            not _EXAMPLE_OR_OTHER_SCOPE.search(sentence)]


_CONVERSION_WORDS = {"convert", "conversion", "express", "calculate", "compute", "translate",
                     "переведи", "переведите", "перевести", "перевод", "преобразуй", "преобразуйте",
                     "преобразовать", "вырази", "выразите", "рассчитай", "рассчитайте"}
_NEGATION_WORDS = {"not", "never", "without", "no", "не", "без"}
_QUANTITY_REQUEST_WORDS = {"number", "numerical", "value", "values", "measured", "measurement",
                           "число", "численное", "численный", "значение", "значения", "измеренное", "измеренный"}

# Full unit names avoid ambiguous single-letter symbols in the question. A unit
# symbol is accepted in a description only adjacent to a finite numeric value.
_UNIT_FAMILIES = {
    "electric_charge": (r"(?:[µμukmn]?C|(?:мк|м|н|к)?Кл|(?i:(?:micro|milli|nano|kilo)?coulombs?|(?:микро|милли|нано|кило)?кулон(?:а|ов|ах|ы)?))", {"coulomb", "coulombs", "кулон", "кулона", "кулонах", "кулоны", "кулонов"}),
    "magnetic_flux_density": (r"(?:[µμumn]?T|(?:мк|м|н)?Тл|(?i:(?:micro|milli|nano)?teslas?|(?:микро|милли|нано)?тесл(?:а|ах|ы)?))", {"tesla", "teslas", "тесла", "теслах", "теслы", "тесл"}),
    "mass": (r"(?:kg|g|mg|кг|г|мг|(?i:(?:micro|milli|kilo)?grams?|(?:микро|милли|кило)?грамм(?:а|ов|ах|ы)?))", {"kilogram", "kilograms", "grams", "килограммах", "килограмм", "килограмма", "килограммов"}),
    "length": (r"(?:km|cm|mm|nm|[µμu]?m|(?:мк|м|с|н|к)?м|(?i:(?:nano|micro|milli|centi|kilo)?met(?:er|re)s?|(?:нано|микро|милли|санти|кило)?метр(?:а|ов|ах|ы)?))", {"meter", "meters", "metre", "metres", "метрах", "метр", "метра", "метров"}),
    "energy": (r"(?:[µμumk]?J|(?:мк|м|к)?Дж|(?i:(?:micro|milli|kilo)?joules?|(?:микро|милли|кило)?джоул(?:ь|я|ей|ях|и)))", {"joule", "joules", "джоуль", "джоуля", "джоулях", "джоулей"}),
    "frequency": (r"(?:[mkMGT]?Hz|[мкМГ]?Гц|(?i:(?:milli|kilo|mega|giga)?hertz|(?:милли|кило|мега|гига)?герц(?:а|ов|ах|ы)?))", {"hertz", "герц", "герца", "герцах", "герцов"}),
}
_NUMBER = r"(?<![\w.])[+-]?(?:\d+(?:[.,]\d+)?|\.\d+)(?:[eE][+-]?\d+)?"
_DENIED_CALIBRATION = re.compile(
    r"\b(?:not|no|without|unmeasured|uncalibrated|unknown|unspecified|unestablished)\b"
    r"|\b(?:не|нет|без)\b|неустановлен|неизвестн|неопредел[её]н", re.I)
_EXAMPLE_OR_OTHER_SCOPE = re.compile(
    r"\b(?:example|background|unrelated|another|other|different)\b|\be\.g\.|пример|посторонн|справочн|друг(?:ой|ого|ая)", re.I)
_MODEL_SCALE_SCOPE = re.compile(
    r"\b(?:model|diagram|symbolic|drawing)\s+(?:scale|units?)\b"
    r"|\bunits?\s+(?:of|in)\s+(?:the\s+)?(?:diagram|model|drawing)\b"
    r"|единиц\w*\s+(?:рисунк|модел|шкал)\w*|масштаб\w*\s+(?:рисунк|модел|шкал)\w*", re.I)
_RELATION_TO_VALUE = re.compile(r"=|\b(?:represents?|corresponds?|maps?|equals?|is|are)\b|соответств\w*|равн\w*|означа\w*", re.I)
_QUANTITY_WORDS = {
    "electric_charge": {"charge", "заряд"}, "magnetic_flux_density": {"field", "induction", "поле", "индукция"},
    "mass": {"mass", "масса"}, "length": {"length", "distance", "длина", "расстояние"},
    "energy": {"energy", "энергия"}, "frequency": {"frequency", "частота"},
}


def _unit_bearing_statements(description, label, family):
    unit_pattern = _UNIT_FAMILIES[family][0]
    # Case-sensitive symbols; spelled names are explicitly case-insensitive.
    pattern = re.compile(r"(" + _NUMBER + r")\s*(?:" + unit_pattern + r")(?!\w)")
    statements = []
    for sentence in re.split(r"(?<=[.!?;])\s+|\n+", description):
        if _DENIED_CALIBRATION.search(sentence) or _EXAMPLE_OR_OTHER_SCOPE.search(sentence):
            continue
        # A capacitor example or the definition of a coulomb does not calibrate
        # an abstract diagram. Require an explicit model/diagram-unit mapping,
        # or a value of this *named* entity's corresponding physical quantity.
        text_words, label_words = words(sentence), words(label)
        mentions_label = bool(label_words) and any(text_words[index:index + len(label_words)] == label_words
                                                   for index in range(len(text_words) - len(label_words) + 1))
        direct_quantity = mentions_label and bool(_QUANTITY_WORDS[family].intersection(text_words))
        if not _RELATION_TO_VALUE.search(sentence) or not (_MODEL_SCALE_SCOPE.search(sentence) or direct_quantity):
            continue
        for match in pattern.finditer(sentence):
            try:
                value = float(match.group(1).replace(",", "."))
            except ValueError:
                continue
            if math.isfinite(value):
                statements.append(sentence.strip())
                break
    return statements


def selection_contract(context):
    rows = visible_records(context)
    # Retrieval may supply the complete registry name scope, including names
    # absent from its truncated result pool. Re-match labels rather than trusting
    # a precomputed intent or answer provided in metadata.
    scope = context.get("entity_scope", {})
    scoped_rows = scope.get("records", []) if isinstance(scope, dict) else []
    concepts = {row["id"]: {"id": row["id"], "label": row["label"]} for row in rows}
    for row in scoped_rows:
        if isinstance(row, dict) and isinstance(row.get("id"), str) and isinstance(row.get("label"), str):
            concepts.setdefault(row["id"], {"id": row["id"], "label": row["label"]})
    names = named_entities(context.get("query", ""), concepts.values())
    residual = names["residual_words"]
    named_ids = [row["id"] for row in names["records"]]
    visible_ids = {row["id"] for row in rows}
    lookup = _simple_text_request(names)
    intent = ("registry_comparison" if _COMPARE_WORDS.intersection(residual) else "registry_lookup") if lookup else "other"
    attribution = _attribution_request(names)
    attribution_evidence, missing_attribution = [], []
    if attribution:
        intent = "registry_attribution_limitations"
        by_id = {row["id"]: row for row in rows}
        for cid in named_ids:
            statements = _attribution_statements(by_id.get(cid, {}).get("description", ""))
            if statements:
                attribution_evidence.append({"concept_id": cid, "recorded_limitations": statements,
                                             "scope": "registry_text_only_not_source_identity_verification"})
            else:
                missing_attribution.append(cid)
    families = [family for family, (_, aliases) in _UNIT_FAMILIES.items() if aliases.intersection(residual)]
    conversion_positions = [index for index, word in enumerate(residual) if word in _CONVERSION_WORDS]
    positive_conversion = any(not _NEGATION_WORDS.intersection(residual[max(0, index - 2):index])
                              for index in conversion_positions)
    negated_conversion = bool(conversion_positions) and not positive_conversion
    reference_only = bool(_TEXT_REQUEST_WORDS.intersection(residual)) and not _QUANTITY_REQUEST_WORDS.intersection(residual)
    convert = bool(families) and not negated_conversion and (positive_conversion or
                           (bool({"si", "си"}.intersection(residual)) and not reference_only))
    calibration = []
    calibration_missing = []
    if convert:
        intent = "physical_conversion"
        targets = named_ids or [row["id"] for row in rows]
        by_id = {row["id"]: row for row in rows}
        for cid in targets:
            for family in families:
                row = by_id.get(cid, {})
                statements = _unit_bearing_statements(row.get("description", ""), row.get("label", ""), family)
                if statements:
                    calibration.append({"concept_id": cid, "quantity_family": family,
                                        "unit_bearing_registry_statements": statements,
                                        "verification": "registry_text_only_not_independent_measurement"})
                else:
                    calibration_missing.append({"concept_id": cid, "quantity_family": family})
    return {"version": POLICY_VERSION, "intent": intent,
            "named_records": names["records"], "ambiguous_names": names["ambiguous"],
            "required_named_ids": named_ids,
            "missing_visible_named_ids": [cid for cid in named_ids if cid not in visible_ids],
            "calibration_requirements": families if convert else [],
            "calibration_scope": "all_explicitly_named_records" if named_ids else "candidate_checks_not_all_required",
            "calibration_evidence": calibration, "missing_calibration": calibration_missing,
            "attribution_limitations": attribution_evidence, "missing_attribution_limitations": missing_attribution,
            "scope": "registry_text_selection_not_scientific_validation"}


def apply_selection_contract(context, selected_ids):
    """Apply a narrow policy to a *valid* model selection, keeping raw IDs intact."""
    contract = selection_contract(context)
    effective = list(selected_ids)
    reason = None
    if contract["intent"] in {"registry_lookup", "registry_comparison", "physical_conversion", "registry_attribution_limitations"}:
        if contract["ambiguous_names"]:
            effective, reason = [], "ambiguous_exact_name"
        elif contract["missing_visible_named_ids"]:
            effective, reason = [], "incomplete_named_context"
        elif contract["intent"] == "physical_conversion" and any(
                row["concept_id"] in (contract["required_named_ids"] or selected_ids)
                for row in contract["missing_calibration"]):
            effective, reason = [], "missing_explicit_dimensional_calibration"
        elif contract["intent"] == "registry_attribution_limitations":
            if contract["missing_attribution_limitations"]:
                effective, reason = [], "missing_explicit_attribution_limitation"
            else:
                effective = list(contract["required_named_ids"])
                if set(effective) != set(selected_ids):
                    reason = "explicit_registry_attribution_limitation"
        elif contract["intent"] in {"registry_lookup", "registry_comparison"}:
            effective = list(contract["required_named_ids"])
            if set(effective) != set(selected_ids):
                reason = "complete_exact_named_registry_scope"
    changed = set(effective) != set(selected_ids)
    return effective, {"version": POLICY_VERSION, "applied": True, "changed": changed,
                       "reason": reason, "contract": contract,
                       "model_selected_ids": list(selected_ids), "effective_ids": effective}
