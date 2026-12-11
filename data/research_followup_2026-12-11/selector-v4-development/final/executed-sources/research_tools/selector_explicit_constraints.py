"""Opt-in v4: filter competing named records by explicit conjunctive evidence.

This development adapter does not modify frozen policies or their results. It
adds a bounded RU/EN grammar for named numerical fields, printed-page metadata,
literal attribution, and directed spatial statements. Matching candidate names
do not establish facts: every requested fact must occur in the description and
belong to the requested subject. All candidates are evaluated independently.

This is a text-evidence filter, not an unrestricted natural-language reasoner,
an author-identity service, an LLM, or scientific/physical validation. Unknown
constraints in a competing-name request cause abstention; unrelated requests
keep the earlier adapter. No test IDs, labels, expected results, or scores are
read by this module.
"""
from __future__ import annotations

import re
import unicodedata

from research_tools import selector_literal_fields as prior

VERSION = "explicit_conjunctive_record_constraints.v4-development"
spatial = prior.spatial
_QUOTES = str.maketrans('', '', '\"«»“”')
_BAD = re.compile(
    r"\b(?:not|no|without|unknown|missing|absent|unidentified|unverified|if|might|could|may|would|"
    r"perhaps|possibly|possible|hypothetical|proposed|proposes|plan|planned|future|will|"
    r"не|нет|без|неизвест\w*|отсутств\w*|если|может|мог\w*|возмож\w*|предлож\w*|"
    r"план\w*|будущ\w*|будет|быть\s+может|предполож\w*)\b", re.I)
_FIELD = {
    'diameter': r'(?:diameter|диаметр(?:а|ом)?)',
    'radius': r'(?:radius|радиус(?:а|ом)?)',
    'frequency': r'(?:frequency|частот(?:а|ы|у|ой))',
}
_LENGTH_UNIT = r'(?:nm|um|µm|μm|mm|cm|m|km|nanomet(?:er|re)s?|micromet(?:er|re)s?|millimet(?:er|re)s?|centimet(?:er|re)s?|met(?:er|re)s?|нм|мкм|мм|см|м|км)'
_FREQUENCY_UNIT = r'(?:[kmg]?hz|hertz|[кмг]?гц|герц(?:а|ев)?)'
_NUMBER = r'(?<![\w.])\d+(?:[.,]\d+)?(?:[eE][+-]?\d+)?'
_TYPE = r'(?:specimen|sample|crystal|oscillator|generator|circuit|ring|grain|model|diagram|drawing|node|sector|plate|capsule|shell|образ(?:ец|ца)|кристалл(?:а)?|осциллятор(?:а)?|генератор(?:а)?|контур(?:а)?|кольц(?:о|а)|зерн(?:о|а)|модел(?:ь|и)|рисун(?:ок|ка)|уз(?:ел|ла)|сектор(?:а)?|пластин(?:а|ы)|капсул(?:а|ы)|оболочк(?:а|и))'
_PAGE = re.compile(r'\b(?:printed\s+page|печатн(?:ая|ой|ую)\s+страниц(?:а|е|ы|у))\s*[:№]?\s*(\d+)\b', re.I)
_EXACT = re.compile(r'\b(?:exact\s+name|точн(?:ым|ое)\s+имен(?:ем|я))\b', re.I)
_RELATIONS = {
    'to the left of': 'left', 'to the right of': 'right', 'above': 'above', 'below': 'below',
    'inside': 'inside', 'within': 'inside', 'outside': 'outside',
    'слева от': 'left', 'справа от': 'right', 'над': 'above', 'ниже': 'below',
    'внутри': 'inside', 'снаружи': 'outside', 'вне': 'outside',
}
_RELATION = re.compile(r'\b(' + '|'.join(map(re.escape, _RELATIONS)) + r')\b', re.I)
_COPULA = re.compile(r'\s+(?:(?:is|are|lies|sits|located|positioned|drawn|shown|depicted|находится|расположен(?:а|о)?|показан(?:а|о)?|нарисован(?:а|о)?|изображ[её]н(?:а|о)?)\s*)+$', re.I)
_ALIASES = {
    'a': '', 'an': '', 'the': '',
    'шар': 'ball', 'шара': 'ball', 'шаром': 'ball',
    'круг': 'circle', 'круга': 'circle', 'кругом': 'circle',
    'квадрат': 'square', 'квадрата': 'square', 'квадратом': 'square',
    'кольцо': 'ring', 'кольца': 'ring', 'кольцом': 'ring',
    'сердечник': 'core', 'сердечника': 'core', 'оболочка': 'shell', 'оболочки': 'shell',
}
_REQUEST_PREFIX = re.compile(
    r'^(?:(?:which\s+description\s+confirms|find\s+evidence|confirm)\s+that\s+|'
    r'(?:какое\s+описание\s+подтверждает|найдите\s+подтверждение\s+того|подтвердите),?\s+что\s+)', re.I)
_UNSUPPORTED = re.compile(
    r'\b(?:confidence|interval|uncertainty|formula|equation|experimental|proof|category|date|year|'
    r'accuracy|error|temperature|pressure|mass|height|length|width|speed|density|'
    r'доверительн\w*|интервал\w*|погрешност\w*|формул\w*|уравнен\w*|эксперимент\w*|'
    r'доказательств\w*|категори\w*|дат[ауы]|год[ау]?|точност\w*|температур\w*|давлен\w*|'
    r'масс[аыу]|высот\w*|длин[аыу]|ширин\w*|скорост\w*|плотност\w*)\b', re.I)


def normalized(text):
    return unicodedata.normalize('NFKC', str(text)).translate(_QUOTES).casefold().replace('ё', 'е').strip()


def word_match(name, text):
    return bool(re.search(r'(?<![\w-])' + re.escape(normalized(name)) + r'(?![\w-])', normalized(text)))


def statements(text):
    # Decimal points are not sentence boundaries. Preserve the exact excerpt.
    return [s.strip() for s in re.split(r'(?<=[.!?;])\s+|\n+', text) if s.strip()]


def names_in_query(context):
    names = {row['label'] for row in spatial.visible_records(context)
             if row.get('label') and word_match(row['label'], context.get('query', ''))}
    # A longer exact name supersedes its strict token-prefix; it is not truncated.
    return sorted((name for name in names if not any(
        normalized(name) != normalized(other) and word_match(name, other) for other in names)), key=normalized)


def author_requested(query, subject):
    text = query.translate(_QUOTES).strip().rstrip('.!?')
    patterns = (
        r'\b(?:authored|created)\s+by\s+(?P<author>[^,.;]+)$',
        r'\bby\s+(?P<author>[^,.;]+)$',
        r'\bавтор\s+котор(?:ой|ого)\s*[—:-]\s*(?P<author>[^,.;]+)$',
        r'\bавтора\s+(?P<author>[^,.;]+)$',
        r'\bdescription\s+of\s+(?P<author>[^,.;]+?)[’\']s\s+(?:model|ring)\b',
        re.escape(subject) + r'\s+(?P<author>[А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+)\s+с\s+печатной\s+страницы',
    )
    for pattern in patterns:
        match = re.search(pattern, text, re.I if 'А-Я' not in pattern else 0)
        if match:
            value = match['author'].strip()
            if re.fullmatch(r'[^\W\d_]+(?:[ -][^\W\d_]+){1,4}', value):
                return value
    return None


def russian_forms(word):
    """Surface-form comparison only; never assert verified person identity."""
    value = normalized(word)
    forms = {value}
    if not re.fullmatch(r'[а-я]+', value):
        return forms
    if value.endswith('ская'):
        forms |= {value[:-2] + ending for ending in ('ой', 'ую')}
    elif value.endswith('а'):
        forms |= {value[:-1] + ending for ending in ('ы', 'и', 'е', 'у', 'ой', 'ою')}
    elif value.endswith('я'):
        forms |= {value[:-1] + ending for ending in ('и', 'е', 'ю', 'ей')}
    elif value.endswith('й'):
        forms |= {value[:-1] + ending for ending in ('я', 'ю', 'ем', 'е')}
    elif value[-1] not in 'аеёиоуыэюяь':
        forms |= {value + ending for ending in ('а', 'у', 'ом', 'ым', 'е')}
        if value.endswith('ел'):
            forms |= {value[:-2] + 'л' + ending for ending in ('а', 'у', 'ом', 'е')}
    return forms


def author_matches(recorded, requested):
    left = normalized(recorded).split()
    right = normalized(requested).split()
    return len(left) == len(right) and all(b in russian_forms(a) for a, b in zip(left, right))


def author_evidence(description, subject, wanted):
    name = re.escape(normalized(subject))
    owner = rf'(?:the\s+)?(?:{_TYPE}\s+)?{name}(?:\s+{_TYPE})?'
    person = r'(?P<author>[^:;,.!?—]+?)'
    patterns = (
        rf'^{person}\s+(?:is\s+the\s+author\s+of\s+|authored\s+|created\s+){owner}(?:\b|$)',
        rf'^{owner}\s+(?:was\s+)?(?:authored|created)\s+by\s+{person}[.!]?$',
        rf'^(?:the\s+)?author\s+of\s+{owner}\s*(?:is|:)\s*{person}[.!]?$',
        rf'^{person}\s*[—:-]\s*автор\s+{owner}(?:\b|$)',
        rf'^автор\s+{owner}\s*[—:-]\s*{person}[.!]?$',
    )
    evidence = []
    for clause in statements(description):
        if _BAD.search(clause):
            continue
        for pattern in patterns:
            match = re.search(pattern, normalized(clause), re.I)
            if match:
                recorded = match['author'].strip()
                if author_matches(recorded, wanted):
                    evidence.append({'excerpt': clause, 'recorded_author': recorded,
                                     'requested_author': wanted, 'identity_verified': False,
                                     'surface_inflection_used': normalized(recorded) != normalized(wanted)})
                break
    return evidence


def printed_pages(description):
    result = []
    for clause in statements(description):
        text = normalized(clause)
        # A page is record metadata only in the leading provenance position.
        # A reference to another page in a sentence is not that provenance.
        match = re.match(r'^(?:на\s+)?(?:printed\s+page|печатн(?:ая|ой)\s+страниц(?:а|е))\s*[:№]?\s*(\d+)\b', text)
        if match and not _BAD.search(clause):
            result.append({'page': int(match[1]), 'excerpt': clause})
    return result


def measurement_evidence(description, subject, field):
    name = re.escape(normalized(subject))
    owner = rf'(?:the\s+)?(?:{_TYPE}\s+)?{name}(?:\s+{_TYPE})?'
    wanted = _FIELD[field]
    unit = _FREQUENCY_UNIT if field == 'frequency' else _LENGTH_UNIT
    result, previous_owner = [], False
    for sentence in statements(description):
        text = normalized(sentence)
        # Only the immediately preceding explicit owner can license this/its.
        has_owner = word_match(subject, sentence)
        parts = re.split(r'\s+and\s+|,\s*а\s+', text)
        coordinated_owner = False
        for index, part in enumerate(parts):
            if _BAD.search(part):
                continue
            if index == 0:
                # The first coordinated quantity can establish the owner of a
                # different second quantity; it must itself be explicitly owned.
                all_fields = '(?:' + '|'.join(_FIELD.values()) + ')'
                coordinated_owner = bool(re.search(rf'\b{all_fields}\s+(?:(?:of|for|колебаний)\s+)*{owner}(?![\w-])', part, re.I))
                coordinated_owner |= bool(re.match(rf'^{owner}\s+(?:has\b|operates\b|oscillates\b|имеет\b)', part, re.I))
            f = re.search(r'\b' + wanted + r'\b', part)
            if f is None:
                continue
            number = re.search(_NUMBER + r'\s*' + unit + r'(?!\w)', part[f.end():], re.I)
            if number is None:
                continue
            before_value = part[:f.end() + number.start()]
            direct = bool(re.search(rf'\b{wanted}\s+(?:(?:of|for|колебаний)\s+)*(?:{owner})(?![\w-])', before_value, re.I))
            direct |= bool(re.match(rf'^(?:у\s+)?{owner}\s+(?:has\b|operates\b|oscillates\b|имеет\b|диаметр\b|радиус\b|частот\w*\b)', part, re.I))
            anaphor = bool(re.search(rf'\b{wanted}\s+(?:(?:of\s+)?(?:this\s+{_TYPE}|it)|этого\s+{_TYPE}|его|ее)\b', before_value, re.I))
            anaphor |= bool(re.match(rf'^(?:this\s+{_TYPE}|its|его|ее)\b', part, re.I))
            coordinate = bool(re.fullmatch(rf'(?:(?:an?|its|oscillation)\s+)*{wanted}\s+(?:(?:of|is|equals|его|ее|колебаний|равна|равен|составляет)\s*)*', before_value, re.I))
            owned = direct or (previous_owner and anaphor) or (index > 0 and coordinated_owner and coordinate)
            if owned:
                result.append({'excerpt': sentence, 'field': field,
                               'literal_value': number[0], 'subject': subject,
                               'owner_binding': 'explicit' if direct else 'immediate_unambiguous_anaphor'})
        # A sentence about another named object does not preserve old discourse.
        quoted = re.findall(r'[«“\"]([^»”\"]+)[»”\"]', sentence)
        definite_anchor = bool(re.search(rf'(?:(?:authored|created)\s+|author\s+of\s+|автор\s+){owner}[.!]?$', text, re.I))
        definite_anchor |= bool(re.fullmatch(rf'{owner}[.!]?', text, re.I))
        previous_owner = has_owner and definite_anchor and not any(normalized(x) != normalized(subject) for x in quoted)
    return result


def role(phrase):
    original = _COPULA.sub('', phrase.translate(_QUOTES).strip(' ,.:;!?'))
    raw_words = re.findall(r'[^\W_]+(?:-[^\W_]+)*', original)
    proper_name = any(word[0].isupper() and normalized(word) not in ('a', 'an', 'the')
                      and not re.fullmatch(_TYPE, word, re.I) for word in raw_words)
    text = normalized(original)
    words = re.findall(r'[^\W_]+(?:-[^\W_]+)*', text)
    words = [_ALIASES.get(word, word) for word in words]
    words = [word for word in words if word]
    # Named typed participants compare by the same name; retain every modifier.
    if len(words) >= 2 and proper_name:
        words = [word for word in words if not re.fullmatch(_TYPE, word, re.I)]
    return tuple(words) if 1 <= len(words) <= 5 else None


def relation_statement(text, *, requested=False):
    original = text
    text = text.translate(_QUOTES).strip().rstrip('.!?;')
    if _BAD.search(text):
        return None
    if requested:
        text = _REQUEST_PREFIX.sub('', text)
    depiction = bool(re.search(r'\b(?:drawing|diagram|depicts?|drawn|showing|рисунок|рисунке|рисунка|изображает|нарисован\w*)\b', text, re.I))
    # Remove explicit location frames without erasing their physical/drawn scope.
    text = re.sub(r'^(?:in\s+the\s+(?:physical\s+\S+\s+model|(?:completed\s+)?device|assembled\s+instrument)|в\s+(?:физической\s+модели\s+\S+|устройстве|собранном\s+приборе|готовом\s+устройстве))\s*,?\s*', '', text, flags=re.I)
    if ':' in text:
        text = text.rsplit(':', 1)[1].strip()
    for pattern in (r'^.*?\b(?:that\s+depicts|depicts|showing)\s+',
                    r'^.*?\b(?:на\s+котором\s+изображ[её]н|изображает|где)\s+'):
        text = re.sub(pattern, '', text, flags=re.I)
    matches = list(_RELATION.finditer(text))
    if len(matches) != 1:
        return None
    match = matches[0]
    left, right = role(text[:match.start()]), role(text[match.end():])
    if left is None or right is None or left == right:
        return None
    return {'subject': left, 'object': right, 'relation': _RELATIONS[match[1].casefold()],
            'depiction': depiction, 'excerpt': original}


def contract(context):
    query = context.get('query', '')
    names = names_in_query(context)
    names = list({normalized(name): name for name in names}.values())
    fields = [key for key, pattern in _FIELD.items() if re.search(r'\b' + pattern + r'\b', query, re.I)]
    pages = [int(x[1]) for x in _PAGE.finditer(query)]
    wanted_relation = relation_statement(query, requested=True) if _RELATION.search(query) else None
    exact = bool(_EXACT.search(query))
    if len(names) != 1 or not (fields or pages or wanted_relation or exact or re.search(r'\b(?:author\w*|автор\w*|by)\b|[’\']s\s+model|[А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+\s+с\s+печатной', query)):
        return None
    subject = names[0]
    author = author_requested(query, subject)
    unsupported = sorted(set(m[0] for m in _UNSUPPORTED.finditer(query)))
    if re.search(r'\b(?:author\w*|автор\w*|by)\b', query, re.I) and not author:
        unsupported.append('unparsed_author')
    if len(set(pages)) > 1:
        unsupported.append('multiple_printed_pages')
    if _RELATION.search(query) and wanted_relation is None:
        unsupported.append('unparsed_directed_relation')
    return {'subject': subject, 'fields': fields, 'printed_page': pages[0] if pages else None,
            'author': author, 'exact_name': exact, 'relation': wanted_relation,
            'depiction_requested': bool(wanted_relation and wanted_relation['depiction']),
            'unsupported_requirements': unsupported}


def apply_policy(context, raw_ids):
    baseline_ids, baseline = prior.apply_policy(context, raw_ids)
    wanted = contract(context)
    old_contract = baseline['locator_policy']['baseline_policy']['contract']
    # Complete older grammars (including formulas, confidence bounds and the
    # qualified drawing fallback) keep their original interpretation.
    handled = baseline['additional_rule_applied'] or baseline['selection_evidence_kind'] != 'existing_registry_policy'
    if wanted is None or handled or (wanted['unsupported_requirements'] and not old_contract['ambiguous_names']):
        return baseline_ids, {**baseline, 'version': VERSION, 'prior_adapter_version': prior.VERSION,
                              'generic_rule_applied': False, 'generic_contract': wanted}
    records, accepted = [], []
    for row in spatial.visible_records(context):
        support = {'fields': {}, 'author': [], 'page': [], 'relation': []}
        failures = list(wanted['unsupported_requirements'])
        if normalized(row['label']) != normalized(wanted['subject']):
            failures.append('record_name_mismatch')
        if not word_match(wanted['subject'], row['description']):
            failures.append('subject_not_explicit_in_description')
        for field in wanted['fields']:
            support['fields'][field] = measurement_evidence(row['description'], wanted['subject'], field)
            if not support['fields'][field]:
                failures.append('missing_owned_' + field)
            if any(_BAD.search(sentence) and word_match(wanted['subject'], sentence)
                   and re.search(r'\b' + _FIELD[field] + r'\b', sentence, re.I)
                   for sentence in statements(row['description'])):
                failures.append('unresolved_or_conflicting_owned_' + field)
        if wanted['author']:
            support['author'] = author_evidence(row['description'], wanted['subject'], wanted['author'])
            if not support['author']:
                failures.append('missing_literal_author_attribution')
        if wanted['printed_page'] is not None:
            support['page'] = printed_pages(row['description'])
            if {x['page'] for x in support['page']} != {wanted['printed_page']}:
                failures.append('printed_page_provenance_mismatch')
        if wanted['relation']:
            for sentence in statements(row['description']):
                fact = relation_statement(sentence)
                if fact and all(fact[key] == wanted['relation'][key] for key in ('subject', 'object', 'relation')):
                    if wanted['depiction_requested'] or not fact['depiction']:
                        support['relation'].append(fact)
            if not support['relation']:
                failures.append('missing_directed_relation_in_requested_scope')
            if any(_BAD.search(sentence) and word_match(wanted['subject'], sentence)
                   and _RELATION.search(sentence) for sentence in statements(row['description'])):
                failures.append('unresolved_or_conflicting_directed_relation')
        if wanted['exact_name'] and not wanted['fields'] and not wanted['author']:
            matching = [x for x in statements(row['description']) if word_match(wanted['subject'], x) and not _BAD.search(x)]
            if not matching:
                failures.append('no_affirmative_description_of_named_record')
        records.append({'concept_id': row['id'], 'accepted': not failures,
                        'failures': failures, 'support': support})
        if not failures:
            accepted.append(row['id'])
    topology = bool(accepted and wanted['relation'] and not wanted['depiction_requested'])
    kind = ('depiction_referent' if accepted and wanted['depiction_requested'] else
            'literal_relation' if topology else 'literal_conjunctive_fields' if accepted else 'none')
    return accepted, {**baseline, 'version': VERSION, 'prior_adapter_version': prior.VERSION,
                      'prior_adapter_ids': baseline_ids, 'generic_rule_applied': True,
                      'generic_contract': wanted, 'generic_evidence': records,
                      'effective_ids': accepted, 'reason': 'conjunction_of_owned_literal_constraints',
                      'selection_evidence_kind': kind, 'topology_asserted': topology,
                      'scientific_validation': False, 'author_identity_verified': False,
                      'production_policy_promoted': False,
                      'evaluation_role': 'exposed_development_regression_after_second_sealed_evaluation'}


def render(context, raw_ids):
    ids, policy = apply_policy(context, raw_ids)
    by_id = {row['concept_id']: row for row in spatial.evidence(context)}
    evidence = [by_id[key] for key in ids]
    answer_text = '\n'.join(f'{row["label"]} [{row["concept_id"]}]: {row["excerpt"]}' for row in evidence)
    if policy['selection_evidence_kind'] == 'depiction_referent':
        answer_text += ('\nThe description identifies a drawing; physical topology is not established by that depiction.')
    if not evidence:
        answer_text = 'The supplied descriptions do not establish all requested literal constraints for the same subject.'
    return {'answer': answer_text, 'evidence': evidence, 'effective_concept_ids': ids,
            'selection_policy': policy, 'answer_status': 'qualified_registry_match'
            if policy['selection_evidence_kind'] == 'depiction_referent' else
            'policy_grounded_selection' if evidence else 'insufficient_evidence'}


def answer(context, selector=None):
    original = spatial.grounded_answer(context, selector)
    if original['selection_status'] not in spatial.VALID_SELECTION:
        return {**original, 'extension_applied': False, 'extension_version': VERSION}
    return {**original, **render(context, original['selected_concept_ids']),
            'extension_applied': True, 'extension_version': VERSION}
