"""Deterministic bilingual lexical ranking, without model or benchmark access.

Field-weighted BM25 discounts catalogue boilerplate. A small public, inspectable
RU/EN search vocabulary and conservative affix normalization improve inflected
queries. These are retrieval hints, never source text, evidence or answer IDs.
This is not a general translator or a linguistic lemmatizer.
"""
from collections import Counter
import math
import re
import unicodedata

VERSION = "bilingual_field_bm25.v1"
PARAMETERS = {"k1": 1.2, "b": 0.75, "label_weight": 3.0}

_STOP = set("""
a an the and or of to from for in on at by with as is are was were be been being
this that these those it its which what where how can could would should i we
you me my your our their they them find looking need needed please give show
entry entries record records registry catalogue catalog card cards term terms
description described describes describe topic question study among fit fits
в во на и или а но о об обо от из с со к ко у по за для при до над под
это этот эта эти того этой данной данный каких какой какая какое какие как где
что чтобы чем которого которые которую которой который мне меня нам мой ваша
вашей свой есть быть был была были было будет можно нужно нужна нужны нужен
найти ищу дайте дай покажи указатель открыть подходит подойдут выбрать
запись записи записью карточка карточки карточку карточке
реестр реестра реестре каталога каталоге каталог термин термина тема темы
именно отдельно прямо также пожалуйста общее пример примера соответствуют
""".split())

_NUMBERS = (
    ("zero", "ноль"), ("one", "один", "одна", "одно"), ("two", "два", "две", "двух"),
    ("three", "три", "трех", "тремя"), ("four", "четыре", "четырех", "четырьмя"),
    ("five", "пять", "пяти"), ("six", "шесть", "шести"), ("seven", "семь", "семи"),
    ("eight", "восемь", "восьми"), ("nine", "девять", "девяти"),
    ("ten", "десять", "десяти"), ("eleven", "одиннадцать", "одиннадцати"),
    ("twelve", "двенадцать", "двенадцати"), ("thirteen", "тринадцать", "тринадцати"),
    ("fourteen", "четырнадцать", "четырнадцати"), ("fifteen", "пятнадцать", "пятнадцати"),
    ("sixteen", "шестнадцать", "шестнадцати"), ("seventeen", "семнадцать", "семнадцати"),
    ("eighteen", "восемнадцать", "восемнадцати"), ("nineteen", "девятнадцать", "девятнадцати"),
)
_NUMERIC = {word: str(number) for number, forms in enumerate(_NUMBERS) for word in forms}
for _number, _forms in ((20, ("twenty", "двадцать", "двадцати")),
                         (30, ("thirty", "тридцать", "тридцати")),
                         (40, ("forty", "сорок", "сорока")),
                         (50, ("fifty", "пятьдесят", "пятидесяти")),
                         (60, ("sixty", "шестьдесят", "шестидесяти")),
                         (70, ("seventy", "семьдесят", "семидесяти")),
                         (80, ("eighty", "восемьдесят", "восьмидесяти")),
                         (90, ("ninety", "девяносто")),
                         (100, ("hundred", "сто", "ста"))):
    _NUMERIC.update({word: str(_number) for word in _forms})

# Search equivalences apply to arbitrary records. No IDs, questions, case
# labels, source assertions or benchmark files are consulted here.
_VOCABULARY = (
    ("horizontal", "горизонтальный"), ("vertical", "вертикальный"),
    ("axis", "axes", "ось", "оси", "осевой"), ("spiral", "спираль", "спиральный"),
    ("polar", "полярный"), ("coordinate", "координата"),
    ("circle", "окружность", "круг"), ("ring", "кольцо", "колец"),
    ("radial", "радиальный"), ("flower", "floral", "цветочный", "цветок"),
    ("symmetry", "симметрия"), ("cyclic", "циклический"),
    ("node", "узел", "узлы", "узлов"), ("shield", "щит"),
    ("grid", "lattice", "решетка"), ("light", "свет", "световой"),
    ("wheel", "колесо"), ("system", "система"), ("chakra", "чакра"),
    ("manifestation", "проявление", "манифестация"),
    ("demanifestation", "деманифестация"), ("transduction", "трансдукция"),
    ("element", "элемент"), ("carbon", "углерод"), ("oxygen", "кислород"),
    ("earth", "земля"), ("water", "вода"), ("fire", "огонь"), ("air", "воздух"),
    ("wave", "волна"), ("liquid", "fluid", "жидкость"),
    ("reflection", "отражение"), ("propagation", "распространение"),
    ("ray", "луч"), ("ordinary", "обыкновенный"), ("extraordinary", "необыкновенный"),
    ("polarizer", "поляризатор"), ("analyzer", "анализатор"),
    ("magnetic", "магнитный"), ("diamagnetic", "диамагнитный", "диамагнетизм"),
    ("transverse", "поперечный"), ("alignment", "orientation", "ориентация"),
    ("solar", "солнечный"), ("atmosphere", "атмосфера"), ("eclipse", "затмение"),
    ("vision", "зрение"), ("ether", "эфир"), ("vital", "жизненный"),
    ("human", "человек", "человеческий"), ("body", "тело"), ("brain", "мозг"),
    ("machine", "машина"), ("signal", "сигнал"), ("network", "сеть"),
    ("social", "социальный"), ("identity", "идентичность"), ("ladder", "лестница"),
    ("eternal", "вечный"), ("motion", "движение"), ("perpetual", "непрерывный"),
    ("geometry", "geometric", "геометрия", "геометрический"),
    ("number", "число"), ("page", "страница"), ("figure", "рисунок"),
)

_RU_SUFFIXES = tuple(sorted(set("""
иями ями ами иях ого его ому ему ими ыми
ий ый ой ая яя ое ее ые ие ых их ую юю ом ем ам ям ах ях
иям ию ия ей ею ою
а я ы и у ю е о ь
""".split()), key=lambda suffix: (-len(suffix), suffix)))


def _stem(word):
    if word in _NUMERIC:
        return _NUMERIC[word]
    if re.fullmatch(r"[а-я]+", word) and len(word) > 4:
        # Keep a substantial stem; this is only an approximate search feature.
        for suffix in _RU_SUFFIXES:
            if word.endswith(suffix) and len(word) - len(suffix) >= 4:
                return word[:-len(suffix)]
    if re.fullmatch(r"[a-z]+", word) and len(word) > 4:
        if word.endswith("ies"):
            return word[:-3] + "y"
        for suffix in ("ing", "ed"):
            if word.endswith(suffix) and len(word) - len(suffix) >= 4:
                return word[:-len(suffix)]
        if word.endswith("s") and not word.endswith(("ss", "is", "us")):
            return word[:-1]
    return word


_ALIASES = {_stem(word): group[0] for group in _VOCABULARY for word in group}


def terms(text):
    normalized = unicodedata.normalize("NFKC", str(text)).casefold().replace("ё", "е")
    normalized = re.sub(r"\bde[-‐‑–—\s]+manifestation\b", "demanifestation", normalized)
    result = []
    for word in re.findall(r"[^\W_]+", normalized):
        if word in _STOP or (len(word) < 2 and not word.isdecimal()):
            continue
        stem = _stem(word)
        result.append(_ALIASES.get(stem, stem))
    return result


def rank(concepts, query):
    """Return scores plus matched search features; exact names are handled above."""
    query_terms = set(terms(query))
    documents, frequencies = [], Counter()
    for node in concepts:
        labels, descriptions = Counter(terms(node["label"])), Counter(terms(node.get("description", "")))
        weighted = {term: PARAMETERS["label_weight"] * labels[term] + descriptions[term]
                    for term in labels.keys() | descriptions.keys()}
        frequencies.update(weighted.keys())
        documents.append((node["id"], weighted, sum(weighted.values())))
    average_length = sum(length for _, _, length in documents) / max(1, len(documents))
    result = []
    for identifier, document, length in documents:
        matched = sorted(query_terms & document.keys())
        score = 0.0
        for term in matched:
            tf = document[term]
            idf = math.log1p((len(documents) - frequencies[term] + 0.5) / (frequencies[term] + 0.5))
            normalization = PARAMETERS["k1"] * (1 - PARAMETERS["b"] + PARAMETERS["b"] * length / max(1, average_length))
            score += idf * tf * (PARAMETERS["k1"] + 1) / (tf + normalization)
        if score > 0:
            result.append((score, identifier, matched))
    return sorted(result, key=lambda row: (-row[0], row[1]))
