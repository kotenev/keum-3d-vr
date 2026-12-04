"""Read-only, input-bound queue of remaining evidence work in distinct units."""
from __future__ import annotations

import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_METADATA = ROOT / "data/deferred_followup_2026-12-04/metadata-report.json.gz"
INPUTS = {
    "catalog": "data/catalog.json", "references": "data/references.json",
    "passages": "data/page_attributions.json", "claims": "data/knowledge_claims.json",
    "image_links": "reconstruction/results/concept_image_links_581.json",
    "protocol": "data/empirical_protocol_v1.json",
}


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2,
                       allow_nan=False) + "\n").encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def task_id(kind, identity):
    return kind + ":" + sha(encoded(identity))[:24]


def collect(catalog, references, passages, claims, image_links, metadata, protocol_blockers):
    records = references["records"]
    refs = {row["id"]: row for row in records}
    if len(refs) != len(records) or len({row["id"] for row in catalog}) != len(catalog):
        raise ValueError("Duplicate registry identity")
    located = {(row["concept_id"], row["reference_id"]) for row in passages["reviews"]}
    links = {(row["id"], rid) for row in catalog for rid in row["bibliography"]["reference_ids"]}
    if not located <= links:
        raise ValueError("A located pair is no longer linked")
    tasks = []

    def add(kind, identity, title, requirement, priority, context):
        tasks.append({"id": task_id(kind, identity), "kind": kind, "priority": priority,
                      "status": "requires_evidence_or_review", "title": title,
                      "required_evidence": requirement, "context": context,
                      "canonical_promotion_permitted": False})

    for concept in catalog:
        for rid in concept["bibliography"]["reference_ids"]:
            if rid not in refs:
                raise ValueError("Unknown reference")
            if (concept["id"], rid) not in located:
                add("passage", [concept["id"], rid], concept["name"] + " — " + refs[rid]["title"],
                    ["Прочитайте конкретную версию источника.", "Найдите релевантный отрывок и укажите границы утверждения.",
                     "Запишите страницу или раздел, хеш исходного файла и точную атрибуцию."], 50,
                    {"concept_id": concept["id"], "reference_id": rid,
                     "source_url": refs[rid].get("url"), "doi": refs[rid].get("doi"),
                     "existing_relation": "thematic_only"})
    for row in passages["reviews"]:
        add("editorial_passage", row["id"], row["statement"],
            ["Рецензент должен проверить конкретный источник и заявленный объём проверки.",
             "Оформите редакторское решение; локализация текста не подтверждает научное утверждение."], 20,
            {"passage_id": row["id"], "concept_id": row["concept_id"],
             "reference_id": row["reference_id"], "row_sha256": sha(encoded(row))})
    for row in claims["claims"]:
        if row.get("review_status") == "pending":
            add("editorial_claim", row["id"], row["raw_text"],
                ["Сопоставьте нормализованную атрибуцию с указанной версией источника.",
                 "Научная оценка требует отдельного решения."], 20,
                {"claim_id": row["id"], "concept_id": row["concept_id"],
                 "reference_id": row["source_id"], "row_sha256": sha(encoded(row))})
    findings = [row for row in metadata["findings"]
                if row["status"] in {"unresolved", "resolution_stale"}]
    if len(findings) != metadata["summary"]["unresolved_findings"] + metadata["summary"]["stale_resolutions"]:
        raise ValueError("Metadata findings and summary disagree")
    if len({row["conflict_id"] for row in findings}) != len(findings):
        raise ValueError("Duplicate metadata finding")
    for row in findings:
        contradiction = row["classification"] in {"conflict", "invalid_value"}
        add("metadata", row["conflict_id"], row["subject"] + " · " + row["field"],
            ["Проверьте тождество публикации и роль автора, даты или типа документа.",
             "Привяжите решение к исходным байтам авторитетного источника и прежним наблюдениям."],
            10 if contradiction else 40,
            {"conflict_id": row["conflict_id"], "subject": row["subject"],
             "field": row["field"], "classification": row["classification"],
             "observed_values": [{key: value.get(key) for key in
                 ("value", "qualifier", "state", "source_url", "provider", "source_kind")}
                 for value in row.get("observed_values", [])]})
    for row in image_links["records"]:
        if row.get("status") != "verified":
            add("image_concept", row["concept_id"], "Концепция " + str(row["concept_id"]) + ": изображение и модель",
                ["Получите точный оригинал и модель-кандидат.",
                 "Разделите точки подгонки и проверки; проверьте топологию, подписи и область сравнения.",
                 "Запишите фактическое экспертное заключение с границами его применимости."], 60,
                {"concept_id": row["concept_id"], "current_status": row.get("status"),
                 "candidate_image_ids": sorted(set(row.get("image_ids", []) + row.get("candidate_image_ids", [])))})
    for blocker in sorted(set(protocol_blockers)):
        add("empirical_readiness", blocker, blocker,
            ["До фиксации протокола предоставьте реальные данные о лаборатории, пилоте и когорте.",
             "Синтетические данные не закрывают это условие."], 30,
            {"protocol": INPUTS["protocol"], "real_observations_generated": 0})
    tasks.sort(key=lambda row: (row["priority"], row["kind"], row["id"]))
    if len({row["id"] for row in tasks}) != len(tasks):
        raise ValueError("Duplicate task identity")
    summary = {
        "concepts": len(catalog), "reference_records": len(refs),
        "unique_reference_ids": len(refs),
        "normalized_doi_count": len({row["doi"].strip().lower().removeprefix("https://doi.org/")
                                     for row in records if row.get("doi")}),
        "thematic_pairs": len(links), "passage_rows": len(passages["reviews"]),
        "located_pairs": len(located), "pending_passage_pairs": len(links - located),
        "metadata_unresolved_findings": metadata["summary"]["unresolved_findings"],
        "metadata_unresolved_contradictions": metadata["summary"]["unresolved_contradictions"],
        "metadata_stale_resolutions": metadata["summary"]["stale_resolutions"],
        "tasks_by_kind": dict(sorted(Counter(row["kind"] for row in tasks).items())),
        "independent_work_count": None,
    }
    return {"schema": "keum.review-backlog.v1", "summary": summary, "tasks": tasks,
            "canonical_records_changed": 0, "source_bytes_revalidated": False,
            "human_identity_authenticated": False, "scientific_claims_approved": 0,
            "counting_policy": "Kinds count different units; never sum tasks as sources, works or false claims.",
            "editorial_scope": "Canonical review needs; separate ledger decisions require explicit current-packet audit."}


def build(metadata_path=DEFAULT_METADATA, root=ROOT):
    root = Path(root).resolve()
    bound, data = {}, {}
    for name, relative in INPUTS.items():
        raw = (root / relative).read_bytes()
        data[name] = json.loads(raw)
        bound[name] = {"path": relative, "sha256": sha(raw)}
    metadata_path = Path(metadata_path).resolve()
    with (gzip.open(metadata_path, "rb") if metadata_path.suffix == ".gz" else metadata_path.open("rb")) as handle:
        raw = handle.read(64 * 1024 * 1024 + 1)
    if len(raw) > 64 * 1024 * 1024:
        raise ValueError("Metadata report exceeds 64 MiB")
    metadata = json.loads(raw)
    if metadata["references_input"]["sha256"] != bound["references"]["sha256"]:
        raise ValueError("Metadata audit is stale for current references; rerun the audit first")
    if metadata["references_input"]["record_count"] != len(data["references"]["records"]):
        raise ValueError("Metadata audit record count differs")
    bound["metadata"] = {"path": str(metadata_path.relative_to(root)) if metadata_path.is_relative_to(root) else metadata_path.name,
                         "sha256": sha(raw), "stored_sha256": sha(metadata_path.read_bytes())}
    if __package__:
        from . import empirical_protocol
    else:
        import empirical_protocol
    blockers = empirical_protocol.protocol_blockers(data["protocol"], root)
    result = collect(data["catalog"], data["references"], data["passages"], data["claims"],
                     data["image_links"], metadata, blockers)
    for name, relative in INPUTS.items():
        if sha((root / relative).read_bytes()) != bound[name]["sha256"]:
            raise ValueError("Inputs changed during backlog generation")
    result["input_manifest"] = bound
    result["queue_sha256"] = sha(encoded(result["tasks"]))
    return result


def packet(report, identifier):
    found = [task for task in report["tasks"] if task["id"] == identifier]
    if len(found) != 1:
        raise ValueError("Unknown or ambiguous task ID")
    return {"schema": "keum.review-backlog-task.v1", "task": found[0],
            "input_manifest": report["input_manifest"], "queue_sha256": report["queue_sha256"],
            "decision": None, "canonical_promotion_permitted": False}


def render(report):
    s = report["summary"]
    lines = ["# Текущее состояние проверок", "",
             "Эта страница построена по текущим каноническим файлам и привязанному полному аудиту метаданных.",
             "Она не удостоверяет личность рецензента, истинность утверждений или новое получение источников.", "",
             "| Единица учёта | Количество |", "| --- | ---: |"]
    for key, label in [
        ("concepts", "Концепции"), ("reference_records", "Библиографические записи с уникальными ID"),
        ("normalized_doi_count", "Нормализованные DOI"), ("thematic_pairs", "Тематические пары"),
        ("passage_rows", "Атрибуции отрывков"), ("located_pairs", "Пары с отрывком"),
        ("pending_passage_pairs", "Пары без отрывка"),
        ("metadata_unresolved_contradictions", "Открытые противоречия метаданных"),
        ("metadata_unresolved_findings", "Все неразрешённые замечания метаданных")]:
        lines.append("| " + label + " | " + str(s[key]) + " |")
    lines += ["", "## Очереди", "", "| Вид задачи | Количество |", "| --- | ---: |"]
    lines.extend("| " + name + " | " + str(count) + " |" for name, count in s["tasks_by_kind"].items())
    lines += ["", "Очереди имеют разные единицы: пара, атрибуция, утверждение, замечание, концепция или условие готовности. Их сумма не является числом источников.",
              "", "Откройте локальный /review-backlog.html после python serve.py. Можно фильтровать задачи и скачать отдельный пакет с привязками входов.",
              "Действительные решения вводятся отдельно в [редакторском интерфейсе](editorial-review.md). Очередь ничего не одобряет и не переносит прежние решения на изменившиеся файлы.",
              "", chr(96) * 3 + "bash", "python -m concept_engine.review_backlog summary",
              "python -m concept_engine.review_backlog queue --output build/review-backlog.json",
              "python -m concept_engine.review_backlog packet --task TASK_ID --output build/task.json", chr(96) * 3, "",
              "Независимое число самостоятельных произведений пока не установлено. Лабораторные условия, исходные наблюдения и экспертные заявления требуют фактических данных.",
              "", "SHA-256 очереди: " + chr(96) + report["queue_sha256"] + chr(96) + ".", ""]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["summary", "queue", "packet", "docs"])
    parser.add_argument("--metadata-report", type=Path, default=DEFAULT_METADATA)
    parser.add_argument("--task")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    report = build(args.metadata_report)
    if args.command == "docs":
        raw = render(report).encode()
    else:
        result = report["summary"] if args.command == "summary" else packet(report, args.task) if args.command == "packet" else report
        raw = encoded(result)
    if args.check:
        if not args.output or args.output.read_bytes() != raw:
            raise SystemExit("Generated current status is stale")
    elif args.output:
        target = args.output.resolve()
        if not target.is_relative_to(ROOT / "build") and not (
            args.command == "docs" and target == ROOT / "mkdocs/current-status.md"
        ):
            raise SystemExit("Write queue/packets under build/; docs may update only mkdocs/current-status.md")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)
    else:
        sys.stdout.buffer.write(raw)


if __name__ == "__main__":
    main()
