#!/usr/bin/env python3
"""Deterministically render bibliography documentation from canonical JSON.

The generator updates Markdown only. Metadata review, located source passages,
provisional work identity and scientific-claim flags remain separate measures.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import html
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

if __package__:
    from .audit_bibliography import metadata_followup_records
    from .bibliography_dedup import identity_audit
    from .page_review import validate_reviews, location_counts
else:
    from audit_bibliography import metadata_followup_records
    from bibliography_dedup import identity_audit
    from page_review import validate_reviews, location_counts

ROOT = Path(__file__).resolve().parents[1]
INPUTS = ("data/catalog.json", "data/references.json", "data/page_attributions.json",
          "data/bibliography_identity_decisions.json")
OUTPUTS = ("bibliography-expanded.md", "references-by-concept.md", "bibliography-coverage-audit.md")


def text(value):
    """Escape canonical data as Markdown text, including table separators."""
    value = " ".join(str(value if value is not None else "не указано").split())
    value = html.escape(value, quote=False).replace("|", "&#124;")
    return re.sub(r"([\\\[\]`*_])", r"\\\1", value)


def destination(value):
    value = str(value or "")
    parsed = urlsplit(value)
    if parsed.scheme not in {"https", "http"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Documentation source URL must be an HTTP(S) URL without credentials")
    return "<" + value.replace("<", "%3C").replace(">", "%3E").replace("\n", "%0A").replace("\r", "%0D") + ">"


def link(label, url):
    return f"[{text(label)}]({destination(url)})"


def ref_link(rid):
    return "[" + rid + "]"


def anchor(prefix, value):
    return prefix + "-" + re.sub(r"[^a-z0-9-]+", "-", str(value).lower()).strip("-")


def yesno(value):
    return "да" if value else "нет"


def prepare(catalog, references, passages_document, identity_document, hashes=None):
    records = references["records"]
    lookup = {r["id"]: r for r in records}
    concepts = {c["id"]: c for c in catalog}
    if len(lookup) != len(records) or references.get("count") != len(records):
        raise ValueError("Duplicate reference ID or reference count mismatch")
    if len(concepts) != len(catalog):
        raise ValueError("Duplicate concept ID")
    if len({rid.casefold() for rid in lookup}) != len(lookup):
        raise ValueError("Reference IDs collide as Markdown link labels")
    if any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]*", rid) for rid in lookup):
        raise ValueError("Reference IDs must be safe exact Markdown labels")
    for r in records:
        destination(r["url"])
    reverse = defaultdict(list)
    categories = defaultdict(list)
    for c in sorted(catalog, key=lambda x: x["id"]):
        if type(c["id"]) is not int or c["id"] <= 0:
            raise ValueError("Concept IDs must be positive integers")
        bibliography = c["bibliography"]
        ids = bibliography["reference_ids"]
        if len(set(ids)) != len(ids) or set(ids) - set(lookup):
            raise ValueError("Duplicate or unknown reference for concept " + str(c["id"]))
        for field in ("primary_source_verified", "scientific_evidence_for_claim"):
            if type(bibliography.get(field)) is not bool:
                raise ValueError("Evidence flags must be explicit booleans")
        for rid in ids:
            reverse[rid].append(c["id"])
        categories[c["category"]].append(c)
    verified = validate_reviews(passages_document["reviews"], catalog, references)
    identity = identity_audit(records, identity_document["decisions"])
    by_ref, by_concept, by_pair = defaultdict(list), defaultdict(list), defaultdict(list)
    for p in sorted(verified, key=lambda x: (x["concept_id"], x["reference_id"], x["id"])):
        by_ref[p["reference_id"]].append(p)
        by_concept[p["concept_id"]].append(p)
        by_pair[p["concept_id"], p["reference_id"]].append(p)
    reviewed = {r["id"] for r in records if r.get("verification") == "editor-reviewed-metadata"}
    links = sum(len(c["bibliography"]["reference_ids"]) for c in catalog)
    summary = {
        "concepts": len(catalog), "references": len(records), "thematic_links": links,
        "metadata_reviewed": len(reviewed), "located_passages": len(verified),
        **location_counts(verified),
        "links_with_passages": len(by_pair), "concepts_with_passages": len(by_concept),
        "references_with_passages": len(by_ref), "pending_passage_links": links - len(by_pair),
        "human_reviewed_passages": sum(p["review_method"] == "human_source_review" for p in verified),
        "ai_assisted_passages": sum(p["review_method"] == "ai_assisted_source_review" for p in verified),
        "scientific_claim_flags": sum(c["bibliography"]["scientific_evidence_for_claim"] for c in catalog),
        "primary_source_flags": sum(c["bibliography"]["primary_source_verified"] for c in catalog),
        "concepts_without_links": sum(not c["bibliography"]["reference_ids"] for c in catalog),
        "unlinked_references": sorted(set(lookup) - set(reverse)),
        "provisional_works": identity["provisional_work_count"],
        "provisional_manifestations": identity["provisional_manifestation_count"],
    }
    return {"catalog": sorted(catalog, key=lambda c: c["id"]), "records": sorted(records, key=lambda r: r["id"]),
            "lookup": lookup, "concepts": concepts, "categories": dict(sorted(categories.items())),
            "reverse": reverse, "verified": verified, "passages_document": passages_document,
            "by_ref": by_ref, "by_concept": by_concept, "by_pair": by_pair,
            "reviewed": reviewed, "identity": identity, "summary": summary, "hashes": hashes or {}}


def load(root=ROOT):
    content = {name: (root / name).read_bytes() for name in INPUTS}
    values = {name: json.loads(raw) for name, raw in content.items()}
    return prepare(*(values[name] for name in INPUTS),
                   hashes={name: hashlib.sha256(raw).hexdigest() for name, raw in content.items()})


def header(title):
    return [f"# {title}", "", "<!-- Generated by concept_engine/render_bibliography_docs.py. Edit canonical JSON, then regenerate. -->", "",
            "Страница автоматически собрана из канонических данных. [Процесс сверки](automated-bibliography.md) описывает статусы и порядок обновления.", ""]


def summary_table(state):
    s = state["summary"]
    rows = [("Концепции", s["concepts"]), ("Библиографические записи", s["references"]),
            ("Тематические связи «концепция — запись»", s["thematic_links"]),
            ("Записи с editor-reviewed-metadata", s["metadata_reviewed"]),
            ("Записи атрибуции фрагментов, прошедшие структурную проверку", s["located_passages"]),
            ("Различные проверенные PDF-страницы", s["unique_pdf_pages"]),
            ("Различные проверенные HTML-разделы", s["unique_html_sections"]),
            ("Различные проверенные JATS-таблицы", s.get("unique_jats_tables", 0)),
            ("Пары «концепция — запись» с локализованным отрывком", s["links_with_passages"]),
            ("Концепции с научным подтверждением по отдельному флагу каталога", s["scientific_claim_flags"]),
            ("Предварительные группы произведений", s["provisional_works"])]
    return ["| Показатель | Значение |", "| --- | ---: |"] + [f"| {label} | {value} |" for label, value in rows] + [""]


def policy():
    return [
        "## Как различать уровни проверки", "",
        "**Метаданные:** `editor-reviewed-metadata` означает проверку библиографической записи по указанным в ней источникам. Для нового пакетного импорта это редакторский отбор по контексту и сопоставление DOI, названия, состава авторов, года и типа публикации с привязанными снимками метаданных. Исправление ошибочно записанных в авторы организаций требует отдельного первичного подтверждения. Crossref хранит депонированные издателями сведения; наличие DOI, тип `journal-article` и совпадение реквизитов сами по себе не доказывают прохождение рецензирования, качество исследования или поддержку конкретного утверждения.", "",
        "**Отрывок:** статус `verified` в `page_attributions.json` означает, что определённый фрагмент найден в указанном PDF/HTML/JATS и записан с локатором и методом проверки. Отрывок может документировать слова автора, служить сравнением или задавать математическое определение. Он не означает прочтения всего произведения, человеческого одобрения или научной доказанности концепции.", "",
        "**Научное утверждение:** счётчик берётся только из отдельного булева флага `scientific_evidence_for_claim` в каталоге. Генератор не устанавливает этот флаг и не выводит его из числа ссылок, статуса метаданных или найденных цитат. Для содержательной оценки требуется отдельное рассмотрение конкретного утверждения и границ применимости доказательств.", "",
        "**Произведение и издание:** принятые связи тождества задают предварительные группы. Число полностью проверенных самостоятельных произведений не установлено. Общность произведения не означает тождества изданий, переводов или текста; отдельные записи сохраняются.", "",
    ]


def category_table(state):
    rows = ["| Категория | Концепций | Связей | Разных записей | Метаданные проверены | Пар с отрывком | Научных флагов |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for category, concepts in state["categories"].items():
        ids = {rid for c in concepts for rid in c["bibliography"]["reference_ids"]}
        concept_ids = {c["id"] for c in concepts}
        pairs = sum(cid in concept_ids for cid, _ in state["by_pair"])
        rows.append(f"| {text(category)} | {len(concepts)} | {sum(len(c['bibliography']['reference_ids']) for c in concepts)} | {len(ids)} | {len(ids & state['reviewed'])} | {pairs} | {sum(c['bibliography']['scientific_evidence_for_claim'] for c in concepts)} |")
    return rows + ["", "Одна запись может относиться к нескольким категориям; числа разных записей по строкам не суммируются в общий размер библиографии.", ""]


def fingerprints(state):
    rows = ["## Воспроизводимость", "", "Генерация не обращается к сети и не меняет JSON. Контрольные суммы относятся к точным исходным файлам; время запуска в документ не включается.", "",
            "| Канонический файл | SHA-256 |", "| --- | --- |"]
    rows += [f"| `{name}` | `{value}` |" for name, value in sorted(state["hashes"].items())]
    rows += ["", "```bash", "python concept_engine/render_bibliography_docs.py",
             "python concept_engine/render_bibliography_docs.py --check", "```", ""]
    return rows


def definitions(state, ids=None):
    ids = sorted(state["lookup"] if ids is None else ids)
    return [""] + [f"[{rid}]: {destination(state['lookup'][rid]['url'])}" for rid in ids] + [""]


def bibliographic_details(record):
    pieces = []
    for key in ("journal", "booktitle", "container_title", "publisher", "volume", "issue", "pages", "article_number", "edition"):
        value = record.get(key)
        if value:
            labels = {"journal": "журнал", "booktitle": "сборник", "container_title": "издание", "publisher": "издатель", "volume": "том", "issue": "выпуск", "pages": "страницы записи", "article_number": "номер статьи", "edition": "редакция"}
            pieces.append(labels[key] + ": " + text(value))
    for key, label in (("doi", "DOI"), ("isbn", "ISBN"), ("container_isbn", "ISBN сборника")):
        if record.get(key):
            value = record[key]
            pieces.append(label + ": " + text(", ".join(value) if isinstance(value, list) else value))
    return "; ".join(pieces)


def render_expanded(state):
    rows = header("Библиография KEUM — текущий реестр") + summary_table(state) + policy()
    domains = defaultdict(list)
    for r in state["records"]:
        domains[r.get("domain") or "unclassified"].append(r)
    rows += ["## Предметные области", "", "| Область | Записей | Метаданные проверены | Записей с отрывком |",
             "| --- | ---: | ---: | ---: |"]
    for domain, records in sorted(domains.items()):
        rows.append(f"| {text(domain)} | {len(records)} | {sum(r['id'] in state['reviewed'] for r in records)} | {sum(bool(state['by_ref'].get(r['id'])) for r in records)} |")
    rows += ["", "## Записи и границы использования", "",
             "Ссылки на каталоги или поисковую выдачу сохраняют исходный статус. Диапазон страниц в библиографических реквизитах не равен постраничной атрибуции конкретного утверждения.", ""]
    for r in state["records"]:
        rid = r["id"]
        rows += [f'<a id="{anchor("ref", rid)}"></a>', f"### {rid} — {text(r['title'])}", "",
                 f"{text(r.get('author') or 'Автор не указан')} ({text(r.get('year') or 'год не указан')}). {link('Источник / библиографическая запись', r['url'])}.", "",
                 f"Тип: `{text(r.get('source_type'))}`; статус: `{text(r.get('verification'))}`; область: `{text(r.get('domain'))}`. Связей с концепциями: **{len(state['reverse'].get(rid, []))}**; локализованных отрывков: **{len(state['by_ref'].get(rid, []))}**.", ""]
        details = bibliographic_details(r)
        if details:
            rows += [details + ".", ""]
        if r.get("scope"):
            rows += ["**Границы использования:** " + text(r["scope"]), ""]
        review = r.get("review") or {}
        if review:
            parts = []
            if review.get("reviewer"):
                parts.append("проверяющий: " + text(review["reviewer"]))
            if review.get("reviewed_at"):
                parts.append("дата: " + text(review["reviewed_at"]))
            if review.get("review_method"):
                parts.append("метод: " + text(review["review_method"]))
            if review.get("metadata_source"):
                parts.append(link("источник метаданных", review["metadata_source"]))
            if review.get("full_text_reviewed") is not None:
                parts.append("флаг полного текста: " + yesno(review["full_text_reviewed"]))
            if parts:
                rows += ["**Происхождение проверки:** " + "; ".join(parts) + ".", ""]
        if state["by_ref"].get(rid):
            locators = [f"[{p['id']}](bibliography-coverage-audit.md#{anchor('passage', p['id'])})" for p in state["by_ref"][rid]]
            rows += ["**Отдельные проверки отрывков:** " + ", ".join(locators) + ".", ""]
    rows += fingerprints(state)
    return "\n".join(rows)


def render_index(state):
    rows = header("Указатель источников по концепциям") + summary_table(state)
    rows += ["Каждый ID источника в таблице ведёт на точный URL из `references.json`. Полные реквизиты и ограничения приведены в [реестре источников](bibliography-expanded.md). Тематическая связь сохранена точно из `catalog.json` и не означает подтверждения утверждения.", "",
             "`Отрывки` — отдельные прошедшие проверку записи с локаторами; `Научный флаг` — отдельное поле каталога. Наличие отрывка не меняет этот флаг.", ""]
    for category, concepts in state["categories"].items():
        rows += ["## " + text(category), "", "| ID | Концепция | Точные тематические ссылки | Отрывки | Научный флаг |",
                 "| ---: | --- | --- | --- | --- |"]
        for c in concepts:
            refs = ", ".join(ref_link(rid) for rid in c["bibliography"]["reference_ids"]) or "нет"
            passages = ", ".join(f"[{p['id']}](bibliography-coverage-audit.md#{anchor('passage', p['id'])})" for p in state["by_concept"].get(c["id"], [])) or "нет"
            rows.append(f'| <a id="concept-{c["id"]}"></a>{c["id"]} | {text(c["name"])} | {refs} | {passages} | {yesno(c["bibliography"]["scientific_evidence_for_claim"])} |')
        rows.append("")
    rows += fingerprints(state) + definitions(state)
    return "\n".join(rows)


def locator_label(passage):
    locator = passage["locator"]
    if locator["kind"] == "pdf_page":
        return f"печатная с. {locator['printed_page']}; PDF {locator['pdf_page_index'] + 1}/{locator['pdf_page_count']}; {locator['section']}"
    if locator["kind"] == "jats_table":
        return "JATS: " + locator["table_label"] + "; ID " + locator["table_id"]
    if locator["kind"] == "html_section":
        return "HTML: " + locator["section"] + "; " + locator["paragraph_hint"]
    raise ValueError("Unsupported passage locator kind")


def render_audit(state):
    s, identity = state["summary"], state["identity"]
    rows = header("Аудит библиографического покрытия KEUM") + summary_table(state)
    extra = [("Концепции без ссылок", s["concepts_without_links"]),
             ("Записи без связей с концепциями", len(s["unlinked_references"])),
             ("Концепции с найденными отрывками", s["concepts_with_passages"]),
             ("Записи с найденными отрывками", s["references_with_passages"]),
             ("Тематические пары, ещё не имеющие отрывка", s["pending_passage_links"]),
             ("Отрывки: проверка человеком", s["human_reviewed_passages"]),
             ("Отрывки: проверка с участием ИИ", s["ai_assisted_passages"]),
             ("Отдельные флаги primary_source_verified в каталоге", s["primary_source_flags"]),
             ("Предварительные группы изданий/публикаций", s["provisional_manifestations"]),
             ("Полностью проверенное число самостоятельных произведений", "не установлено")]
    rows += ["| Дополнительный показатель | Значение |", "| --- | ---: |"]
    rows += [f"| {label} | {value} |" for label, value in extra] + [""]
    rows += policy() + ["## Покрытие по категориям", ""] + category_table(state)
    rows += ["## Исходные статусы библиографических записей", "", "| Статус verification | Записей |", "| --- | ---: |"]
    rows += [f"| `{text(status)}` | {count} |" for status, count in sorted(Counter(r.get("verification", "missing") for r in state["records"]).items())]
    rows += ["", "Статусы `verified-landing`, `verified-article` и другие прежние обозначения приведены буквально и не прибавляются автоматически к счётчику `editor-reviewed-metadata`.", ""]
    metadata_queue = metadata_followup_records(state["records"])
    rows += ["## Очередь уточнения библиографических реквизитов", "",
             f"**{len(metadata_queue)} записей** имеют статус поискового, библиографического или институционального указателя. Для них требуется установить конкретное издание, перевод, документ или версию и подтвердить реквизиты. Это не число ошибок API, ложных источников или неустановленных произведений; само отсутствие DOI не является ошибкой.", "",
             "Счётчик включает `bibliographic-search`, `bibliographic-pointer`, `doi-pointer` и `institution-homepage`. Ранее `bibliographic-pointer` пропускался; теперь Sefer HaBahir явно включён в очередь. Проверка метаданных и поиск подтверждающего отрывка остаются разными задачами.", "",
             "| Запись | Название | Текущий статус |", "| --- | --- | --- |"]
    rows += [f"| {ref_link(r['id'])} | {text(r['title'])} | `{text(r['verification'])}` |" for r in metadata_queue]
    rows += ["", "## Локализованные отрывки", ""]
    if not state["verified"]:
        rows += ["В каноническом реестре пока нет отрывков, прошедших структурную проверку.", ""]
    else:
        rows += ["| Запись проверки | Концепция | Источник | Наблюдаемый локатор | Метод | Характер связи |",
                 "| --- | ---: | --- | --- | --- | --- |"]
        for p in sorted(state["verified"], key=lambda p: p["id"]):
            rows.append(f'| <a id="{anchor("passage", p["id"])}"></a>{text(p["id"])} | [{p["concept_id"]}](references-by-concept.md#concept-{p["concept_id"]}) | {ref_link(p["reference_id"])} | {link(locator_label(p), p["source_url"])} | `{text(p["review_method"])}` | `{text(p["relation"])}` |')
        rows += ["", "Нумерация PDF в этой таблице показана с единицы для чтения; в JSON сохраняется нулевой `pdf_page_index`. HTML-разделы и JATS-таблицы не получают вымышленных номеров страниц.", ""]
        for p in sorted(state["verified"], key=lambda p: p["id"]):
            rows += [f"**{text(p['id'])}:** {text(p['statement'])}", "",
                     f"Граница интерпретации: {text(p['scope_note'])} Проверяющий: {text(p['reviewer'])}; {text(p['reviewed_at'])}.", ""]
    rows += ["## Тождество произведений и изданий", "", "| Показатель | Значение |", "| --- | ---: |",
             f"| Принятые связи тождества | {len(identity['identity_edges'])} |",
             f"| Конфликтующие попытки объединения | {len(identity['conflicts'])} |",
             f"| Проблемы DOI/ISBN | {len(identity['identifier_issues'])} |",
             f"| Пары с недостаточными реквизитами | {len(identity['pending_identity_pairs'])} |", ""]
    if identity["decision_provenance"]:
        rows += ["| Левая запись | Правая запись | Решение | Основание и происхождение |", "| --- | --- | --- | --- |"]
        for d in identity["decision_provenance"]:
            urls = ", ".join(link(f"свидетельство {i+1}", url) for i, url in enumerate(d["evidence_urls"]))
            rows.append(f"| {ref_link(d['left'])} | {ref_link(d['right'])} | `{d['relation']}` | {text(d['reason'])} {urls}; {text(d['reviewed_at'])} |")
        rows.append("")
    if identity["conflicts"] or identity["identifier_issues"]:
        rows += ["**Есть неустранённые конфликты идентичности/идентификаторов.** Подробности формируются `concept_engine/bibliography_dedup.py --fail-on-conflict`.", ""]
    if s["unlinked_references"]:
        rows += ["## Записи без тематической привязки", "", ", ".join(ref_link(rid) for rid in s["unlinked_references"]) + ".", ""]
    rows += fingerprints(state) + definitions(state)
    return "\n".join(rows)


def render(state):
    return dict(zip(OUTPUTS, (render_expanded(state), render_index(state), render_audit(state))))


def write_or_check(rendered, output_dir, check=False):
    stale = [name for name, value in rendered.items()
             if not (output_dir / name).exists() or (output_dir / name).read_text(encoding="utf-8") != value]
    if not check:
        output_dir.mkdir(parents=True, exist_ok=True)
        for name, value in rendered.items():
            (output_dir / name).write_text(value, encoding="utf-8")
    return stale


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--output-dir", type=Path, help="Default: <root>/mkdocs; use a temporary directory for preview")
    parser.add_argument("--check", action="store_true", help="Exit 1 if Markdown is stale/missing; do not write files")
    args = parser.parse_args(argv)
    try:
        state = load(args.root)
        rendered = render(state)
        stale = write_or_check(rendered, args.output_dir or args.root / "mkdocs", args.check)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    print(json.dumps({"status": "stale" if args.check and stale else "current" if args.check else "generated",
                      "stale_files": stale if args.check else [], **state["summary"]}, ensure_ascii=False))
    return 1 if args.check and stale else 0


if __name__ == "__main__":
    raise SystemExit(main())
