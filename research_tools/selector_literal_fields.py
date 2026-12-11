"""Opt-in v3: owner-aware absence guards and exact literal registry locators.

Frozen v11.1 and the v2 depiction adapter remain byte-for-byte unchanged. These
rules interpret bounded, whole-query grammars and preserve exact source excerpts.
They do not infer missing data, author identity, scientific validity, or topology
from an image-reference match. No case IDs, expected labels, or scores are inputs.
"""
from __future__ import annotations

import json
import re

from research_tools import selector_referent_matching as prior
from research_tools import selector_literal_relations as spatial
from research_tools import keum_v22_selector as locators

VERSION = "literal_subject_fields_and_locators.v3-development"
_QUOTES = str.maketrans('', '', '"«»“”')
_BAD_FACT = re.compile(r"\b(?:not|no|unknown|missing|perhaps|possibly|allegedly|unverified|не|нет|неизвест\w*|отсутств\w*|возможно|якобы)\b", re.I)
_STATUS_TEXT = re.compile(r"\b(?:scientific\s+(?:validity|accuracy)\s+(?:(?:is\s+)?(?:not\s+established|unverified)|has\s+not\s+been\s+established)|научная\s+достоверность\s+не\s+установлена)\b", re.I)
_ENTRY = "<entry>"
_AUTHOR_QUESTIONS = (
    r"кто\s+автор\s+(?:(?:диаграммы|рисунка|записи)\s+)?<entry>",
    r"who\s+authored\s+(?:the\s+)?(?:(?:diagram|drawing|entry)\s+)?<entry>",
    r"who\s+is\s+the\s+author\s+of\s+(?:the\s+)?(?:(?:diagram|drawing|entry)\s+)?<entry>",
)
_STATUS_QUESTIONS = (
    r"что\s+сказано\s+о\s+научном\s+статусе\s+<entry>\s+в\s+(?:реестре|каталоге)",
    r"what\s+does\s+the\s+(?:registry|catalog|catalogue)\s+say\s+about\s+the\s+scientific\s+status\s+of\s+<entry>",
)
_PAGE_QUESTIONS = (
    r"(?:найди|найдите|покажи|покажите)\s+(?:карточку|запись)\s+<entry>\s+на\s+(?:печатной\s+)?странице\s+(?P<page>\d+)",
    r"(?:find|locate|show)\s+(?:the\s+)?<entry>\s+(?:entry|card|record)\s+on\s+(?:printed\s+)?page\s+(?P<page>\d+)",
    r"(?:find|locate|show)\s+(?:the\s+)?(?:entry|card|record)\s+<entry>\s+on\s+(?:printed\s+)?page\s+(?P<page>\d+)",
)
_UNIT_FORMS = {
    "миллиметрах": r"(?:мм|mm|millimet(?:er|re)s?)",
    "сантиметрах": r"(?:см|cm|centimet(?:er|re)s?)",
    "метрах": r"(?:м|m|met(?:er|re)s?)",
    "миллиметры": r"(?:мм|mm|millimet(?:er|re)s?)",
}
_CALIBRATION_QUESTION = re.compile(
    r"чему\s+равна\s+(?:одна|1)\s+единица\s+шкалы\s+<entry>\s+в\s+(?P<unit>миллиметрах|сантиметрах|метрах|миллиметры)", re.I)
_RU_DRAWING = re.compile(
    r"(?P<verb>найди|найдите|покажи|покажите)\s+(?P<kind>рисунок|диаграмму|символ)\s+с\s+(?P<predicate>.+)", re.I)
_DIAMOND_FORMS = re.compile(r"\b(?:ромб|ромба|ромбу|ромбом|ромбе)\b", re.I)


def clauses(description):
    return [value.strip() for value in re.split(r"(?<=[.!?;])\s+|\n+", description) if value.strip()]


def exact_named_query(context, contract):
    ids = contract["required_named_ids"]
    if len(ids) != 1 or contract["ambiguous_names"] or contract["missing_visible_named_ids"]:
        return None, None
    rows = {row["id"]: row for row in spatial.visible_records(context)}
    row = rows.get(ids[0])
    if row is None:
        return None, None
    query = context["query"].translate(_QUOTES).strip().rstrip('.!?').strip()
    label = row["label"].translate(_QUOTES)
    # Matching names has already used complete label tokens. Reject multiple
    # occurrences and preserve every non-name token for whole-query validation.
    expression = re.compile(r"(?<!\w)" + re.escape(label) + r"(?!\w)", re.I)
    if len(list(expression.finditer(query))) != 1:
        return None, None
    return expression.sub(_ENTRY, query), row


def explicit_measurement_absence(description, label):
    """Only a direct absence statement naming the requested owner is used."""
    name = re.escape(label)
    patterns = (
        rf"(?:no|missing)\s+measurements?\s+(?:of|for)\s+{name}(?:\s+(?:are\s+)?(?:supplied|provided|available))?[.!]?",
        rf"измерени[йя]\s+{name}\s+(?:нет|не\s+(?:приведено|приведены|представлены))[.!]?",
    )
    return [sentence for sentence in clauses(description)
            if any(re.fullmatch(pattern, sentence, re.I) for pattern in patterns)]


def literal_author(description, label):
    escaped = re.escape(label)
    patterns = (
        rf"автор\s+(?:(?:диаграммы|рисунка|записи)\s+)?{escaped}\s*:\s*(?P<author>[^:;.!?]+)[.!]?",
        rf"author\s+of\s+(?:the\s+)?{escaped}\s+(?:diagram|drawing|entry)\s*:\s*(?P<author>[^:;.!?]+)[.!]?",
        rf"author\s+of\s+(?:the\s+)?(?:diagram|drawing|entry)\s+{escaped}\s*:\s*(?P<author>[^:;.!?]+)[.!]?",
    )
    result = []
    for sentence in clauses(description):
        if _BAD_FACT.search(sentence):
            continue
        for pattern in patterns:
            match = re.fullmatch(pattern, sentence, re.I)
            if match and re.fullmatch(r"[^\W\d_]+(?:[ -][^\W\d_]+){1,5}", match['author'].strip()):
                result.append({"excerpt": sentence, "author_text": match['author'].strip()})
                break
    return result


def calibration_support(description, label, unit_pattern):
    support = []
    for sentence in clauses(description):
        if _BAD_FACT.search(sentence) or not re.search(re.escape(label), sentence, re.I):
            continue
        pattern = rf"(?:^|\W)1\s+(?:условная\s+)?единица\s*=\s*(\d+(?:[.,]\d+)?)\s*{unit_pattern}(?!\w)"
        if re.search(pattern, sentence, re.I):
            support.append(sentence)
    return support


def named_page_support(description, label, requested_page):
    """A bare page field or a field explicitly attached to this entry only."""
    pattern = (rf"(?:{re.escape(label)}\s*[.:—-]?\s*)?"
               rf"(?:printed\s+page|page|печатная\s+страница|страница)\s*[:№]?\s*"
               rf"{re.escape(requested_page)}[.!]?")
    return [sentence for sentence in clauses(description)
            if re.fullmatch(pattern, sentence, re.I)]


def additional_russian_relation(context, baseline_contract):
    """Parse one RU instrumental drawing frame, preserving roles and modifiers."""
    if baseline_contract['requested_fields']:
        return None
    match = _RU_DRAWING.fullmatch(context.get('query', '').strip().rstrip('.!?').strip())
    if not match:
        return None
    normalize = lambda value: _DIAMOND_FORMS.sub('diamond', value)
    wanted = spatial.predicate(normalize(match['predicate']), statement=False)
    if wanted is None or wanted['relation'] != 'inside' or not wanted['affirmed']:
        return None
    wanted['framing_terms'] = []
    literal_matches, depiction_matches, records = [], [], []
    for row in spatial.visible_records(context):
        support, depictions, conflicts, uncertain = [], [], [], []
        for sentence in clauses(row['description']):
            parsed_text = normalize(sentence)
            fact = spatial.predicate(parsed_text)
            if spatial._satisfies(fact, wanted):
                support.append(sentence)
            elif fact and spatial._opposes(fact, wanted):
                conflicts.append(sentence)
            elif fact is None and (set(spatial.tokens(parsed_text)) & (spatial._NEGATION | spatial._UNCERTAIN)):
                normalized = {spatial._ALIASES.get(word, word) for word in spatial.tokens(parsed_text)}
                if set(wanted['subject']) <= normalized:
                    uncertain.append(sentence)
            depiction = prior.depiction(parsed_text)
            if depiction and spatial._satisfies({**depiction, 'relation': 'inside'}, wanted):
                depictions.append(sentence)
        blocked = bool(conflicts or uncertain)
        if support and not blocked:
            literal_matches.append(row['id'])
        if depictions and not blocked:
            depiction_matches.append(row['id'])
        records.append({'concept_id': row['id'], 'literal_support': support,
                        'depiction_support': depictions, 'conflicts': conflicts,
                        'unresolved_subject_scope': uncertain})
    if len(literal_matches) == 1:
        ids, kind = literal_matches, 'literal_relation'
    elif literal_matches:
        ids, kind = [], 'none'
    elif len(depiction_matches) == 1:
        ids, kind = depiction_matches, 'depiction_referent'
    else:
        ids, kind = [], 'none'
    return {'request': wanted, 'records': records, 'effective_ids': ids,
            'selection_evidence_kind': kind, 'topology_asserted': kind == 'literal_relation',
            'normalization': 'explicit instrumental drawing frame and diamond inflection aliases; original excerpts retained'}


def apply_policy(context, raw_ids):
    ids, policy = prior.apply_policy(context, raw_ids)
    contract = policy['locator_policy']['baseline_policy']['contract']
    normalized_query, row = exact_named_query(context, contract)
    reason, evidence = None, None
    spatial_result = additional_russian_relation(context, contract)
    if spatial_result is not None:
        ids = spatial_result['effective_ids']
        reason, evidence = 'literal_instrumental_drawing_request', spatial_result
        policy = {**policy, 'selection_evidence_kind': spatial_result['selection_evidence_kind'],
                  'topology_asserted': spatial_result['topology_asserted']}
    elif row is not None:
        fields = {item['field'] for item in contract['requested_fields']}
        absent = explicit_measurement_absence(row['description'], row['label'])
        page = next((match for expression in _PAGE_QUESTIONS
                     if (match := re.fullmatch(expression, normalized_query, re.I))), None)
        calibration = _CALIBRATION_QUESTION.fullmatch(normalized_query)
        if absent and any(field.startswith('measured_') for field in fields):
            ids, reason = [], 'explicit_absence_for_requested_measurement_owner'
            evidence = {'concept_id': row['id'], 'absence_statements': absent}
        elif page is not None and fields <= {'printed_page'}:
            support = named_page_support(row['description'], row['label'], page['page'])
            ids, reason = ([row['id']] if support else []), 'exact_named_subject_and_printed_page'
            evidence = {'concept_id': row['id'], 'requested_page': page['page'], 'literal_page_support': support}
        elif calibration is not None and not fields:
            support = calibration_support(row['description'], row['label'], _UNIT_FORMS[calibration['unit'].lower()])
            ids, reason = ([row['id']] if support else []), 'literal_dimensional_calibration_required'
            evidence = {'concept_id': row['id'], 'requested_unit': calibration['unit'], 'literal_support': support}
        elif fields <= {'origin_author'} and any(re.fullmatch(expression, normalized_query, re.I) for expression in _AUTHOR_QUESTIONS):
            support = literal_author(row['description'], row['label'])
            # Different explicitly recorded authors remain an unresolved attribution.
            authors = {item['author_text'].casefold() for item in support}
            ids, reason = ([row['id']] if len(authors) == 1 else []), 'literal_named_registry_author'
            evidence = {'concept_id': row['id'], 'literal_support': support,
                        'external_author_identity_verified': False}
        elif not fields and any(re.fullmatch(expression, normalized_query, re.I) for expression in _STATUS_QUESTIONS):
            support = [sentence for sentence in clauses(row['description']) if _STATUS_TEXT.search(sentence)]
            ids, reason = ([row['id']] if support else []), 'literal_named_editorial_status'
            evidence = {'concept_id': row['id'], 'literal_support': support,
                        'scientific_validity_assessed': False}
    return ids, {**policy, 'version': VERSION,
                 'prior_adapter_version': prior.VERSION,
                 'prior_adapter_ids': policy['effective_ids'],
                 'prior_adapter_reason': policy['reason'],
                 'effective_ids': ids, 'reason': reason or policy['reason'],
                 'additional_rule_applied': reason is not None,
                 'additional_rule_evidence': evidence,
                 'changed_from_prior_adapter': set(ids) != set(policy['effective_ids']),
                 'scientific_validation': False,
                 'evaluation_role': 'exposed_development_regression_after_first_sealed_evaluation'}


def render(context, raw_ids):
    ids, policy = apply_policy(context, raw_ids)
    by_id = {row['concept_id']: row for row in spatial.evidence(context)}
    selected = [by_id[key] for key in ids]
    text = '\n'.join(f'{row["label"]} [{row["concept_id"]}]: {row["excerpt"]}' for row in selected)
    qualified = policy['selection_evidence_kind'] == 'depiction_referent'
    if qualified:
        text += ('\nПодобрана запись с указанными изображёнными объектами. Их пространственное отношение в описании явно не установлено.'
                 if re.search(r'[А-Яа-яЁё]', context.get('query', '')) else
                 '\nThe record matches the depicted objects. Their spatial relationship is not explicitly established by its description.')
    elif not selected:
        text = 'The supplied descriptions do not contain unambiguous literal support for the requested fields.'
    return {'answer': text, 'evidence': selected, 'effective_concept_ids': ids,
            'selection_policy': policy, 'answer_status': 'qualified_registry_match' if qualified
            else 'policy_grounded_selection' if selected else 'insufficient_evidence'}


def answer(context, selector=None):
    original = spatial.grounded_answer(context, selector)
    if original['selection_status'] not in spatial.VALID_SELECTION:
        return {**original, 'extension_applied': False, 'extension_version': VERSION}
    return {**original, **render(context, original['selected_concept_ids']),
            'extension_applied': True, 'extension_version': VERSION}
