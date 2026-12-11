"""Conservative, inspectable contracts for extractive registry answers.

This module knows labels and descriptions, not evaluation cases or gold IDs.
It can complete an unambiguous request to quote named records, and refuse a
selection when a specifically requested factual field has no literal support.
Field matches are necessary textual cues, not semantic or scientific proof;
the selector still determines whether they answer the question.
"""
import math
import re
import unicodedata


POLICY_VERSION = "subject_first_registry_selection.v11.1"
SELECTOR_HINTS_VERSION = "compact_subject_and_field_hints.v5.1"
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
    stored saved wording text texts return reproduce verbatim card cards include cite
    id ids identifier identifiers
    в во из для о об по с со и или а у к на за только пожалуйста мне нам его её
    ее их этой этого эти это этот тот ту данного данной соответствующее базового
    что как какой какое какая какие именно означает означают сказано говорит
    сообщает гласит названо называется описан описана описано описаны записан
    записана записано записаны указано указаны приведено приведены запись записи
    реестр реестра реестре реестру каталог каталога каталоге каталогу описание
    описания описании определение определения понятие понятия термин термина
    термины дай дайте приведи приведите покажи покажите процитируй процитируйте
    опиши опишите объясни объясните сравни сравните сопоставь сопоставьте
    сохранённое сохраненное сохранённый сохраненный сохранённую сохраненную
    сохранённые сохраненные сохранённого сохраненного сохранённой сохраненной
    карточка карточки карточке карточку карточек текст текста тексту тексте тексты
    верни верните воспроизведи воспроизведите дословно нужна нужен нужно нужны
    идентификатор идентификаторы
""".split()) | _RUSSIAN_QUOTE_NOUNS
_COMPARE_WORDS = {"compare", "comparison", "contrast", "versus", "vs", "сравни", "сравните", "сопоставь", "сопоставьте"}
_TEXT_REQUEST_WORDS = {"quote", "quotes", "quoting", "describe", "describes", "described", "description",
                       "descriptions", "definition", "definitions", "define", "meaning", "mean", "means",
                       "recorded", "says", "state", "states", "stated", "say", "entry", "entries",
                       "процитируй", "процитируйте", "описание", "описания", "описании", "опиши", "опишите",
                       "описан", "описана", "описано", "описаны", "определение", "определения", "запись",
                       "записи", "означает", "означают", "названо", "называется", "записан", "записана",
                       "записано", "записаны", "сообщает", "гласит", "сказано", "говорит",
                       "wording", "text", "texts", "reproduce", "verbatim", "текст", "текста", "тексте",
                       "тексты", "воспроизведи", "воспроизведите", "дословно"} | _RUSSIAN_QUOTE_NOUNS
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
    # Compound electric-field units are one dimension. Neither bare volts nor
    # the metre in V/m supplies this quantity or an independent length value.
    "electric_field_strength": (r"(?:[µμumk]?V\s*/\s*m|(?:мк|м|к)?В\s*/\s*м|(?i:(?:micro|milli|kilo)?volts?\s+per\s+met(?:er|re)s?|(?:микро|милли|кило)?вольт(?:а|ов)?\s+на\s+метр))", set()),
    "mass": (r"(?:kg|g|mg|кг|г|мг|(?i:(?:micro|milli|kilo)?grams?|(?:микро|милли|кило)?грамм(?:а|ов|ах|ы)?))", {"kilogram", "kilograms", "grams", "килограммах", "килограмм", "килограмма", "килограммов"}),
    "length": (r"(?:km|cm|mm|nm|[µμu]?m|(?:мк|м|с|н|к)?м|(?i:(?:nano|micro|milli|centi|kilo)?met(?:er|re)s?|(?:нано|микро|милли|санти|кило)?метр(?:а|ов|ах|ы)?))", {"meter", "meters", "metre", "metres", "centimeter", "centimeters", "centimetre", "centimetres", "millimeter", "millimeters", "millimetre", "millimetres", "метрах", "метр", "метра", "метров", "сантиметр", "сантиметра", "сантиметров", "сантиметрах", "миллиметр", "миллиметра", "миллиметров", "миллиметрах"}),
    "energy": (r"(?:[µμumk]?J|(?:мк|м|к)?Дж|(?i:(?:micro|milli|kilo)?joules?|(?:микро|милли|кило)?джоул(?:ь|я|ей|ях|и)))", {"joule", "joules", "джоуль", "джоуля", "джоулях", "джоулей"}),
    "frequency": (r"(?:[mkMGT]?Hz|[мкМГ]?Гц|(?i:(?:milli|kilo|mega|giga)?hertz|(?:милли|кило|мега|гига)?герц(?:а|ов|ах|ы)?))", {"hertz", "герц", "герца", "герцах", "герцов"}),
    "electric_current": (r"(?:[µμumk]?A|(?:мк|м|к)?А|(?i:(?:micro|milli|kilo)?amperes?|amps?|(?:микро|милли|кило)?ампер(?:а|ов|ах|ы)?))", {"ampere", "amperes", "amp", "amps", "ампер", "ампера", "амперах", "амперы", "амперов"}),
    # A complete angle/turn-per-time unit denotes a rate. Keep its separator:
    # token sets lose '/' and miss Russian case forms such as 'в оборотах'.
    "angular_speed": (r"(?i:rpm|rps|(?:rev|rad|deg|°|об|рад|град)\s*/\s*(?:min|s|мин|с)"
                      r"|(?:rev|rad|deg|°|об|рад|град)\s+(?:[·*]\s*)?(?:min|s|мин|с)\s*(?:\^\s*[-−]\s*1|[-−]\s*1|⁻¹)"
                      r"|(?:revolutions?|rotations?|radians?|degrees?)\s+per\s+(?:minute|second)s?"
                      r"|(?:оборот(?:а|ов|ах|ы)?|радиан(?:а|ов|ах|ы)?|градус(?:а|ов|ах|ы)?)\s+(?:в|за)\s+(?:минуту|секунду))",
                      {"rpm", "rps"}),
    "angle": (r"(?:°|(?i:degrees?|градус(?:а|ов|ах|ы)?))", {"degree", "degrees", "градус", "градуса", "градусах", "градусов"}),
}
_NUMBER = r"(?<![\w.])[+-]?(?:\d+(?:[.,]\d+)?|\.\d+)(?:[eE][+-]?\d+)?"
# Do not take A from A/m², rpm from rpm/s, or m from m^2. A prefix
# of a compound unit cannot supply a different physical dimension.
_UNIT_END = (
    r"(?!\w)(?!\s*(?:[/^·*]|[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]))"
    r"(?!\s*(?i:(?:per|squared|cubed)\b|(?:each|every)\s+(?:second|minute|hour)s?\b"
    r"|на\s+(?:метр\w*|секунд\w*|час\w*|квадрат\w*|куб\w*)\b"
    r"|(?:в|за)\s+(?:(?:кажд\w*)\s+)?(?:секунд\w*|минут\w*|час\w*)\b|в\s+(?:квадрат\w*|куб\w*)\b))"
)
_DENIED_ANGULAR_VALUE = re.compile(
    # Bind the denial to a number with a complete angular-rate unit. A
    # different quantity's caveat, 'not only', or a stated bound ('not less
    # than') does not negate this rate's literal cue.
    r"(?:\b(?:not|isn['’]t|wasn['’]t|aren['’]t|weren['’]t|doesn['’]t|don['’]t|didn['’]t)\s+"
    r"(?:(?:exactly|precisely)\s+)?(?:(?:equal(?:s)?(?:\s+to)?)\s+)?(?:(?:exactly|precisely)\s+)?"
    r"|\bне\s+(?:(?:точно|ровно|в\s+точности)\s+)?"
    r"(?:(?:равн\w*|составля\w*|составил\w*)\s+)?(?:(?:точно|ровно|в\s+точности)\s+)?)"
    + _NUMBER + r"\s*(?:" + _UNIT_FAMILIES["angular_speed"][0] + r")" + _UNIT_END, re.I)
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
    "electric_field_strength": {"field", "strength", "поле", "поля", "напряженность", "напряжённость"},
    "mass": {"mass", "масса"}, "length": {"length", "distance", "длина", "расстояние"},
    "energy": {"energy", "энергия"}, "frequency": {"frequency", "частота"},
    "electric_current": {"current", "currents", "ток", "тока", "токи"},
    "angular_speed": {"speed", "velocity", "rotation", "скорость", "вращение", "вращения"},
    "angle": {"angle", "угол"},
}


def _unit_bearing_statements(description, label, family):
    unit_pattern = _UNIT_FAMILIES[family][0]
    # Case-sensitive symbols; spelled names are explicitly case-insensitive.
    pattern = re.compile(r"(" + _NUMBER + r")\s*(?:" + unit_pattern + r")" + _UNIT_END)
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


_PAGE = re.compile(
    r"\b(?:pages?|страниц[а-яё]*)(?:\s+(?:number|no\.?|номер))?\s*(?:(?:is|was|это)\s*)?[:№=]?\s*(?:\d+|[IVXLCDM]+)\b", re.I)
_FILE = re.compile(r"(?<![\w/])[-\w]+\.(?:png|jpe?g|gif|webp|svg|tiff?|pdf)\b", re.I)
_MEASUREMENTS = {
    "diameter": ("length", r"\bdiameters?\b|\bдиаметр\w*"),
    "radius": ("length", r"\bradi(?:us|i)\b|\bрадиус\w*"),
    "angle": ("angle", r"\bangles?\b|\b(?:угол|угл\w*)"),
    "length": ("length", r"\blengths?\b|\bдлин\w*"),
    "distance": ("length", r"\bdistances?\b|\bрасстояни\w*"),
    "mass": ("mass", r"\b(?:mass|weight)\b|\bмасс\w*"),
    "energy": ("energy", r"\benergy\b|\bэнерги\w*"),
    "frequency": ("frequency", r"\bfrequenc(?:y|ies)\b|\bчастот\w*"),
    "charge": ("electric_charge", r"\bcharge\b|\bзаряд\w*"),
    "current": ("electric_current", r"\bcurrents?\b|\bток(?:а|у|ом|и|ов|ах|ами)?\b"),
    "rotation_speed": ("angular_speed", r"\b(?:rotation(?:al)?|angular)\s+(?:speeds?|velocit(?:y|ies)|rates?)\b|\bскорост\w*\s+вращени\w*|\bуглов\w*\s+скорост\w*"),
    "magnetic_field": ("magnetic_flux_density", r"\b(?:magnetic[-\s]+(?:field|flux\s+density)|flux\s+density|(?:micro|milli|nano)?teslas?)\b|\b(?:магнитн\w*\s+(?:пол\w*|индукци\w*)|(?:микро|милли|нано)?тесл\w*)"),
    "electric_field": ("electric_field_strength", r"\b(?:electric(?:al)?[-\s]+field(?:\s+strength)?|volts?\s+per\s+met(?:er|re)s?)\b|\b(?:напряж[её]нност\w*\s+(?:электрическ\w*\s+)?пол\w*|электрическ\w*\s+пол\w*|вольт\w*\s+на\s+метр\w*)"),
}
_CURRENT_ADJECTIVE = re.compile(
    r"\bcurrent(?=\s+(?:(?:values?\s+of)\s+)?(?:(?:the|its|measured|calibrated|recorded|exact|numerical)\s+){0,4}(?:"
    + "|".join(pattern for quantity, (_, pattern) in _MEASUREMENTS.items() if quantity != "current") + r"))", re.I)
_VALUE_REQUEST = re.compile(
    r"\b(?:calculate|compute|exact|measured|measurements?|calibrated|numerical|values?)\b"
    r"|\b(?:значени\w*|точн\w*|измеренн\w*|калиброванн\w*|численн\w*)", re.I)
_SERIAL_NUMBER = r"\bserial\s+numbers?\b|\bсерийн\w*\s+номер\w*\b"
_UNRESOLVED_SERIAL_VALUES = {"pending", "requested", "awaiting", "unassigned", "unavailable", "unknown",
                             "unspecified", "unset", "missing", "none", "null", "n/a", "na", "tbd", "tba",
                             "ожидается", "ожидает", "запрошен", "запрошено", "отсутствует", "неизвестен"}
_MEASUREMENT_UNCERTAINTY = re.compile(
    r"\b(?:measurement|experimental|absolute|relative|standard|numerical)\s+(?:uncertaint(?:y|ies)|errors?)\b"
    r"|\buncertaint(?:y|ies)\s+(?:of|in)\s+(?:the\s+)?measurements?\b"
    r"|\bпогрешност\w*(?:\s+измерени\w*)?\b"
    r"|\b(?:измерительн\w*|стандартн\w*|численн\w*)\s+неопредел[её]нност\w*", re.I)
_CONFIDENCE_INTERVAL = re.compile(
    r"\bconfidence\s+intervals?\b|\bci\b|\bдоверительн\w*\s+интервал\w*|\bди\b", re.I)
_CONTROLLED_STUDY = re.compile(
    r"\b(?:controlled|randomi[sz]ed)\s+(?:(?:clinical|laboratory|pilot|double[-\s]blind)\s+){0,2}(?:stud(?:y|ies)|trials?|experiments?)\b"
    r"|\bcontrol\s+group\b|\bконтролируем\w*\s+(?:исследован\w*|испытан\w*|эксперимент\w*)"
    r"|\bрандомизированн\w*\s+(?:клиническ\w*\s+)?(?:исследован\w*|испытан\w*|эксперимент\w*)"
    r"|\bконтрольн\w*\s+групп\w*", re.I)
_EXPERIMENT = re.compile(
    r"\b(?:experiments?|trials?|stud(?:y|ies))\b|\b(?:эксперимент\w*|исследован\w*|испытан\w*)", re.I)
_EFFECT_SIZE = re.compile(
    r"\b(?:effect\s+sizes?|mean\s+difference|risk\s+ratio|odds\s+ratio)\b"
    r"|\b(?:размер\w*|величин\w*)\s+эффект\w*|\bразност\w*\s+средних\b"
    r"|\bотношени\w*\s+(?:рисков|шансов)\b", re.I)
_EXPERIMENTAL_RESULT = re.compile(
    r"\b(?:experimental|empirical)\s+(?:proof|evidence|confirmation|results?|findings?)\b"
    r"|\b(?:results?|findings?|evidence)\s+(?:of|from)\s+(?:\w+\s+){0,3}(?:experiment|trial|study)\b"
    r"|\b(?:establish|prove|verify|validate|demonstrate|confirm)\s+experimentally\b"
    r"|\bexperimentally\s+(?:establish|prove|verify|validate|demonstrate|confirm)\b"
    r"|\bэкспериментальн\w*\s+(?:доказательств\w*|подтвержден\w*|подтверждён\w*|результат\w*)"
    r"|\bрезультат\w*\s+(?:\w+\s+){0,2}(?:эксперимент\w*|исследован\w*|испытан\w*)"
    r"|\b(?:докаж\w*|подтверд\w*|установ\w*|проверь\w*)\s+экспериментально\b"
    r"|\bэкспериментально\s+(?:докаж\w*|подтверд\w*|установ\w*|проверь\w*)", re.I)
_AFFIRMATIVE_FINDING_REQUEST = re.compile(
    r"\b(?:prov(?:e|ing)|establish|confirm|demonstrate|validate)\b"
    r"|\b(?:докаж\w*|доказ\w*|подтверд\w*|установ\w*)", re.I)
_OBSERVED_FINDING = re.compile(
    r"\b(?:found|observed|reported|detected|measured|showed|yielded|documented|revealed)\s+\S"
    r"|\b(?:did\s+not|failed\s+to)\s+(?:find|show|detect|observe|confirm|support)\s+\S"
    r"|\b(?:обнаруж\w*|наблюдал\w*|измерен\w*|показал\w*|выявил\w*|зарегистрирован\w*)\s+\S", re.I)
_NONFACTUAL_SCIENCE = re.compile(
    r"\b(?:unknown|unavailable|unreported|unrecorded|unspecified|unmeasured|pending|awaiting|planned|"
    r"proposed|hypothetical|simulated|predicted|expected|would|could|might|will)\b"
    r"|\bprotocol\s+for\b|\btarget\s+(?:value|field|strength)\b"
    r"|\b(?:неизвестн\w*|отсутству\w*|неизмеренн\w*|ожидаем\w*|планиру\w*|запланирован\w*|"
    r"предполагаем\w*|гипотетическ\w*|смоделирован\w*|прогнозируем\w*)"
    r"|\b(?:not|never|wasn't|weren't|isn't|aren't|hasn't|haven't|didn't)\s+(?:(?:actually|yet|been)\s+){0,2}(?:measur(?:e|ed)|record(?:ed)?|observ(?:e|ed)|report(?:ed)?|conduct(?:ed)?|perform(?:ed)?|made|known|available|given|provided)\b"
    r"|\bне\s+(?:измер\w*|приведен\w*|приведён\w*|записан\w*|проведен\w*|проведён\w*|наблюдал\w*|оцен\w*|указан\w*)", re.I)
_SCIENCE_OTHER_SCOPE = re.compile(
    r"\b(?:example|background|unrelated|another|neighbou?ring)\b|\be\.g\.|\bother\s+(?:study|experiment|device|sample)\b"
    r"|пример|посторонн|справочн|друг(?:ой|ого|ая)", re.I)
_SCHEDULE = r"\b(?:schedule|timetable)\b|\bрасписани\w*\b"
_CALENDAR_DATE = re.compile(
    r"\b(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{4})\b"
    r"|\b(?:\d{1,2}\s+)?(?:january|february|march|april|may|june|july|august|september|october|november|december)"
    r"\s+(?:\d{1,2},?\s+)?\d{4}\b"
    r"|\b\d{1,2}\s+(?:января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)\s+\d{4}\b"
    r"|\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|понедельник|вторник|сред[ау]|четверг|пятниц[ау]|суббот[ау]|воскресенье)\b", re.I)
_CLOCK_TIME = re.compile(r"\b(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?\b")
_COUNT_MARKER = re.compile(r"\b(?:how\s+many|number\s+of|count\s+of|сколько|количество)\s+", re.I)
_COUNT_END = re.compile(
    r"\b(?:is|are|was|were|does|do|has|have|in|on|of|for|from|shown|depicted|recorded|stated|"
    r"в|во|на|у|из|для|показан\w*|изображен\w*|изображён\w*|указан\w*|содерж\w*|описан\w*)\b", re.I)
_COUNT_NUMERALS = set("""
zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen
fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy
eighty ninety hundred thousand dozen
ноль один одна одно два две три четыре пять шесть семь восемь девять десять одиннадцать
двенадцать тринадцать четырнадцать пятнадцать шестнадцать семнадцать восемнадцать
девятнадцать двадцать тридцать сорок пятьдесят шестьдесят семьдесят восемьдесят
девяносто сто тысяча
""".split())
_COUNT_METADATA = {"page", "pages", "figure", "fig", "plate", "страница", "странице", "страницы", "рисунок", "рисунка", "таблица", "таблицы"}
# General object morphology only. These aliases never identify a registry entry
# or create a quantity; the matching cardinal must occur in the visible text.
_COUNT_OBJECTS = (
    ("leaf", "leaves", "лист", "листа", "листья", "листьев"),
    ("petal", "petals", "лепесток", "лепестка", "лепестки", "лепестков"),
    ("node", "nodes", "узел", "узла", "узлы", "узлов"),
    ("axis", "axes", "ось", "оси", "осей"),
    ("cell", "cells", "ячейка", "ячейки", "ячеек"),
    ("ring", "rings", "кольцо", "кольца", "колец"),
    ("point", "points", "точка", "точки", "точек"),
    ("ray", "rays", "луч", "луча", "лучи", "лучей"),
)
_COUNT_ALIASES = {form: group[0] for group in _COUNT_OBJECTS for form in group}
_CLASSIFICATION = re.compile(
    r"\b(?:kind|type|category|categories|framework|grouped|belongs?|broader)\b"
    r"|\b(?:групп\w*|категори\w*|относят\w*|относит\w*|тип[ау]?)\b", re.I)
_DESCRIPTIVE_LOOKUP = re.compile(
    r"\b(?:what|which)\s+(?:records?|entry|entries)\b"
    r"|\b(?:какой|какая|какие|какую)\s+(?:запис\w*|карточк\w*)"
    r"|^(?:describe|опиши|опишите)\b|^what\s+does\b.*\bdescribe\b", re.I)


def _count_word(word):
    if word in _COUNT_ALIASES:
        return _COUNT_ALIASES[word]
    if len(word) > 4 and word.endswith("s") and not word.endswith(("ss", "is", "us")):
        return word[:-1]
    return word


def _recorded_presence_request(text):
    return bool(re.search(
        r"^(?:is|are|was|were)\b.*\b(?:recorded|stated|given|known|missing|absent)\b"
        r"|^(?:does|do)\b.*\b(?:record|state|give|specify|mention)\b"
        r"|\b(?:указан\w*|извест\w*|записан\w*|отсутству\w*|есть)\s+ли\b", text, re.I))


def _reported_absence_request(text):
    """An explicit question about a recorded limitation is not a value request."""
    uncertainty = _MEASUREMENT_UNCERTAINTY.pattern
    quoted_uncertainty = _MEASUREMENT_UNCERTAINTY.search(text) and re.search(
        r"\b(?:quote|quoting|wording|verbatim|процитир\w*|цитат\w*|формулировк\w*|дословн\w*)\b", text, re.I)
    numerical_uncertainty = re.search(
        r"\b(?:exact|numerical|numeric|values?|точн\w*|численн\w*|значени\w*)(?:\s+\w+){0,3}\s+(?:"
        + uncertainty + r")|(?:" + uncertainty + r")\s+values?\b", text, re.I)
    if quoted_uncertainty and not numerical_uncertainty:
        return True
    # A numerical measurement uncertainty is a requested datum; a general
    # uncertainty/caveat or a yes/no question about its presence remains text.
    limitation_text = _MEASUREMENT_UNCERTAINTY.sub(" ", text)
    return bool(re.search(
        r"\b(?:limitations?|caveats?|uncertainty|ограничени\w*|оговорк\w*|неопредел[её]нност\w*)\b",
        limitation_text, re.I)) or _recorded_presence_request(text)


def _query_without_named_labels(query, names):
    """Mask complete matched names while retaining request punctuation.

    Token-only residuals cannot distinguish a limitation question from a new
    sentence demanding its value. Masking precedes clause splitting so a
    semicolon, period or conjunction inside a registry label is not a request
    boundary. Matching uses the same Unicode/token rules as named_entities.
    """
    text = unicodedata.normalize("NFKC", str(query)).casefold()
    tokens = list(re.finditer(r"[^\W_]+", text))
    token_words = [token.group() for token in tokens]
    spans = []
    for record in names["records"]:
        label = words(record["label"])
        for start in range(len(tokens) - len(label) + 1):
            if label and token_words[start:start + len(label)] == label:
                spans.append((tokens[start].start(), tokens[start + len(label) - 1].end()))
    # Replace from the right, merging overlapping exact-name occurrences.
    merged = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    for start, end in reversed(merged):
        text = text[:start] + " " + text[end:]
    return text


_DETAIL_MODIFIER = (
    r"(?:the|its|their|an?|all|these|known|recorded|exact|explicit|complete|original|"
    r"е[её]|его|их|все|всеми|известн\w*|записан\w*|точн\w*|явн\w*|полн\w*|исходн\w*)"
)
_SUPPLEMENTARY_DETAIL = re.compile(
    r"\b(?:with|including|followed\s+by|с|со|включая)\s+(?=(?:" + _DETAIL_MODIFIER + r"\s+){0,4}"
    r"(?:limitations?|caveats?|uncertainty|formulas?|equations?|(?:source\s+)?filename|"
    r"file\s+name|(?:printed\s+)?pages?|mapping\s+table|procedure|steps|publication|"
    r"ограничени\w*|оговорк\w*|неопредел[её]нност\w*|формул\w*|уравнени\w*|"
    r"имен\w*\s+файл\w*|файл\w*|(?:печатн\w*\s+)?страниц\w*|"
    r"таблиц\w*\s+соответств\w*|процедур\w*|шаг\w*|публикаци\w*)\b)", re.I)
_LIMITATION_ADJUNCT = re.compile(
    r"\b(?:despite|notwithstanding|regardless\s+of|in\s+spite\s+of|without|"
    r"несмотря\s+на|независимо\s+от|без)\s+(?=(?:" + _DETAIL_MODIFIER + r"\s+){0,4}"
    r"(?:(?:attribution|source|provenance|атрибуци\w*|источник\w*)\s+)?"
    r"(?:limitations?|caveats?|uncertainty|ограничени\w*|оговорк\w*|неопредел[её]нност\w*)\b)", re.I)
_REQUEST_DIRECTIVE = (
    r"(?:what|which|how|give|provide|show|supply|return|write|include|produce|state|"
    r"describe|explain|cite|derive|calculate|compute|что|каков\w*|какой|какая|сколько|"
    r"дай|дайте|приведи|приведите|покажи|покажите|напиши|напишите|укажи|укажите|"
    r"назови|назовите|объясни|объясните|выведи|выведите|вычисли|вычислите)"
)


def _limitation_value_clauses(names, query):
    """Keep separately requested values; a limitation applies to its clause."""
    text = _query_without_named_labels(query, names) if query else " ".join(names["residual_words"])
    # A comma or 'then' only starts a new request before an actual directive;
    # ordinary noun lists remain in the original limitation/presence scope.
    sentences = re.split(
        r"[;:?!\n]+|\.(?=\s+\S)|,\s*(?:(?:then|затем|далее)\s+)?(?=" + _REQUEST_DIRECTIVE + r"\b)"
        r"|\b(?:then|затем|далее)\s+(?=" + _REQUEST_DIRECTIVE + r"\b)", text)
    values = []
    for sentence in sentences:
        conjunction = r"\b(?:and|but|also|и|но|также|а)\b"
        if _recorded_presence_request(" ".join(words(sentence))):
            # 'Are the equation and filename recorded?' asks whether both
            # exist, not for their values. Only a new directive/question
            # leaves that yes/no scope.
            conjunction += r"(?=\s+" + _REQUEST_DIRECTIVE + r"\b)"
        for clause in re.split(conjunction, sentence):
            # A value plus its caveats is still a value request. Restrict
            # additive prepositions to concrete detail nouns: 'with respect
            # to a formula' is not a request for the equation itself.
            parts = ([_part for part in _SUPPLEMENTARY_DETAIL.split(clause)
                      for _part in _LIMITATION_ADJUNCT.split(part)]
                     if _reported_absence_request(clause) and not _recorded_presence_request(" ".join(words(clause)))
                     else [clause])
            values.extend(" ".join(words(part)) for part in parts
                          if words(part) and not _reported_absence_request(" ".join(words(part))))
    return values


def _explicit_detail_request(text, field_pattern):
    """A locator/classification may also explicitly ask to supply a detail."""
    return bool(re.search(
        r"\b(?:give|provide|show|supply|return|write|include|produce|state|with|including|"
        r"дай|дайте|приведи|приведите|покажи|покажите|напиши|напишите|укажи|укажите|"
        r"добавь|с|со|включая)(?:\s+\w+){0,3}\s+(?:" + field_pattern + r")\b", text, re.I))


def _recorded_assertion_lookup(text):
    """Recognize locating a recorded assertion, not supplying its claimed fact.

    This only changes field-demand diagnostics. It never names an answer,
    completes an abstention, or endorses the assertion. Mixed requests and
    explicit demands for equations, proof or measurements keep normal checks.
    """
    if re.search(
            r"\b(?:and|also|but|и|также|но|а|derive|calculate|compute|prove|verify|validate|"
            r"experimental|measured|numerical|exact|explicit|give|provide|show|supply|return|write|include|produce|state|"
            r"original|earliest|first|author|date|year|page|publication|вывед\w*|вычисл\w*|рассчита\w*|"
            r"докаж\w*|подтверд\w*|проверь\w*|эксперимент\w*|измеренн\w*|численн\w*|точн\w*|явн\w*)\b"
            r"|\b(?:дай|дайте|приведи|приведите|покажи|покажите|назови|назовите|напиши|напишите|"
            r"запиши|запишите|укажи|укажите|добавь|автор\w*|"
            r"первоисточник\w*|первоначальн\w*|публикаци\w*|страниц\w*)\b"
            r"|\b(?:formula|equation|формул\w*|уравнени\w*)\s+(?:itself|сам[аоу])\b",
            text, re.I):
        return False
    english = (re.search(r"^where\s+is\s+(?:the\s+)?(?:claim|assertion|statement|term)\b", text, re.I)
               and re.search(r"\b(?:recorded|listed|catalog|catalogue|registry)\b", text, re.I)) or re.search(
        r"^which\s+(?:(?:catalog|catalogue|registry|source)\s+)?(?:record|entry|card)\s+"
        r"(?:records|lists|contains|mentions|describes)\s+(?:the\s+)?(?:claim|assertion|statement|term)\b",
        text, re.I)
    russian = re.search(
        r"^где\s+(?:в\s+(?:каталоге|реестре)\s+)?(?:записан\w*|зафиксирован\w*|упомянут\w*)\s+"
        r"(?:утверждени\w*|заявлени\w*|термин\w*)\b"
        r"|^какая\s+(?:запись|карточка)\s+(?:каталога\s+|реестра\s+)?"
        r"(?:содержит|описывает|упоминает)\s+(?:утверждени\w*|заявлени\w*|термин\w*)\b",
        text, re.I)
    return bool(english or russian)


def _scientific_request_text(names, query):
    """Keep affirmative scientific detail requests in their own clause scope.

    A request to quote a limitation, or 'do not give X', does not demand X.
    A following independent request remains active. This grammar only finds
    necessary literal fields; it does not decide the truth of a claim.
    """
    text = _query_without_named_labels(query, names) if query else " ".join(names["residual_words"])
    parts = re.split(
        r"[;:?!\n]+|\.(?=\s+\S)|\b(?:but|however|но|однако)\b"
        r"|\b(?:and|и)\b(?=\s+(?:" + _REQUEST_DIRECTIVE + r"\b|do\s+not\b|не\s+))", text)
    active = []
    for part in parts:
        # 'Do not omit X' is an instruction to include X, not a cancellation.
        part = re.sub(r"\b(?:do\s+not|don['’]t)\s+(?:omit|exclude|skip|withhold|leave\s+out)\b"
                      r"|\b(?:do\s+not|don['’]t)\s+forget\s+to\b"
                      r"|\bне\s+(?:пропуска\w*|опуска\w*|исключа\w*|забуд\w*|забыва\w*)\b", " include ", part, flags=re.I)
        # A negative request ends this local demand, including its noun list.
        # 'not only X' is additive and is deliberately not a cancellation.
        negative = re.search(
            r"\b(?:do\s+not|don['’]t|never|without|без)\b|\bno\s+(?=(?:confidence|experimental|measured|доверительн\w*)\b)|\bnot\b(?!\s+only\b)"
            r"|\bне\b(?!\s+только\b)", part, re.I)
        if negative:
            part = part[:negative.start()]
        if not part.strip() or _reported_absence_request(" ".join(words(part))):
            continue
        if re.search(r"\b(?:wording|statement|text|формулировк\w*|текст\w*|утверждени\w*)\b", part, re.I) and re.search(
                r"\b(?:quote|quoting|verbatim|процитир\w*|цитат\w*|дословн\w*)\b", part, re.I) and not re.search(
                r"\b(?:numerical|numeric|exact|values?|численн\w*|точн\w*|значени\w*)\b", part, re.I):
            continue
        active.append(part)
    return " ".join(active)


def _electric_field_unit_requested(text):
    return bool(re.search(_UNIT_FAMILIES["electric_field_strength"][0] + _UNIT_END, text, re.I))


def _angular_speed_unit_requested(text):
    """Find complete rate units, never bare turns, an angle or acceleration."""
    return bool(re.search(r"(?<!\w)(?:" + _UNIT_FAMILIES["angular_speed"][0] + r")" + _UNIT_END,
                          text))


def _requested_fields(names, query=""):
    # Full names are masked before intent detection. A number, 'Page' or
    # 'Degree' inside a title is not automatically a request for that field.
    text = " ".join(names["residual_words"])
    # A locator can describe the topic of an assertion without requesting its
    # actual equation. It cannot remove other fields or a subsequent clause.
    multiple_clauses = bool(re.search(r"[;:?!](?=\s*\S)|\.(?=\s+\S)", query))
    assertion_lookup = _recorded_assertion_lookup(text) and not multiple_clauses
    if _reported_absence_request(text):
        # A limitation in one clause cannot cancel a value requested in a
        # different clause. Conversely, its absent field must not contaminate
        # an independent, answerable filename/value request.
        value_clauses = _limitation_value_clauses(names, query)
        if not value_clauses:
            return [], "recorded_limitation"
        text = " ".join(value_clauses)
    classification = bool(_CLASSIFICATION.search(text))
    descriptive = classification or bool(_DESCRIPTIVE_LOOKUP.search(text))
    scientific_text = _scientific_request_text(names, query)
    fields = []
    precise_page = re.search(r"\bpage\s+number\b|\bномер\w*\s+(?:печатн\w*\s+)?страниц\w*|\b(?:exact|точн\w*)\s+(?:printed\s+|печатн\w*\s+)?(?:page|страниц\w*)", text, re.I)
    precise_page = precise_page or _explicit_detail_request(text, r"pages?|страниц\w*")
    if re.search(r"\b(?:pages?|страниц\w*)\b", text, re.I) and (not descriptive or precise_page):
        fields.append({"field": "printed_page"})
    if re.search(r"\b(?:filename|file\s+name|файл\w*)\b", text, re.I):
        fields.append({"field": "source_filename"})
    count = _COUNT_MARKER.search(text)
    if count and not any(item["field"] == "printed_page" for item in fields):
        phrase = _COUNT_END.split(text[count.end():], maxsplit=1)[0].strip()
        subject = words(phrase)
        fields.append({"field": "object_count", "counted_object": subject[-1] if subject else None})
    precise_steps = ((not classification and re.search(r"\b(?:steps|шаг\w*)\b", text, re.I)) or re.search(
        r"\bstep\s+by\s+step\b|\b(?:exact|точн\w*)\s+(?:sequence|procedure|steps|последовательност\w*|порядк\w*|шаг\w*)"
        r"|\b(?:list|give|provide|perform|execute|перечисл\w*|выполн\w*)(?:\s+\w+){0,3}\s+(?:steps|шаг\w*)", text, re.I))
    precise_steps = precise_steps or _explicit_detail_request(text, r"sequence|steps|procedure|порядк\w*|последовательност\w*|процедур\w*|шаг\w*")
    if re.search(r"\b(?:sequence|steps|procedure|порядк\w*|последовательност\w*|процедур\w*|шаг\w*)\b", text, re.I) and (not descriptive or precise_steps):
        fields.append({"field": "ordered_procedure"})
    precise_formula = re.search(r"\b(?:exact|explicit|точн\w*|явн\w*)(?:\s+\w+){0,2}\s+(?:formulas?|equations?|формул\w*|уравнени\w*)", text, re.I)
    precise_formula = precise_formula or re.search(
        r"\b(?:give|provide|show|supply|return|derive|write|include|produce|state|with|including|"
        r"напиши|напишите|приведи|приведите|дай|дайте|покажи|покажите|выведи|укажи|укажите|добавь|с|со|включая)"
        r"(?:\s+\w+){0,3}\s+(?:formulas?|equations?|формул\w*|уравнени\w*)\b", text, re.I)
    formula_topic = bool(re.search(
        r"\b(?:claim|assertion|statement)\s+(?:about|of|that)\b.*\b(?:formulas?|equations?)\b"
        r"|\b(?:утверждени\w*|заявлени\w*)\s+(?:о|об)\b.*\b(?:формул\w*|уравнени\w*)\b", text, re.I))
    if (re.search(r"\b(?:formul\w*|equations?|формул\w*|уравнени\w*)\b", text, re.I)
            and (not descriptive or precise_formula)
            and not (assertion_lookup and formula_topic and not precise_formula)):
        fields.append({"field": "formula"})
    for quantity, (family, pattern) in _MEASUREMENTS.items():
        quantity_text = (scientific_text if quantity in {"magnetic_field", "electric_field", "rotation_speed"} else
                         _CURRENT_ADJECTIVE.sub("", text) if quantity == "current" else text)
        if quantity == "angle":
            # 'Угловая скорость' is a rate, not a simultaneous angle request.
            # A separately stated angle remains in the text and is checked.
            quantity_text = re.sub(_MEASUREMENTS["rotation_speed"][1], " ", quantity_text, flags=re.I)
        unit_requested = bool(_UNIT_FAMILIES[family][1].intersection(words(quantity_text)))
        if quantity == "electric_field":
            unit_requested = _electric_field_unit_requested(quantity_text)
        if quantity == "magnetic_field":
            unit_requested |= bool(re.search(r"\b(?:in|в)\s+(?:t|тл)\b", quantity_text, re.I))
        if quantity == "rotation_speed":
            unit_requested = _angular_speed_unit_requested(quantity_text)
        direct_quantity_question = re.search(r"^(?:what\s+is\s+(?:the\s+)?|каков[ао]?\s+)(?:" + pattern + r")", quantity_text, re.I)
        # In English 'current measured diameter' uses current as an adjective,
        # not as an additional electric quantity. A unit, plural noun or an
        # explicit current-value phrase disambiguates that otherwise bare word.
        if quantity == "current" and not unit_requested and not direct_quantity_question and not re.search(
                r"\bcurrents\b|\b(?:electric(?:al)?|measured|calibrated)\s+current\b"
                r"|\bcurrent\s+(?:value|measurement|is|equals)\b|\bток(?:а|у|ом|и|ов|ах|ами)?\b", quantity_text, re.I):
            continue
        quantity_present = bool(re.search(pattern, quantity_text, re.I)) or (
            quantity in {"magnetic_field", "electric_field", "rotation_speed"} and unit_requested)
        if quantity_present and (_VALUE_REQUEST.search(quantity_text) or unit_requested or direct_quantity_question):
            fields.append({"field": "measured_" + quantity, "quantity_family": family,
                           "quantity": quantity})
    if re.search(_SERIAL_NUMBER, text, re.I) and (not classification or _explicit_detail_request(text, _SERIAL_NUMBER)):
        fields.append({"field": "instrument_serial_number"})
    if _MEASUREMENT_UNCERTAINTY.search(text) and (not classification or _explicit_detail_request(
            text, _MEASUREMENT_UNCERTAINTY.pattern) or re.search(r"\b(?:exact|numerical|values?|точн\w*|численн\w*|значени\w*)\b", text, re.I)):
        fields.append({"field": "measurement_uncertainty"})
    if _CONFIDENCE_INTERVAL.search(scientific_text) and (
            not descriptive or _explicit_detail_request(scientific_text, _CONFIDENCE_INTERVAL.pattern)
            or _VALUE_REQUEST.search(scientific_text)):
        fields.append({"field": "confidence_interval"})
    experiment_request = _EXPERIMENTAL_RESULT.search(scientific_text) or _EFFECT_SIZE.search(scientific_text)
    experiment_request = experiment_request or (_CONTROLLED_STUDY.search(scientific_text) and (
        _VALUE_REQUEST.search(scientific_text) or _AFFIRMATIVE_FINDING_REQUEST.search(scientific_text)
        or _explicit_detail_request(scientific_text, _CONTROLLED_STUDY.pattern)
        or re.search(r"\b(?:cite|привед\w*|результат\w*)\b", scientific_text, re.I)))
    if experiment_request:
        negative_claim = re.search(
            r"\b(?:no|without)\s+(?:effect|difference|change|benefit)\b|\bdoes\s+not\s+(?:affect|change)\b"
            r"|\b(?:отсутствие|отсутствия)\s+(?:эффекта|различий|изменений)\b"
            r"|\bне\s+(?:влияет|изменяет)\b|\bнет\s+(?:эффекта|различий)\b",
            _query_without_named_labels(query, names) if query else scientific_text, re.I)
        fields.append({"field": "experimental_result",
                       "controlled_required": bool(_CONTROLLED_STUDY.search(scientific_text)),
                       "numerical_effect_required": bool(_EFFECT_SIZE.search(scientific_text)),
                       "affirmative_finding_required": bool(_AFFIRMATIVE_FINDING_REQUEST.search(scientific_text) and not negative_claim)})
    if re.search(_SCHEDULE, text, re.I) and (not descriptive or _explicit_detail_request(text, _SCHEDULE) or (
            not classification and re.search(r"\b(?:future|upcoming|next|будущ\w*|предстоящ\w*|ближайш\w*)\b", text, re.I))):
        standard = next((name.upper() for name in ("utc", "gmt") if name in words(text)), None)
        fields.append({"field": "event_schedule", "time_required": bool(standard or re.search(
            r"\btimes?\b|\bврем(?:я|ени|енем)\b", text, re.I)), "time_standard": standard})
    if (re.search(r"\bwho\b.*\b(?:coined|introduced|originated|authored|invented|created)\b", text, re.I)
            or re.search(r"\boriginal\s+author\b|\b(?:кто\s+\w*|первоначальн\w*\s+автор\w*)", text, re.I)
            or (not descriptive and re.search(r"\b(?:artist|painter|illustrator|художник\w*)\b", text, re.I))):
        fields.append({"field": "origin_author"})
    if (re.search(r"\b(?:which|what)\s+year\b|\b(?:каком|котором)\s+году\b", text, re.I)
            or (not descriptive and re.search(r"\b(?:year|date)\s+of\s+creation\b|\bcreation\s+(?:year|date)\b"
                                              r"|\b(?:год|дат[ау])\s+создания\b", text, re.I))):
        fields.append({"field": "origin_year"})
    precise_publication = re.search(r"\b(?:original|initial|первоначальн\w*)\s+(?:publication|публикаци\w*)", text, re.I)
    precise_publication = precise_publication or _explicit_detail_request(text, r"publication|публикаци\w*")
    if re.search(r"\b(?:publication|публикаци\w*)\b", text, re.I) and (not descriptive or precise_publication):
        fields.append({"field": "origin_publication"})
    mapping = re.search(r"\b(?:mapping|matching|correspondences?|сопоставлен\w*|соответств\w*)\b", text, re.I)
    explicit_table = re.search(r"\b(?:table|таблиц\w*)\b", text, re.I)
    precise_table = re.search(r"\b(?:complete|exact|one\s+to\s+one|полн\w*|точн\w*|взаимно\s+однозначн\w*)\b", text, re.I)
    precise_table = precise_table or _explicit_detail_request(text, r"table|таблиц\w*")
    if mapping and explicit_table and (not descriptive or precise_table):
        fields.append({"field": "explicit_mapping"})
    goal = ("recorded_assertion_lookup" if assertion_lookup and not fields else
            "registry_classification" if classification and not fields else "descriptive_or_relational")
    return fields, goal


def _count_statements(sentences, label, subject):
    statements = []
    for sentence in sentences:
        tokens, label_tokens = words(sentence), words(label)
        inside_label = set()
        if label_tokens:
            for start in range(len(tokens) - len(label_tokens) + 1):
                if tokens[start:start + len(label_tokens)] == label_tokens:
                    inside_label.update(range(start, start + len(label_tokens)))
        for index, token in enumerate(tokens):
            if index in inside_label or not (token.isdecimal() or token in _COUNT_NUMERALS):
                continue
            previous = tokens[index - 1] if index else ""
            following = tokens[index + 1:index + 6]
            for boundary, word in enumerate(following):
                if word in {"and", "or", "with", "of", "in", "on", "for", "и", "или", "с", "со", "из", "для", "на", "в"}:
                    following = following[:boundary]
                    break
            if previous in _COUNT_METADATA or not following or following[0] in {"jpg", "jpeg", "png", "pdf"}:
                continue
            if subject and _count_word(subject) not in {_count_word(word) for word in following}:
                continue
            # A bare page/figure number, year, filename, or number within the
            # name is not an asserted count of the requested object.
            if not subject and (following[0] in _COUNT_METADATA or not following[0].isalpha()):
                continue
            statements.append(sentence)
            break
    return statements


_FIELD_CLAUSE_HEADS = {
    "printed_page": r"(?:(?:printed|source|original)\s+)?pages?|(?:печатн\w*\s+)?страниц\w*",
    "source_filename": r"(?:source\s+)?filename|file\s+name|имя\s+файл\w*|файл\w*",
    "formula": r"formulas?|equations?|формул\w*|уравнени\w*",
    "origin_author": r"author(?:ship)?|creator|artist|painter|illustrator|автор\w*|художник\w*",
    "origin_year": r"(?:creation\s+)?year|date|год\w*|дат[ауы]",
    "origin_publication": r"(?:original\s+)?publication|публикаци\w*",
    "ordered_procedure": r"procedure|steps|sequence|процедур\w*|шаг\w*|последовательност\w*",
    "instrument_serial_number": _SERIAL_NUMBER,
    "measurement_uncertainty": _MEASUREMENT_UNCERTAINTY.pattern,
    "measured_magnetic_field": _MEASUREMENTS["magnetic_field"][1] + r"|\bB\s*=",
    "measured_electric_field": _MEASUREMENTS["electric_field"][1] + r"|\bE\s*=",
    "measured_rotation_speed": _MEASUREMENTS["rotation_speed"][1] + r"|(?:ω|omega)\s*=",
    "confidence_interval": _CONFIDENCE_INTERVAL.pattern,
    "experimental_result": _EXPERIMENT.pattern + r"|" + _EFFECT_SIZE.pattern,
    "event_schedule": _SCHEDULE,
}
_FIELD_JOINER = r"(?:but|whereas|while|and|но|а|однако|и|тогда\s+как)"
_FIELD_CONJUNCTION = re.compile(
    r",\s*(?=[^\W\d_])|\s+" + _FIELD_JOINER + r"\s+", re.I)


def _independent_field_clauses(sentence, kind):
    """Keep a different field's explicit caveat out of a literal value cue.

    Split only before another named field, not before a pronoun referring
    back to this value. A later mention of this same field also retains the
    whole clause, so 'but the author says the equation is unknown' cannot
    validate an earlier equation-shaped string.
    """
    own = _FIELD_CLAUSE_HEADS.get(kind)
    if not own:
        return re.split(r",\s+(?=[^\W\d_])", sentence)
    boundaries = []
    for match in _FIELD_CONJUNCTION.finditer(sentence):
        prefix = sentence[:match.start()]
        tail = sentence[match.end():]
        heads = [other for other, head in _FIELD_CLAUSE_HEADS.items()
                 if re.match(r"(?:" + _FIELD_JOINER + r"\s+)?(?:(?:the|its|their|е[её]|его|их)\s+){0,2}(?:"
                             + head + r")\b", tail, re.I)]
        independent_prefix = (not re.search(r"\b(?:" + own + r")\b", prefix, re.I)
                              and any(re.search(r"\b(?:" + head + r")\b", prefix, re.I)
                                      for other, head in _FIELD_CLAUSE_HEADS.items() if other != kind))
        if (kind in heads and independent_prefix) or (
                heads and kind not in heads and not re.search(r"\b(?:" + own + r")\b", tail, re.I)):
            boundaries.append((match.start(), match.end()))
    parts, start = [], 0
    for left, right in boundaries:
        parts.append(sentence[start:left])
        start = right
    return parts + [sentence[start:]]


def _scientific_field_clauses(description, kind):
    """Literal scientific clauses, with denial scoped to the requested fact.

    A stated null finding is a result. Likewise 'no adverse events' does not
    erase a measured field in the same sentence. Planned observations, denied
    measurements and unavailable bounds do not supply a literal result.
    """
    own = _FIELD_CLAUSE_HEADS[kind]
    denied = re.compile(
        r"\b(?:no|without)\s+(?:(?:actual|recorded|observed|measured|available|controlled|experimental|clinical|laboratory|randomi[sz]ed)\s+){0,3}(?:" + own + r")"
        r"|\b(?:not|isn't|wasn't|aren't|weren't)\s+(?:[+-]?\d|\[|\(|known|available|established|confirmed)"
        r"|\bне\s+(?:[+-]?\d|равн\w*|установлен\w*|подтвержден\w*|подтверждён\w*)", re.I)
    return [clause.strip()
            for sentence in re.split(r"(?<=[.!?])\s+|;\s+(?=[^\W\d_])|\n+", description)
            for clause in _independent_field_clauses(sentence, kind)
            if clause.strip() and not _NONFACTUAL_SCIENCE.search(clause)
            and not _SCIENCE_OTHER_SCOPE.search(clause) and not denied.search(clause)]


def _confidence_interval_statements(sentences):
    # Two finite, ordered bounds are necessary. A confidence percentage,
    # sample count, p value or ± uncertainty alone is not an interval.
    pairs = re.compile(
        r"[\[(]\s*(" + _NUMBER + r")\s*[,;]\s*(" + _NUMBER + r")\s*[\])]"
        r"|(" + _NUMBER + r")\s*(?:to|through|до|[-–—])\s*(" + _NUMBER + r")", re.I)
    supported = []
    for sentence in sentences:
        if not _CONFIDENCE_INTERVAL.search(sentence):
            continue
        for match in pairs.finditer(sentence):
            lower, upper = [float(value.replace(",", ".")) for value in match.groups() if value is not None]
            if math.isfinite(lower) and math.isfinite(upper) and lower <= upper:
                supported.append(sentence)
                break
    return supported


def _experimental_result_statements(sentences, field):
    # A study title, its year and n=100 are not observed findings. Context and
    # an explicit result may span sentences in this record, but are never
    # borrowed from another record. Present cues still require entailment by
    # the selector and are never independent experimental verification.
    sentences = [sentence for sentence in sentences if not re.search(
        r"\b(?:no|without)\s+(?:(?:experimental|observed|actual|reported|usable|available)\s+){0,3}(?:results?|findings?|data)\b"
        r"|\b(?:результат\w*|данн\w*)\s+не\s+(?:приведен\w*|приведён\w*|опубликован\w*|получен\w*)", sentence, re.I)]
    context = [sentence for sentence in sentences if _EXPERIMENT.search(sentence)]
    if not context or (field["controlled_required"] and not any(_CONTROLLED_STUDY.search(s) for s in context)):
        return []
    effect_value = re.compile(
        r"(?:" + _EFFECT_SIZE.pattern + r")\s*(?:(?:was|is|of|equal\s+to|составил\w*|равн\w*)\s*)?"
        r"[:=]?\s*(?:(?:Cohen['’]s\s+)?[dgr]\s*=\s*)?(" + _NUMBER + r")", re.I)
    negative_finding = re.compile(
        r"\b(?:no|without)\s+(?:evidence|effect|difference|support|benefit)\b"
        r"|\b(?:did\s+not|failed\s+to)\s+(?:find|show|detect|observe|confirm|support|establish|demonstrate)\b"
        r"|\b(?:не\s+(?:обнаруж\w*|выявил\w*|подтверд\w*)|нулев\w*\s+эффект\w*)"
        r"|\b(?:отсутствие|отсутствия)\s+(?:эффекта|различий|подтверждения)\b", re.I)
    findings = []
    for sentence in sentences:
        if field["affirmative_finding_required"] and negative_finding.search(sentence):
            continue
        effects = [match for match in effect_value.finditer(sentence)
                   if math.isfinite(float(match.group(1).replace(",", ".")))]
        if field["numerical_effect_required"]:
            valid = bool(effects)
        else:
            # A compact experimental results entry can state a physical value
            # as a labelled number instead of a prose past-tense verb.
            structured = re.search(r"(?:" + _EXPERIMENT.pattern + r")\s*[:=]|\b(?:results?|результат\w*)\s*[:=]", sentence, re.I)
            physical_value = structured and any(math.isfinite(float(match.group(1).replace(",", ".")))
                for unit, _ in _UNIT_FAMILIES.values()
                for match in re.finditer(r"(" + _NUMBER + r")\s*(?:" + unit + r")" + _UNIT_END, sentence))
            observed = _OBSERVED_FINDING.search(sentence)
            # Reporting recruitment, authorship or a sample count is study
            # metadata, not an outcome. Keep explicit effects/physical results
            # above independent of this narrow exclusion.
            metadata_only = re.search(
                r"\b(?:reported|documented|showed)\s+(?:(?:only|its|their|the|a|an)\s+){0,3}"
                r"(?:sample\s+(?:size|count)|recruitment|authorship|authors?|funding|registration|methods?|methodology|protocol|year)\b"
                r"|\b(?:сообщил\w*|указал\w*|приведен\w*|приведён\w*)\s+(?:только\s+)?"
                r"(?:размер\w*\s+выборк\w*|объ[её]м\w*\s+выборк\w*|методик\w*|автор\w*)", sentence, re.I)
            valid = bool(effects or (observed and not metadata_only) or physical_value)
        if valid:
            findings.append(sentence)
    # Retain exact source fragments; do not manufacture a merged experiment.
    return list(dict.fromkeys(context + findings)) if findings else []


def _field_statements(row, field):
    description = row["description"]
    kind = field["field"]
    if kind in {"measured_magnetic_field", "measured_electric_field", "measured_rotation_speed",
                "confidence_interval", "experimental_result"}:
        sentences = _scientific_field_clauses(description, kind)
        if kind == "measured_rotation_speed":
            # A target or explicitly denied speed is not an observed rate.
            sentences = [sentence for sentence in sentences
                if not _DENIED_ANGULAR_VALUE.search(sentence) and not re.search(
                r"\btarget\s+(?:(?:rotation(?:al)?|angular)\s+)?(?:speed|velocity|rate)\b"
                r"|\bцелев\w*\s+(?:углов\w*\s+)?скорост\w*", sentence, re.I)]
        if kind == "confidence_interval":
            return _confidence_interval_statements(sentences)
        if kind == "experimental_result":
            return _experimental_result_statements(sentences, field)
        unit = _UNIT_FAMILIES[field["quantity_family"]][0]
        pattern = re.compile(r"(" + _NUMBER + r")\s*(?:" + unit + r")" + _UNIT_END)
        return [sentence for sentence in sentences if any(
            math.isfinite(float(match.group(1).replace(",", "."))) for match in pattern.finditer(sentence))]
    # Keep field-bearing clauses separate from parenthetical/adjacent caveats:
    # an unknown page does not erase a stated filename, and unknown authorship
    # does not erase a page. Every emitted fragment remains literal source text.
    sentences = [sentence.strip()
                 for part in re.split(r"(?<=[.!?;])\s+|\n+|[()]", description)
                 for sentence in _independent_field_clauses(part, kind)
                 if sentence.strip() and not _DENIED_CALIBRATION.search(sentence)
                 and not _EXAMPLE_OR_OTHER_SCOPE.search(sentence)]
    if kind == "printed_page":
        return [sentence for sentence in sentences if _PAGE.search(sentence)]
    if kind == "source_filename":
        return [sentence for sentence in sentences if _FILE.search(sentence)]
    if kind == "object_count":
        return _count_statements(sentences, row["label"], field["counted_object"])
    if kind.startswith("measured_"):
        pattern = re.compile(r"(" + _NUMBER + r")\s*(?:" + _UNIT_FAMILIES[field["quantity_family"]][0] + r")" + _UNIT_END)
        supported = []
        for sentence in sentences:
            if not re.search(_MEASUREMENTS[field["quantity"]][1], sentence, re.I):
                continue
            if any(math.isfinite(float(match.group(1).replace(",", "."))) for match in pattern.finditer(sentence)):
                supported.append(sentence)
        return supported
    if kind == "instrument_serial_number":
        pattern = re.compile(r"(?:" + _SERIAL_NUMBER + r")\s*(?:(?::|=|\bis\b|\bравен\b)\s*([\w/-]+)"
                             r"|\s+((?=[\w/-]*\d)[\w/-]+))", re.I)
        return [sentence for sentence in sentences if any(
            value.casefold() not in _UNRESOLVED_SERIAL_VALUES and any(char.isalnum() for char in value)
            for match in pattern.finditer(sentence) for value in [match.group(1) or match.group(2)])]
    if kind == "measurement_uncertainty":
        pattern = re.compile(r"(?:±\s*|(?:" + _MEASUREMENT_UNCERTAINTY.pattern + r")\s*"
                             r"(?:(?:is|was|equals?|составляет|равна)\s*)?[:=]?\s*)(" + _NUMBER + r")", re.I)
        return [sentence for sentence in sentences if any(
            math.isfinite(float(match.group(1).replace(",", "."))) for match in pattern.finditer(sentence))]
    if kind == "event_schedule":
        # These are literal scheduling cues, not verification that an event
        # is future, complete or observable from a requested location.
        return [sentence for sentence in sentences if _CALENDAR_DATE.search(sentence)
                and (not field["time_required"] or _CLOCK_TIME.search(sentence))
                and (not field["time_standard"] or re.search(r"\b" + field["time_standard"] + r"\b", sentence, re.I))]
    if kind == "ordered_procedure":
        # A heading mentioning a procedure/code is insufficient. Require an
        # actual ordered list or at least two explicit sequencing clauses.
        numbered = re.findall(r"(?:^|\n)\s*(\d+)[.)]\s+\S[^\n]*", description)
        if len(numbered) >= 2 and list(map(int, numbered)) == list(range(1, len(numbered) + 1)):
            if not _DENIED_CALIBRATION.search(description):
                return [description]
        sequence = " ".join(sentences)
        if re.search(
            r"\b(?:first|initially)\b\s*[:,]?\s*\w.+\b(?:then|next|finally)\b\s*[:,]?\s*\w"
            r"|\b(?:сначала|сперва)\b\s*[:,]?\s*\w.+\b(?:затем|далее|потом)\b\s*[:,]?\s*\w", sequence, re.I):
            return [description]
        return []
    if kind == "formula":
        return [sentence for sentence in sentences if "=" in sentence and
                (re.search(r"[+*/^²³]|\b(?:formulas?|equations?|формул\w*|уравнени\w*)\b", sentence, re.I)
                 or re.search(r"\b[A-Za-z]{1,2}\s*=\s*[A-Za-z]{1,3}\b", sentence))]
    if kind == "origin_author":
        return [sentence for sentence in sentences if re.search(
            r"\b(?:coined|introduced|authored|written|invented|created|painted|drawn|illustrated)\s+by\s+\w+"
            r"|\b(?:author|creator|artist|painter|illustrator|автор|художник)\s*[:=]\s*\w+"
            r"|\b(?:введ[её]н|создан|предложен)\w*\s+(?:автором\s+)?[А-ЯЁ][а-яё]+", sentence, re.I)
            or re.search(r"\b(?:[A-Z][a-z]+\s+){1,4}(?:first\s+)?(?:coined|introduced|authored|invented|created|painted|drew|illustrated)\b", sentence)]
    if kind == "origin_year":
        return [sentence for sentence in sentences if re.search(r"\b[12]\d{3}\b", sentence) and re.search(
            r"\b(?:coined|introduced|published|publication|year|date|authored|created|invented|painted|drawn)\b"
            r"|\b(?:год\w*|дата|опубликован\w*|введ[её]н\w*|создан\w*)", sentence, re.I)]
    if kind == "origin_publication":
        return [sentence for sentence in sentences if re.search(
            r"(?i:\b(?:publication|публикация|книга|журнал)\s*[:=]\s*"
            r"|\b(?:published\s+in|опубликован\w*\s+в)\s+)"
            r"(?:[\"'«“][^\"'»”]+[\"'»”]|[A-ZА-ЯЁ][\w'-]+)", sentence)]
    if kind == "explicit_mapping":
        pairs = [sentence for sentence in sentences if re.search(
            r"\w[^;\n]*\s*(?:→|->|↔|\bmaps?\s+to\b|\bcorresponds?\s+to\b|\bсоответству\w*)\s*\w", sentence, re.I)]
        if pairs:
            return pairs
        # A Markdown table needs a separator and at least one actual data row;
        # a table title or a header alone does not state any correspondence.
        lines = [line.strip() for line in description.splitlines() if line.strip()]
        for index in range(1, len(lines) - 1):
            if re.fullmatch(r"\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)+\|?", lines[index]):
                cells = [cell.strip() for cell in lines[index + 1].strip("|").split("|")]
                table = "\n".join(lines[index - 1:index + 2])
                if (len(cells) >= 2 and all(re.search(r"\w", cell) for cell in cells)
                        and not _DENIED_CALIBRATION.search(table) and not _EXAMPLE_OR_OTHER_SCOPE.search(table)):
                    return [description]
        return []
    return []


def requested_fact_support(rows, names, conversion=False, query=""):
    """Expose literal field cues. No answer IDs or entailment are inferred here.

    Only absent required cues can veto a model selection. Present cues still
    need the model to check the entity, requested relationship and completeness.
    In particular these diagnostics never turn a raw refusal into a success.
    """
    fields, goal = _requested_fields(names, query=query)
    # Conversion has its own explicit calibration contract. A declared model
    # scale may answer that request without asserting an observed measurement.
    if conversion:
        fields = [field for field in fields if not field["field"].startswith("measured_")]
    support = []
    for row in rows:
        evidence = {field["field"]: _field_statements(row, field) for field in fields}
        support.append({"concept_id": row["id"],
                        "literal_field_cues": {key: value for key, value in evidence.items() if value},
                        "missing_fields": [key for key, value in evidence.items() if not value]})
    return {"requested_fields": fields, "descriptive_goal": goal, "record_field_support": support,
            "field_check_scope": "necessary_literal_cues_not_semantic_entailment_or_scientific_validation"}


# A bounded bilingual subject vocabulary, separate from approximate retrieval.
# Every substantive query token must match: no fuzzy score, transliteration,
# stemming or winning-by-rank establishes a selection contract. Unknown words
# remain literal words. These surface forms apply to any records and IDs.
_SUBJECT_FORMS = (
    ("spectral", "спектральный", "спектральная", "спектральной", "спектральную", "спектральном"),
    ("chemistry", "химия", "химии", "химию"),
    ("line", "lines", "линия", "линии", "линий", "линиям", "линиях"),
    ("fraunhofer", "фраунгофер", "фраунгофера"),
    ("propagation", "распространение", "распространения", "распространении"),
    ("reflection", "отражение", "отражения", "отражении"),
    ("wave", "waves", "волна", "волны", "волн", "волне", "волнах"),
    ("liquid", "liquids", "жидкость", "жидкости", "жидкостей"),
    ("magnetic", "магнитный", "магнитного", "магнитная", "магнитной", "магнитные", "магнитных"),
    ("color", "colors", "colour", "colours", "цвет", "цвета", "цветов", "цветные", "цветных"),
    ("emission", "emissions", "излучение", "излучения", "излучений"),
    ("body", "bodies", "тело", "тела", "телу", "телом"),
    ("cosmos", "космос", "космоса"),
    ("analogy", "analogies", "аналогия", "аналогии", "аналогию"),
    ("seed", "seeds", "семя", "семена", "семени", "семенных"),
    ("atom", "atoms", "атом", "атомы", "атомов", "атома"),
    ("manifestation", "манифестация", "манифестации", "манифестацию", "проявление", "проявления"),
    ("demanifestation", "деманифестация", "деманифестации", "деманифестацию"),
    ("symbolic", "символический", "символическая", "символические", "символических", "символической"),
    ("cycle", "cycles", "цикл", "циклы", "циклов", "цикла"),
    ("inhalation", "вдох", "вдоха", "вдохов"),
    ("exhalation", "выдох", "выдоха", "выдохов"),
    ("transition", "transitions", "переход", "переходы", "переходов"),
)
_SUBJECT_ALIASES = {form: group[0] for group in _SUBJECT_FORMS for form in group}
_SUBJECT_JOINERS = set("a an the and of on in with и в во на о об по с со".split())


def _subject_terms(text):
    text = re.sub(r"(?<=\w)['’]s\b", "", text, flags=re.I)
    return {_SUBJECT_ALIASES.get(word, word) for word in words(text)
            if word not in _SUBJECT_JOINERS}


def _subject_phrase(text):
    """Ordered title anchors; relational words cannot become a bag of words.

    Two explicitly documented RU/EN noun-phrase equivalences bridge word
    order in the bounded vocabulary. Other word order is preserved, including
    in/above/below/within. No arbitrary permutation or fuzzy match is allowed.
    """
    text = re.sub(r"(?<=\w)['’]s\b", "", text, flags=re.I)
    # This explicitly documented compound is one term, distinct from
    # Manifestation. Never discard its negative prefix as a joiner.
    text = re.sub(r"\bde[\s\-‐‑–—]+manifestation\b", "demanifestation", text, flags=re.I)
    tokens = [_SUBJECT_ALIASES.get(word, word) for word in words(text)
              if word not in {"a", "an", "the", "and", "of", "on", "и", "о", "об", "по"}]
    phrase = " ".join(tokens)
    phrase = re.sub(r"\bwave (?:в|во) liquid\b", "liquid wave", phrase)
    phrase = re.sub(r"\bline fraunhofer\b", "fraunhofer line", phrase)
    return phrase.split()


def _subject_title_matches(subject, label):
    wanted, title = _subject_phrase(subject), _subject_phrase(label)
    # Historical is an editorial prefix in legacy titles, never a reason to
    # drop the modifier when the user explicitly requests it.
    title = [word for word in title if word not in {"historical"} - set(wanted)]
    return bool(wanted) and any(title[start:start + len(wanted)] == wanted
                               for start in range(len(title) - len(wanted) + 1))


def _literal_category(row):
    """The source entry must actually contain an editorial category clause."""
    description = row["description"].strip()
    marker = re.search(r"\b(?:term|термин)\s*:\s*(.+?)\s*[.]?$", description, re.I)
    if marker and words(marker.group(1)) == words(row["label"]):
        category = description[:marker.start()].strip()
        # A Term marker binds the entry name, but cannot turn arbitrary text
        # into classification. Require an affirmative class/type noun phrase
        # or an explicit editorial category predicate, with no unresolved or
        # negated assignment. These rules quote metadata, not graph edges.
        negative = re.search(
            r"\b(?:unknown|unrecorded|unspecified|unavailable|absent|missing|not|no|without|"
            r"if|might|could|rejected|withdrawn)\b"
            r"|\b(?:не|нет|без|если|отсутств\w*|недоступ\w*|неизвестн\w*|неустановлен\w*)\b", category, re.I)
        category_form = re.fullmatch(
            r"(?:(?:editorial )?(?:category|classification|type)\s*:\s*\w[^.!?;]*"
            r"|classified as \w[^.!?;]*"
            r"|(?:a |an )?(?:symbolic |author defined |proposed |historical )?"
            r"(?:model|framework|stages|levels|matrices|geometry|currents|patterns|schemes|cycles)\b[^.!?;]*"
            r"|(?:редакционная )?(?:категория|классификация|тип|класс)\s*:\s*\w[^.!?;]*"
            r"|(?:модель|схема)\b[^.!?;]*"
            r"|(?:авторск\w*|символическ\w*|предполагаем\w*)\s+(?:\w+\s+){0,4}"
            r"(?:стадии|уровни|матрицы|модель|модели|токи|геометрия|схемы|структуры|циклы)\b[^.!?;]*)[.]?",
            category, re.I)
        if category_form and not negative and not _EXAMPLE_OR_OTHER_SCOPE.search(category):
            return category
    return None


def _entry_classification_request(names):
    # Full sentences and exact entry names are required. A separate parent
    # record, a graph edge, causation or another requested value is not a
    # request for the named member's own editorial category.
    if len(names["records"]) != 1:
        return False
    text = " ".join(names["masked_words"])
    patterns = (
        r"what (?:broader |broad )?(?:author defined |recorded |stored )?"
        r"(?:framework|category|group) (?:contains|includes) the entry (?:called|titled|named) <entity>",
        r"(?:in the (?:catalog|catalogue|registry) )?what (?:broad |broader )?"
        r"(?:\w+ )?(?:subject|category|framework) does the <entity> entry belong to",
        r"what (?:sort|kind|type) of (?:\w+ ){1,4}does the (?:catalog|catalogue|registry) "
        r"associate with the entry (?:called|titled|named) <entity>",
        r"(?:к какой|какая) (?:категории|категория|группе|группа) "
        r"(?:в (?:каталоге|реестре) )?(?:относится|отнесена|содержит) (?:запись|карточка) <entity>",
        r"к какому (?:разделу|типу|классу) (?:в (?:каталоге|реестре) )?"
        r"(?:относится|отнесена) (?:запись|карточка) <entity>",
    )
    return any(re.fullmatch(pattern, text) for pattern in patterns)


def _page_locator(query):
    text = " ".join(words(query))
    patterns = (
        r"(?:где находится|найди|найдите|ищу|покажи|покажите) "
        r"(?:источниковедческую |источниковедческая )?(?:карточку|карточка|запись) "
        r"(?:о|об|по) (?P<subject>.+?) (?:привязанная к |привязанную к |на |к )?"
        r"(?:печатной )?странице (?P<page>\d+)(?: какая запись соответствует)?",
        r"(?:find|show|locate|where is) (?:the |a )?(?:source |registry |catalog )?"
        r"(?:card|record|entry) (?:about|on|for) (?P<subject>.+?) "
        r"(?:on|at|bound to) (?:printed |source )?page (?P<page>\d+)",
    )
    for pattern in patterns:
        match = re.fullmatch(pattern, text)
        if match and len(_subject_terms(match["subject"])) >= 2:
            return {"subject": match["subject"], "page": match["page"]}
    return None


def _scientific_status_locator(query):
    text = " ".join(words(re.sub(r"(?<=\w)['’]s\b", "", query, flags=re.I)))
    patterns = (
        r"how does the (?:catalog|catalogue|registry) (?:qualify|describe|record) "
        r"the scientific (?:status|validity) of (?P<subject>.+)",
        r"как (?:каталог|реестр) (?:характеризует|описывает) научный статус (?P<subject>.+)",
    )
    for pattern in patterns:
        match = re.fullmatch(pattern, text)
        if match and len(_subject_terms(match["subject"])) >= 2:
            return match["subject"]
    return None


def _status_statements(row):
    # A necessary keyword cue is insufficient to complete a refusal. Only a
    # whole direct status assertion qualifies; reported/rejected/hypothetical
    # quotations, another device and restricting suffixes do not match.
    pattern = (r"(?:scientific\s+(?:validity|support)\s+(?:is\s+)?(?:not\s+)?(?:established|verified)"
               r"|scientific\s+status\s*:\s*(?:historical|symbolic|unverified|verified)(?:\s+(?:claim|assertion|scheme))?"
               r"|научная\s+достоверность\s+(?:не\s+)?(?:установлена|подтверждена))[.]?")
    return [sentence.strip() for sentence in re.split(r"(?<=[.!?;])\s+|\n+", row["description"])
            if re.fullmatch(pattern, sentence.strip().rstrip(";"), re.I)]


def _page_locator_statements(row, page):
    # New positive completion requires a direct source-local page assertion,
    # stronger than the old necessary-only _field_statements cue. Unknown
    # suffixes, other-object prefixes, modal/denied/erroneous mentions fail.
    pattern = (r"(?:(?:(?:(?:the|a) )?source (?:card|record|illustration),\s*)?"
               r"(?:the )?(?:printed |source )?page(?: number)?\s*(?:(?:is|was)\s*)?[:№=]?\s*"
               + re.escape(page) + r"|"
               r"(?:источниковедческая (?:карточка|запись) по иллюстрации "
               r"[-\w]+\.(?:png|jpe?g|gif|webp|svg|tiff?),\s*)?"
               r"(?:печатная |исходная )?страница\s*[:№=]?\s*" + re.escape(page) + r")[.]?")
    return [statement for statement in _field_statements(row, {"field": "printed_page"})
            if re.fullmatch(pattern, statement.strip().rstrip(";"), re.I)]


def _direct_model_membership(clause, subject, label):
    """A complete affirmative membership clause, not mere co-occurrence."""
    model = r"[\W_]+".join(re.escape(word) for word in words(label))
    patterns = (
        r"(?:a |an |the )?(.+?) (?:are |is )?(?:elements? of|part of|in|within|inside) "
        r"(?:the )?" + model + r"(?: model)?[.]?",
        r"(.+?) (?:как |являются |является )?(?:элементы|элементами|части|частью) модели " + model + r"[.]?",
        r"(.+?) (?:находится |находятся )?в модели " + model + r"[.]?",
    )
    for pattern in patterns:
        match = re.fullmatch(pattern, clause.strip().rstrip(";"), re.I)
        if match and _subject_phrase(match[1]) == _subject_phrase(subject):
            return True
    return False


def _direct_component_description(clause, subject):
    """Affirmative description of this component, not a quoted mention."""
    if re.search(
            r"\b(?:if|might|could|may|would|perhaps|possibly|absent|unavailable|missing|"
            r"rejected|withdrawn|removed|adjacent|neighbou?ring|only|denied|claimed|not|no|without)\b"
            r"|\b(?:если|может|возможно|отсутств\w*|недоступ\w*|отвергнут\w*|соседн\w*|"
            r"удален\w*|удалён\w*|только|не|нет|без)\b", clause, re.I):
        return False
    predicate = re.fullmatch(r"(?:a |an |the )?(.+?) (?:is|are) ([^.!?;]+)[.]?",
                             clause.strip(), re.I)
    if predicate and _subject_phrase(predicate[1]) == _subject_phrase(subject):
        return True
    # Legacy cards can be short noun phrases rather than full sentences.
    # Allow explicit presentation modifiers; never discard unknown words or
    # invert arbitrary relational subjects. Analogy has one documented noun
    # phrase alternation, e.g. body-cosmos analogy / analogy of body and cosmos.
    wanted, actual = _subject_phrase(subject), _subject_phrase(clause)
    modifiers = {"symbolic", "qualitative", "illustration", "diagram", "символическая", "символический",
                 "символическое", "схема", "иллюстрация", "изображение"} - set(wanted)
    actual = [word for word in actual if word not in modifiers]
    def analogy_order(tokens):
        if tokens and tokens[-1] == "analogy":
            tokens = [tokens[-1]] + tokens[:-1]
        if tokens and tokens[0] == "analogy":
            tokens = [word for word in tokens if word != "between"]
        return tokens
    return analogy_order(actual) == analogy_order(wanted)


def _comparison_scope(query, rows, names):
    # The final model qualifier scopes the final conjunct. This contract only
    # prunes a context-only model record after the model has selected a unique,
    # fully supported record for every requested component. It does not infer
    # that the first component belongs to that model or create relationships.
    if names["ambiguous"] or len(names["records"]) != 1:
        return None
    scope = names["records"][0]
    label = r"[\W_]+".join(re.escape(word) for word in words(scope["label"]))
    match = re.fullmatch(
        r"(?:for a comparison of [\w\s–—-]+,\s*)?which records describe (.+?) "
        r"within (?:the )?" + label + r" model[?.]?",
        query.strip(), re.I)
    if not match:
        match = re.fullmatch(
            r"(?:для сравнения [\w\s–—-]+,\s*)?какие (?:записи|карточки) описывают (.+?) "
            r"в (?:рамках )?модели " + label + r"[?.]?", query.strip(), re.I)
    if not match:
        return None
    parts = re.split(r"\s+(?:and|и)\s+", match[1], flags=re.I)
    if len(parts) != 2 or any(len(_subject_terms(part)) < 2 for part in parts):
        return None
    required, matches = [], []
    for index, part in enumerate(parts):
        terms = _subject_terms(part)
        if index == len(parts) - 1:
            terms |= _subject_terms(scope["label"])
        supported = []
        for row in rows:
            clauses = [clause for clause in re.split(r"(?<=[.!?;])\s+|\n+", row["description"])
                       if not _EXAMPLE_OR_OTHER_SCOPE.search(clause)
                       and not re.search(r"\b(?:not|no|never|without|не|нет|без)\b", clause, re.I)]
            # A label alone cannot establish the requested component.
            if any(terms.issubset(_subject_terms(clause)) and
                   (_direct_component_description(clause, part) if index != len(parts) - 1 else
                    _direct_model_membership(clause, part, scope["label"]))
                   for clause in clauses):
                supported.append(row["id"])
        if len(supported) != 1:
            return None
        required.extend(supported)
        matches.append({"subject": part, "matching_ids": supported,
                        "model_scope_required": index == len(parts) - 1})
    if scope["id"] in required:
        return None
    return {"kind": "comparison_component_scope", "required_ids": list(dict.fromkeys(required)),
            "context_only_ids": [scope["id"]], "component_matches": matches,
            "qualifier_scope": "final_conjunct_only_no_inferred_membership_for_other_components"}


def _glossary_entry_query(query):
    """Parse an entire narrow enumeration request, preserving every qualifier."""
    if re.search(r"[;:!?]|[.](?=\s*\S)", query.rstrip(" ?.!")):
        return None
    text = " ".join(words(query))
    patterns = (
        r"(?:какие|назови|назовите|укажи|укажите) две (?:словарные|реестровые) "
        r"(?:позиции|записи|статьи|карточки) отдельно (?:называют|определяют|именуют) "
        r"(.+?) и (.+?) в разделе (.+)",
        r"which two (?:glossary|dictionary|registry) (?:entries|records) "
        r"(?:separately|individually) (?:name|define) (.+?) and (.+?) "
        r"in (?:the )?(.+?) (?:section|category)",
        r"which two (?:glossary|dictionary|registry) (?:entries|records) "
        r"(?:separately|individually) (?:name|define) (.+?) and (.+?) "
        r"in (?:the )?section (?:on|of) (.+)",
    )
    match = next((found for pattern in patterns if (found := re.fullmatch(pattern, text))), None)
    if not match:
        return None
    subjects, category = match.groups()[:2], match.group(3)
    if any(words(part)[-1] in {"and", "or", "of", "for", "in", "и", "или", "в", "для", "с"}
           for part in (*subjects, category)):
        return None
    wanted = [_subject_phrase(subject) for subject in subjects]
    if any(not phrase for phrase in wanted) or wanted[0] == wanted[1]:
        return None
    return subjects, category, wanted


def glossary_name_scope(query, concepts):
    """Scan all registry labels for this narrow request without changing rank.

    This is name-scope metadata, not an answer: category and visible-text
    support are checked independently by the selection policy. Duplicate
    translated names outside the model window remain visible to the policy.
    """
    parsed = _glossary_entry_query(query)
    if not parsed:
        return None
    wanted = parsed[2]
    return {"matching": "bounded_complete_title_aliases.v1",
            "scope": "complete_registry_name_scan_for_requested_titles",
            "records": [{"id": node["id"], "label": node["label"]} for node in concepts
                        if _subject_phrase(node["label"]) in wanted]}


def _glossary_category_head_matches(requested, recorded):
    # Strip only explicit editorial syntax. Prefixes and preceding modifiers
    # remain meaningful: non-symbolic cycles are not symbolic cycles.
    head, explicit = re.subn(r"^(?:(?:editorial|редакционная)\s+)?"
                            r"(?:category|classification|type|категория|классификация|тип|класс)\s*:\s*",
                            "", recorded.strip(), flags=re.I)
    head, classified = re.subn(r"^classified as\s+", "", head, flags=re.I)
    wanted, category = _subject_phrase(requested), _subject_phrase(head)
    if not wanted or category[:len(wanted)] != wanted:
        return False
    tail = category[len(wanted):]
    if not tail:
        return True
    # An explicit Category value must match in full. For a descriptive cycle
    # heading, permit only this bounded non-predicative noun enumeration.
    # Unknown restrictions, future assignments or relations never disappear
    # merely because the beginning resembles the requested heading.
    return (not explicit and not classified and wanted[-1] == "cycle"
            and all(word in {"manifestation", "inhalation", "exhalation", "transition"} for word in tail))


def _separate_glossary_entries(query, rows, name_scope):
    """Resolve two unique whole entry titles within recorded category text."""
    parsed = _glossary_entry_query(query)
    if (not parsed or not isinstance(name_scope, dict)
            or name_scope.get("matching") != "bounded_complete_title_aliases.v1"
            or name_scope.get("scope") != "complete_registry_name_scan_for_requested_titles"):
        return None
    subjects, category, wanted = parsed
    concepts = name_scope.get("records")
    if not isinstance(concepts, list) or any(not isinstance(node, dict) or not isinstance(node.get("id"), str)
            or not isinstance(node.get("label"), str) for node in concepts):
        return None
    by_id = {row["id"]: row for row in rows}
    required, support = [], []
    for subject, phrase in zip(subjects, wanted):
        matches = [node for node in concepts if _subject_phrase(node["label"]) == phrase]
        if len(matches) != 1 or matches[0]["id"] not in by_id:
            return None
        row = by_id[matches[0]["id"]]
        if _subject_phrase(row["label"]) != phrase:
            return None
        recorded_category = _literal_category(row)
        if not recorded_category or not _glossary_category_head_matches(category, recorded_category):
            return None
        required.append(row["id"])
        support.append({"concept_id": row["id"], "requested_title": subject,
                        "matched_title": row["label"], "recorded_category": recorded_category})
    if len(set(required)) != 2:
        return None
    return {"kind": "separate_glossary_entries", "required_ids": required,
            "requested_category": category, "literal_matches": support,
            "complete_raw_abstention": True,
            "scope": "two_separately_named_registry_entries_not_a_physical_relation"}


def _subject_scope_contract(query, rows, names, fields, glossary_scope):
    enumeration = _separate_glossary_entries(query, rows, glossary_scope) if not fields else None
    if enumeration:
        return enumeration
    """Explicit, inspectable scope contracts; source text remains unchanged."""
    by_id = {row["id"]: row for row in rows}
    if not fields and not names["ambiguous"] and _entry_classification_request(names):
        target = by_id.get(names["records"][0]["id"])
        category = _literal_category(target) if target else None
        if category:
            return {"kind": "named_entry_classification", "required_ids": [target["id"]],
                    "recorded_category": category, "complete_raw_abstention": False}
    locator = _page_locator(query)
    status_subject = _scientific_status_locator(query)
    if locator and any(field["field"] != "printed_page" for field in fields):
        locator = None
    if status_subject and fields:
        status_subject = None
    if locator or status_subject:
        subject = locator["subject"] if locator else status_subject
        terms = _subject_terms(subject)
        matches = []
        named_ids = {row["id"] for row in names["records"]}
        for row in rows:
            # A longer title with all the topic words cannot replace an exact
            # named entry (including one absent from the visible window).
            if named_ids and row["id"] not in named_ids:
                continue
            if not _subject_title_matches(subject, row["label"]):
                continue
            statements = (_page_locator_statements(row, locator["page"]) if locator
                          else _status_statements(row))
            if statements:
                matches.append({"concept_id": row["id"], "literal_support": statements})
        # Ambiguous locators do not choose an arbitrary winner. No threshold
        # or retrieval rank is used; a single complete match is necessary.
        if len(matches) == 1:
            return {"kind": "topic_page_locator" if locator else "recorded_scientific_status",
                    "subject": subject, "subject_terms": sorted(terms),
                    "subject_phrase": _subject_phrase(subject),
                    "required_ids": [matches[0]["concept_id"]], "literal_matches": matches,
                    "requested_page": locator["page"] if locator else None,
                    "complete_raw_abstention": True}
    return _comparison_scope(query, rows, names) if not fields else None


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
    families = [family for family, (_, aliases) in _UNIT_FAMILIES.items()
                if family != "angular_speed" and aliases.intersection(residual)]
    if _electric_field_unit_requested(_query_without_named_labels(context.get("query", ""), names)):
        families.append("electric_field_strength")
        # A metre in volts/metre does not ask for independent length calibration.
        if not re.search(_MEASUREMENTS["length"][1] + r"|" + _MEASUREMENTS["distance"][1],
                         " ".join(residual), re.I):
            families = [family for family in families if family != "length"]
    angular_text = _scientific_request_text(names, context.get("query", ""))
    if _angular_speed_unit_requested(angular_text):
        if "angular_speed" not in families:
            families.append("angular_speed")
    # A negated angular clause can still contain the word 'degrees'; remove
    # that compound-unit alias without adding its cancelled rate demand.
    angular_raw = _query_without_named_labels(context.get("query", ""), names)
    if _angular_speed_unit_requested(angular_raw):
        remaining = re.sub(_MEASUREMENTS["rotation_speed"][1], " ", angular_raw, flags=re.I)
        remaining = re.sub(_UNIT_FAMILIES["angular_speed"][0] + _UNIT_END, " ", remaining)
        if not re.search(_MEASUREMENTS["angle"][1], remaining, re.I):
            families = [family for family in families if family != "angle"]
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
    fact_support = requested_fact_support(rows, names, conversion=convert, query=context.get("query", ""))
    subject_scope = (_subject_scope_contract(context.get("query", ""), rows, names,
                                           fact_support["requested_fields"], context.get("glossary_name_scope"))
                     if intent == "other" and not names["ambiguous"] else None)
    return {"version": POLICY_VERSION, "intent": intent,
            "named_records": names["records"], "ambiguous_names": names["ambiguous"],
            "required_named_ids": named_ids,
            "missing_visible_named_ids": [cid for cid in named_ids if cid not in visible_ids],
            "calibration_requirements": families if convert else [],
            "calibration_scope": "all_explicitly_named_records" if named_ids else "candidate_checks_not_all_required",
            "calibration_evidence": calibration, "missing_calibration": calibration_missing,
            "attribution_limitations": attribution_evidence, "missing_attribution_limitations": missing_attribution,
            **fact_support, "subject_scope": subject_scope,
            "scope": "registry_text_selection_not_scientific_validation"}


def selector_request_hints(context):
    """The small diagnostic projection actually sent to the selector.

    Keep the complete contract for audit and pipeline checks. Repeating every
    candidate ID and its excerpts here gives unrelated field matches a second
    presentation next to the question; it is not additional evidence. These
    hints contain no candidate IDs, scores, field excerpts or suggested answer.
    """
    contract = selection_contract(context)
    fields = contract["requested_fields"]
    hints = {"version": SELECTOR_HINTS_VERSION,
             "intent": contract["intent"] if contract["intent"] != "other" else
                       ("specific_facts" if fields else contract["descriptive_goal"])}
    named_ids = set(contract["required_named_ids"])
    if contract["intent"] in {"registry_lookup", "registry_comparison", "registry_attribution_limitations"}:
        hints["named_text_targets"] = [row["label"] for row in contract["named_records"]]
        if contract["intent"] == "registry_lookup":
            hints["answer_scope"] = "stored_registry_wording_and_ids"
    elif named_ids:
        hints["named_subjects"] = [row["label"] for row in contract["named_records"]]
    if contract["ambiguous_names"]:
        hints["ambiguous_names"] = True
    if contract["missing_visible_named_ids"]:
        hints["named_context_incomplete"] = True
    if contract["descriptive_goal"] == "recorded_assertion_lookup":
        hints["answer_scope"] = "locate_recorded_assertion_not_establish_its_truth"
    if contract["subject_scope"]:
        subject_scope = contract["subject_scope"]
        hints["selection_scope"] = subject_scope["kind"]
        if subject_scope["kind"] == "comparison_component_scope":
            hints["qualifier_scope"] = subject_scope["qualifier_scope"]
        elif subject_scope["kind"] == "recorded_scientific_status":
            hints["answer_scope"] = "quote_recorded_scientific_status_not_establish_scientific_truth"
    if fields:
        hints["requested_fields"] = fields
        # A nearby record's page or measurement does not supply a named
        # subject's missing field. Multiple named records may still provide
        # complementary requested parts; this is not per-field entailment.
        present = {field for row in contract["record_field_support"]
                   if not named_ids or row["concept_id"] in named_ids
                   for field in row["literal_field_cues"]}
        missing = [field["field"] for field in fields if field["field"] not in present]
        if missing:
            hints["missing_literal_fields"] = missing
    if contract["calibration_requirements"]:
        hints["calibration_quantities"] = contract["calibration_requirements"]
        if named_ids:
            absent = {row["quantity_family"] for row in contract["missing_calibration"]
                      if row["concept_id"] in named_ids}
            missing = [family for family in contract["calibration_requirements"] if family in absent]
        else:
            present = {row["quantity_family"] for row in contract["calibration_evidence"]}
            missing = [family for family in contract["calibration_requirements"] if family not in present]
        if missing:
            hints["missing_literal_calibration"] = missing
    return hints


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
    subject_scope = contract.get("subject_scope")
    if subject_scope and not reason:
        required = subject_scope["required_ids"]
        if subject_scope["kind"] == "comparison_component_scope":
            if set(required).issubset(selected_ids):
                effective = [cid for cid in effective if cid not in subject_scope["context_only_ids"]]
                if set(effective) != set(selected_ids):
                    reason = "exclude_context_only_model_record"
        elif selected_ids or subject_scope["complete_raw_abstention"]:
            effective = list(required)
            if set(effective) != set(selected_ids):
                reason = "complete_supported_" + subject_scope["kind"]
    if effective and contract["requested_fields"]:
        supported = {field for row in contract["record_field_support"] if row["concept_id"] in effective
                     for field in row["literal_field_cues"]}
        missing = [field["field"] for field in contract["requested_fields"] if field["field"] not in supported]
        if missing:
            effective, reason = [], "missing_explicit_requested_fact"
    changed = set(effective) != set(selected_ids)
    return effective, {"version": POLICY_VERSION, "applied": True, "changed": changed,
                       "reason": reason, "contract": contract,
                       "model_selected_ids": list(selected_ids), "effective_ids": effective}
