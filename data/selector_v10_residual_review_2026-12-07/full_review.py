#!/usr/bin/env python3
"""Independently recount the original v9/v10 CI reports; never call a model.

Only the Python standard library is used. Inputs are resolved relative to the
repository, retained reports are matched byte-for-byte to original ZIP members,
and both raw and effective exact matches are recalculated from ID sets.
Existing output files are not overwritten. Use a separate --output for replay.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import zipfile


SIZES = {"bilingual_2026_12_04": 60, "isolated_2026_12_06": 60,
         "fixture": 32, "holdout": 28, "challenge": 36}
REVIEW = "data/selector_v10_residual_review_2026-12-07/remaining-errors-review.json"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def within(root, relative):
    require(not Path(relative).is_absolute(), "Input path must be relative: " + relative)
    path = (root / relative).resolve()
    require(path.is_relative_to(root), "Input escapes its root: " + relative)
    return path


def source_file(repository, path):
    return {"path": path.relative_to(repository).as_posix(),
            "sha256": digest(path), "size_bytes": path.stat().st_size}


def load_package(repository, version):
    package = within(repository, f"data/selector_{version}_ci_2026-12-07")
    bundle = read(package / "bundle.json")
    require(bundle["schema"] == "keum.ci-evidence-bundle.v1", "Unexpected bundle schema")
    require(bundle["repository"] == "kotenev/keum-3d-vr", "Unexpected repository")
    actual_inventory = {p.relative_to(package).as_posix(): digest(p)
                        for p in package.rglob("*") if p.is_file() and p.name != "bundle.json"}
    require(actual_inventory == bundle["files_sha256"], version + ": file inventory mismatch")
    integrity = Counter(file_digests=len(actual_inventory), archive_digests=0,
                        retained_exact_members=0, completed_workflows=0)
    anchored, observations = {}, []
    for source in bundle["sources"]:
        run = read(within(package, source["run"]))
        require(run["id"] == source["run_id"]
                and run["run_attempt"] == source["run_attempt"]
                and run["head_sha"] == bundle["head_sha"]
                and run["status"] == "completed"
                and run["conclusion"] == source["conclusion"],
                version + ": workflow metadata mismatch")
        integrity["completed_workflows"] += 1
        observations.append({"group": source["name"], "run_id": run["id"],
                             "run_attempt": run["run_attempt"],
                             "conclusion": run["conclusion"], "url": run["html_url"]})
        for artifact in source["artifacts"]:
            archive = within(package, artifact["path"])
            require(archive.stat().st_size == artifact["size_bytes"]
                    and digest(archive) == artifact["sha256"], "ZIP digest/size mismatch")
            metadata = read(within(package, artifact["metadata"]))
            matches = [a for a in metadata["artifacts"] if a["id"] == artifact["id"]]
            require(len(matches) == 1, "Artifact metadata missing or duplicated")
            require(matches[0]["size_in_bytes"] == artifact["size_bytes"]
                    and matches[0]["digest"] == "sha256:" + artifact["sha256"],
                    "Original artifact metadata digest/size mismatch")
            integrity["archive_digests"] += 1
            with zipfile.ZipFile(archive) as zipped:
                for relative, member in artifact["retained_members"].items():
                    retained = within(package, relative)
                    require(relative not in anchored, "Duplicate retained member attribution")
                    require(zipped.read(member) == retained.read_bytes(), "Retained ZIP bytes differ")
                    anchored[relative] = {
                        **source_file(repository, retained), "zip": source_file(repository, archive),
                        "zip_member": member, "source_run_id": source["run_id"],
                        "source_run_attempt": source["run_attempt"], "source_group": source["name"],
                        "source_workflow_conclusion": source["conclusion"],
                    }
                    integrity["retained_exact_members"] += 1

    def original(relative):
        require(relative in anchored, "Report is not anchored to an original ZIP: " + relative)
        return read(within(package, relative)), anchored[relative]

    reports, provenance, execution = {}, {}, {}
    for descriptor in bundle["reports"]:
        if descriptor["kind"] == "rag":
            suite = descriptor["suite"]
            require(suite not in reports, "Duplicate model report")
            reports[suite], provenance[suite] = original(descriptor["path"])
            summary, summary_source = original(descriptor["summary"])
            require(summary["new_model_inference"] is True
                    and summary["audited_report_sha256"] == provenance[suite]["sha256"]
                    and summary["checkout_sha"] == bundle["checkout_sha"]
                    and summary["audit_error"] is None, "Live RAG summary is not bound to report")
            execution[suite] = {"summary": summary_source,
                                "new_model_inference_at_source": summary["new_model_inference"],
                                "process_exit_code": summary["process_exit_code"],
                                "status": summary["status"]}
        elif descriptor["kind"] == "integration":
            for suite, name in [("fixture", "live.json"), ("holdout", "holdout-live.json"),
                                ("challenge", "challenge-live.json")]:
                require(suite not in reports, "Duplicate integration model report")
                reports[suite], provenance[suite] = original(descriptor["directory"] + "/" + name)
            acceptance, acceptance_source = original(descriptor["acceptance"])
            require(acceptance["execution_failures"] == [], "Integration execution is incomplete")
            execution["integration"] = {"acceptance": acceptance_source,
                                        "status": acceptance["status"],
                                        "accepted": acceptance["accepted"],
                                        "execution_failures": acceptance["execution_failures"],
                                        "diagnostic_failures": acceptance["diagnostic_failures"]}
    require(set(reports) == set(SIZES), "All five original model suites are required")
    for suite, report in reports.items():
        require(report["schema"] == "keum.rag_selection_evaluation.v1"
                and report["mode"] == "live"
                and report["model_execution"] == "configured_endpoint"
                and report["replay_source_report_sha256"] is None,
                "Only original live inference reports are allowed")
        require(report["case_count"] == len(report["cases"]) == SIZES[suite], "Unexpected cohort size")
        require(len({c["id"] for c in report["cases"]}) == SIZES[suite], "Duplicate case ID")
    return reports, {
        "package": package.relative_to(repository).as_posix(),
        "bundle": source_file(repository, package / "bundle.json"),
        "head_sha": bundle["head_sha"], "checkout_sha": bundle["checkout_sha"],
        "integrity": dict(integrity), "workflows": observations,
        "original_reports": provenance, "source_execution": execution,
    }


def recounted_case(suite, case):
    response = case["selector_response"]
    completed = response["status"] == "response"
    raw_exact = None
    if completed:
        parsed = json.loads(response["response"])
        require(set(parsed) == {"concept_ids"} and isinstance(parsed["concept_ids"], list),
                "Unexpected original raw-response JSON schema")
        require(all(isinstance(x, str) for x in parsed["concept_ids"]), "Nonstring raw ID")
        require(len(set(parsed["concept_ids"])) == len(parsed["concept_ids"]), "Duplicate raw ID")
        require(parsed["concept_ids"] == case["selected_ids"], "Raw JSON differs from recorded IDs")
        require(set(parsed["concept_ids"]).issubset(case["visible_ids"]), "Raw ID outside visible context")
        raw_exact = set(case["expected_ids"]) == set(parsed["concept_ids"])
        require(raw_exact == (case["selection_scores"]["exact_match"] == 1), "Raw score differs")
    else:
        require(response["status"] == "not_attempted" and case["selection_scores"] is None,
                "Unexpected noncompleted response: inspect transport/format failures explicitly")
        require(not case["selection_attempted"] and not case["visible_ids"],
                "Not-attempted case is not explained by empty context")
    effective = case["effective_selected_ids"]
    pipeline_exact = set(case["expected_ids"]) == set(effective)
    require(pipeline_exact == (case["end_to_end_scores"]["exact_match"] == 1), "Pipeline score differs")
    policy = case.get("selection_policy") or {}
    return {"suite": suite, "id": case["id"], "query": case["query"],
            "expected_ids": case["expected_ids"], "raw_response": response,
            "raw_completed": completed, "raw_exact": raw_exact,
            "raw_selected_ids": case["selected_ids"], "effective_selected_ids": effective,
            "pipeline_exact": pipeline_exact, "selection_status": case["selection_status"],
            "answer_status": case["answer_status"], "policy_changed": policy.get("changed", False),
            "policy_reason": policy.get("reason"), "visible_ids": case["visible_ids"],
            "context_sha256": case["selector_context_sha256"],
            "request_analysis_sha256": case["selector_request_analysis_sha256"],
            "all_gold_ids_visible": set(case["expected_ids"]).issubset(case["visible_ids"])}


def recounted_report(suite, report):
    cases = [recounted_case(suite, case) for case in report["cases"]]
    counts = {
        "cohort_cases": len(cases), "raw_completed": sum(c["raw_completed"] for c in cases),
        "raw_exact": sum(c["raw_exact"] is True for c in cases),
        "raw_failures": sum(c["raw_exact"] is False for c in cases),
        "pipeline_exact": sum(c["pipeline_exact"] for c in cases),
        "pipeline_failures": sum(not c["pipeline_exact"] for c in cases),
        "not_attempted": sum(not c["raw_completed"] for c in cases),
        "policy_corrected_raw_failures": sum(c["raw_exact"] is False and c["pipeline_exact"] for c in cases),
        "policy_changed": sum(c["policy_changed"] for c in cases),
        "missing_gold_in_visible_context": sum(not c["all_gold_ids_visible"] for c in cases),
        "invalid_outputs": report["selection_quality"]["invalid_outputs"],
        "unavailable_cases": report["selection_quality"]["unavailable_cases"],
        "budget_exhausted_cases": report["budget_exhausted_cases"],
        "fallback_count": report["fallback_count"],
    }
    require(counts["raw_completed"] == report["selection_quality"]["completed_responses"],
            "Completed-response count differs")
    require(counts["raw_completed"] == report["selection_quality"]["valid_responses"],
            "Completed response is not a recorded valid output")
    require(counts["invalid_outputs"] == counts["unavailable_cases"] ==
            counts["budget_exhausted_cases"] == counts["fallback_count"] == 0,
            "Unexpected output/transport/budget/fallback failures")
    require(abs(counts["raw_exact"] / counts["raw_completed"] -
                report["selection_quality"]["quality"]["exact_match"]) < 1e-12, "Raw aggregate differs")
    require(abs(counts["pipeline_exact"] / len(cases) -
                report["end_to_end_quality"]["exact_match"]) < 1e-12, "Pipeline aggregate differs")
    return {"counts": counts, "gates_passed": report["gates_passed"],
            "gate_failures": report["gate_failures"], "configured_gates": report["configured_gates"],
            "original_selection_status_counts": report["selection_status_counts"],
            "cases": cases}


def comparison(before, after, before_recounts, after_recounts):
    totals = Counter(raw_paired_completed=0, raw_improvements=0, raw_regressions=0,
                     raw_unchanged_correct=0, raw_unchanged_incorrect=0,
                     raw_newly_completed=0, raw_no_longer_completed=0, raw_neither_completed=0,
                     pipeline_improvements=0, pipeline_regressions=0,
                     pipeline_unchanged_correct=0, pipeline_unchanged_incorrect=0,
                     raw_strings_changed=0, raw_id_sets_changed=0, effective_id_sets_changed=0,
                     request_analysis_hashes_changed=0)
    changes, per_suite, metadata = [], {}, []
    for suite in SIZES:
        left, right = before[suite], after[suite]
        for key in ["benchmark_sha256", "registry_text_sha256", "retrieval_configuration",
                    "context_configuration", "input_files_sha256", "benchmark_file_sha256", "configured_gates"]:
            require(left[key] == right[key], "Comparison invariant changed: " + suite + "/" + key)
        for key in ["name", "digest"]:
            require(left["model_identity"][key] == right["model_identity"][key], "Model identity changed")
        for key in set(left["model_configuration"]) | set(right["model_configuration"]):
            if key != "selection_policy_version":
                require(left["model_configuration"].get(key) == right["model_configuration"].get(key),
                        "Model generation configuration changed")
        metadata.append({"suite": suite, "name": right["model_identity"]["name"],
                         "digest": right["model_identity"]["digest"],
                         "model_metadata_sha256_before": left["model_identity"]["metadata_sha256"],
                         "model_metadata_sha256_after": right["model_identity"]["metadata_sha256"],
                         "model_metadata_file_sha256_before": left["model_metadata_file_sha256"],
                         "model_metadata_file_sha256_after": right["model_metadata_file_sha256"]})
        old_cases = {c["id"]: c for c in left["cases"]}
        old_counts = {c["id"]: c for c in before_recounts[suite]["cases"]}
        new_counts = {c["id"]: c for c in after_recounts[suite]["cases"]}
        require(set(old_cases) == set(new_counts), "Paired cohort IDs differ")
        counts = Counter({key: 0 for key in totals})
        for new in right["cases"]:
            old = old_cases[new["id"]]
            for key in ["id", "query", "expected_ids", "retrieved_ids", "visible_ids", "selector_context_sha256"]:
                require(old[key] == new[key], "Case invariant changed: " + suite + "/" + new["id"] + "/" + key)
            a, b = old_counts[new["id"]], new_counts[new["id"]]
            if a["raw_completed"] and b["raw_completed"]:
                counts["raw_paired_completed"] += 1
                suffix = ("improvements" if b["raw_exact"] and not a["raw_exact"] else
                          "regressions" if a["raw_exact"] and not b["raw_exact"] else
                          "unchanged_correct" if b["raw_exact"] else "unchanged_incorrect")
                counts["raw_" + suffix] += 1
            else:
                suffix = ("newly_completed" if b["raw_completed"] else
                          "no_longer_completed" if a["raw_completed"] else "neither_completed")
                counts["raw_" + suffix] += 1
            suffix = ("improvements" if b["pipeline_exact"] and not a["pipeline_exact"] else
                      "regressions" if a["pipeline_exact"] and not b["pipeline_exact"] else
                      "unchanged_correct" if b["pipeline_exact"] else "unchanged_incorrect")
            counts["pipeline_" + suffix] += 1
            changed = []
            for key, name, normalize in [
                ("selector_response", "raw_strings_changed", lambda x: x),
                ("selected_ids", "raw_id_sets_changed", set),
                ("effective_selected_ids", "effective_id_sets_changed", set),
                ("selector_request_analysis_sha256", "request_analysis_hashes_changed", lambda x: x),
            ]:
                if normalize(old[key]) != normalize(new[key]):
                    counts[name] += 1
                    changed.append(name)
            if changed:
                changes.append({"suite": suite, "id": new["id"], "changed": changed,
                                "before": a, "after": b})
        totals.update(counts)
        per_suite[suite] = dict(counts)
    return {"counts": dict(totals), "per_suite": per_suite, "changed_cases": changes,
            "invariants": {"paired_cohort_cases": 216, "query_gold_retrieved_visible_context_unchanged": True,
                           "benchmarks_catalog_retrieval_context_and_gates_unchanged": True,
                           "model_name_digest_and_generation_parameters_unchanged": True,
                           "model_metadata_bytes_unchanged": False,
                           "selection_policy_version_changed": True},
            "model_identity_and_metadata": metadata}


def short_ids(ids):
    return ", ".join(x.removeprefix("concept:") for x in ids) if ids else "∅"


def markdown(report):
    current, previous = report["totals"]["v10"], report["totals"]["v9"]
    lines = ["# Полная независимая перепроверка исходных результатов v10", "",
             f"**Pipeline: {current['pipeline_exact']}/{current['cohort_cases']}; исходная модель: "
             f"{current['raw_exact']}/{current['raw_completed']} завершённых ответов.** "
             f"В v9 было соответственно {previous['pipeline_exact']}/{previous['cohort_cases']} и "
             f"{previous['raw_exact']}/{previous['raw_completed']}.", "",
             "Пересчитаны все 216 сценариев. В `challenge/n30` видимый контекст пуст, модель не вызывается, "
             "pipeline корректно отказывается. Поэтому исходных модельных ответов 215; отказ без вызова "
             "не засчитывается в raw-качество модели.", "", "## Пять наборов", "",
             "| Набор | v9 raw / completed | v10 raw / completed | v9 pipeline | v10 pipeline | Gates v10 |",
             "| --- | ---: | ---: | ---: | ---: | --- |"]
    for suite in SIZES:
        a = report["suites"]["v9"][suite]["counts"]
        b = report["suites"]["v10"][suite]["counts"]
        gate = "passed" if report["suites"]["v10"][suite]["gates_passed"] else "FAILED"
        lines.append(f"| {suite} | {a['raw_exact']}/{a['raw_completed']} | {b['raw_exact']}/{b['raw_completed']} | "
                     f"{a['pipeline_exact']}/{a['cohort_cases']} | {b['pipeline_exact']}/{b['cohort_cases']} | {gate} |")
    lines += ["", "Во всех пяти исходных наборах invalid output, unavailable response, исчерпание бюджета и "
              "fallback равны нулю. Все ожидаемые ID присутствуют в видимом контексте. Прохождение gates "
              "означает соблюдение исходных порогов, а не отсутствие ошибок.", "",
              "## Семь ошибок pipeline", "",
              "| Случай | Gold | Raw = pipeline | Классификация |", "| --- | --- | --- | --- |"]
    for row in report["remaining_pipeline_errors"]:
        lines.append(f"| {row['id']} | {short_ids(row['expected_ids'])} | "
                     f"{short_ids(row['effective_selected_ids'])} | {row['semantic_review']['category_ru']} |")
    lines += ["", "Во всех семи `policy_changed=false`; несовпадения уже содержатся в исходном ответе модели.", "",
              "## Три дополнительные raw-ошибки, исправленные политикой", "",
              "| Случай | Gold | Raw | Pipeline |", "| --- | --- | --- | --- |"]
    for row in report["raw_errors_corrected_by_policy"]:
        lines.append(f"| {row['id']} | {short_ids(row['expected_ids'])} | {short_ids(row['raw_selected_ids'])} | "
                     f"{short_ids(row['effective_selected_ids'])} |")
    lines += ["", "Итого десять ошибок raw и семь ошибок pipeline. `n30` не является raw-ошибкой: "
              "ответ модели отсутствует и raw-оценка не присваивается.", "", "## Изменения v9 → v10", ""]
    c = report["comparison"]["counts"]
    lines += [f"Raw: **{c['raw_improvements']} улучшения и {c['raw_regressions']} ухудшения**. "
              f"Pipeline: **{c['pipeline_improvements']} улучшения и {c['pipeline_regressions']} ухудшение**.", "",
              "| Случай | Raw v9 → v10 | Pipeline v9 → v10 |", "| --- | --- | --- |"]
    for row in report["comparison"]["changed_cases"]:
        a, b = row["before"], row["after"]
        lines.append(f"| {row['id']} | {short_ids(a['raw_selected_ids'])} → {short_ids(b['raw_selected_ids'])} | "
                     f"{short_ids(a['effective_selected_ids'])} → {short_ids(b['effective_selected_ids'])} |")
    lines += ["", f"Изменились {c['raw_strings_changed']} raw-строк, {c['raw_id_sets_changed']} множеств raw ID "
              f"и {c['effective_id_sets_changed']} множества effective ID. В `isolated-039` изменился только порядок. "
              "В `isolated-019` ответ стал короче, но остался ошибочным.", "",
              "У `isolated-043` (угловая скорость) изменился сам ответ модели: `334 → ∅`. Только для этого "
              "случая изменился request-analysis hash. Новая ошибка `bilingual-003` появилась при неизменных "
              "hashes контекста и подсказок. Причинный эффект правки одной парой запусков не установлен.", "",
              "## Целостность и воспроизводимость", "",
              "| Проверка | v9 | v10 |", "| --- | ---: | ---: |"]
    for key, label in [("file_digests", "SHA256 файлов"), ("archive_digests", "Размеры и SHA256 исходных ZIP"),
                       ("retained_exact_members", "Побайтные совпадения извлечённых файлов с ZIP")]:
        a, b = (report["sources"][v]["integrity"][key] for v in ["v9", "v10"])
        lines.append(f"| {label} | {a} | {b} |")
    lines += ["", "Все 215 raw JSON в каждом запуске полностью разобраны; concept_ids совпадают с selected_ids, "
              "дубликатов и ID вне visible_ids нет. Raw и pipeline exact-match независимо пересчитаны по множествам ID. "
              "Все 216 вопросов, gold, retrieved/visible ID и hashes контекста неизменны. Модель и digest, параметры "
              "генерации и исходные quality gates одинаковы. Служебные model metadata hashes различаются; "
              "неизменность metadata bytes не заявляется.", "",
              "Полные исходные пути относительно репозитория, SHA256, ZIP members, run IDs, все 216 пар и "
              "неизменённые ответы обеих версий находятся в [complete-review.json](complete-review.json).", "",
              "Запуск из корня репозитория; для повторной проверки используйте новый каталог вывода:", "",
              "```bash", "python data/selector_v10_residual_review_2026-12-07/full_review.py \\",
              "  --repository . --output /tmp/keum-v10-complete-review", "```", "",
              "Скрипт использует только стандартную библиотеку Python, читает сохранённые артефакты и создаёт "
              "новые файлы отчёта. Модель, сеть, gold и исходный код он не изменяет. Полная проверка замороженного "
              "исходника выполняется отдельно через `evidence_tools.bundle`; этот скрипт независимо проверяет "
              "сохранённые байты, модельные ответы и их подсчёт.", "", "## Границы и разметка", "",
              "Оценка относится к известным regression-наборам с разметкой ИИ. Независимая человеческая "
              "валидация, новый независимый holdout и научная достоверность содержания не установлены. "
              "Совпадение ID подтверждает выбор записи реестра, а не истинность её научных утверждений.", "",
              "Повышенный приоритет независимой проверки gold:", "",
              "- `isolated-019`: означает ли broader framework выбор карточки с указанной категорией либо отдельного родителя?",
              "- `isolated-027`: требуется ли карточка названного предмета либо более широкий тематический набор?",
              "- `isolated-040`: к какой части вопроса относится within the Ecka-Veca Crystal Body model и допустима ли общая карточка модели?", "",
              "Эти замечания не меняют gold, исходные оценки или число ошибок. Семантические интерпретации "
              "сохранены из [первоначального обзора семи ошибок](remaining-errors-review.md), ограниченного "
              "120 RAG-сценариями. Он оставлен без изменений; настоящий пересчёт отдельно покрывает все 216 сценариев.", ""]
    return "\n".join(lines)


def run(repository, output):
    require(repository.is_dir(), "Repository does not exist")
    require(not (output / "complete-review.json").exists()
            and not (output / "complete-review.md").exists(), "Use a new output directory; reports are immutable")
    reports, sources, recounted, totals = {}, {}, {}, {}
    for version in ["v9", "v10"]:
        reports[version], sources[version] = load_package(repository, version)
        recounted[version] = {suite: recounted_report(suite, reports[version][suite]) for suite in SIZES}
        count = Counter()
        for suite in SIZES:
            count.update(recounted[version][suite]["counts"])
        totals[version] = dict(count)
    transitions = comparison(reports["v9"], reports["v10"], recounted["v9"], recounted["v10"])
    review_path = within(repository, REVIEW)
    partial_review = read(review_path)
    semantic = {(row["suite"], row["id"]): row for row in partial_review["cases"]}
    all_current = [case for suite in SIZES for case in recounted["v10"][suite]["cases"]]
    remaining = []
    for case in all_current:
        if case["pipeline_exact"]:
            continue
        original = semantic[(case["suite"], case["id"])]
        require(original["raw_response"] == case["raw_response"]
                and original["expected_ids_from_unchanged_ai_gold"] == case["expected_ids"]
                and original["effective_selected_ids"] == case["effective_selected_ids"],
                "Historical semantic review differs from original report")
        remaining.append({**case, "semantic_review": {key: original[key] for key in
            ["category", "category_ru", "interpretation_ru", "gold_support_ru", "gold_review_priority",
             "gold_review_question_ru", "independent_gold_review_required", "scientific_truth_asserted"]}})
    corrected = [case for case in all_current if case["raw_exact"] is False and case["pipeline_exact"]]
    require(len(remaining) == len(semantic), "Historical review does not cover all observed pipeline failures")
    script = Path(__file__).resolve()
    result = {
        "schema": "keum.full-original-selector-review.v1",
        "status": "independent_original_report_recount_verified",
        "scope": "All original v9/v10 model scenarios; raw answers and pipeline counted separately; report only",
        "script": source_file(repository, script),
        "new_model_inference": False, "network_used": False, "gold_changed": False,
        "thresholds_changed": False, "source_code_changed": False,
        "independent_human_validation": False, "independent_holdout": False,
        "scientific_validation": False, "causal_code_regression_established": False,
        "full_frozen_source_replay": "separate_evidence_tools.bundle_audit",
        "sources": sources, "semantic_review_source": source_file(repository, review_path),
        "totals": totals, "suites": recounted, "comparison": transitions,
        "remaining_pipeline_errors": remaining, "raw_errors_corrected_by_policy": corrected,
        "not_attempted_cases": [case for case in all_current if not case["raw_completed"]],
        "higher_priority_gold_review": partial_review["summary"]["higher_priority_gold_review_case_ids"],
        "limitations": [
            "Exposed AI-authored regression cohorts, not independently human-validated gold or a new holdout",
            "Semantic error classifications interpret registry text; they do not establish scientific truth",
            "One pair of runs does not establish a causal effect of the v10 implementation change",
            "Model name/digest are unchanged, but runtime metadata bytes and their hashes differ",
            "No model response is fabricated or credited for the empty-context challenge/n30 case",
        ],
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / "complete-review.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output / "complete-review.md").write_text(markdown(result), encoding="utf-8")
    print(json.dumps({"status": result["status"], "totals": totals,
                      "comparison": transitions["counts"], "output": str(output)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True,
                        help="New report directory; existing complete-review files are never overwritten")
    args = parser.parse_args()
    run(args.repository.resolve(), args.output.resolve())
