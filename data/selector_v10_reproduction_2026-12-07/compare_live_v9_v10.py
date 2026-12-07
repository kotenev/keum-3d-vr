"""Compare two archived, original live selector evaluations; never re-run a model.

Default inputs are the retained v9 package and the future v10 package. This
adapter reuses evidence_tools.selector_transition, adding bundle provenance,
both original error sets, completed-response pairing, and readable summaries.
It never uses v10 policy-only replay as the v10 source evaluation.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
DEFAULT_REPOSITORY = Path("/workspace/scratch/a53802c5accc/keum-3d-vr")
SUITES = {"bilingual_2026_12_04": 60, "isolated_2026_12_06": 60,
          "fixture": 32, "holdout": 28, "challenge": 36}


def load_modules(repository):
    sys.path.insert(0, str(repository))
    from evidence_tools import bundle, selector_transition
    return bundle, selector_transition


def collect_sources(package, common_root, label, bundle_module, transition):
    b = bundle_module.read(package / "bundle.json")
    require = bundle_module.require
    require(b.get("schema") == "keum.ci-evidence-bundle.v1", "Expected a complete source CI bundle")
    require(b.get("repository") == "kotenev/keum-3d-vr", "Unexpected source repository")
    require(bundle_module.file_inventory(package) == b["files_sha256"], "Source bundle inventory differs: " + label)
    sources, anchored, workflow_observations = {}, {}, {}
    for source in b["sources"]:
        require(source["name"] not in sources, "Duplicate source group")
        sources[source["name"]] = source
        observation, _ = bundle_module.verify_source(package, source, b)
        workflow_observations[source["name"]] = observation
        for artifact in source["artifacts"]:
            for path, member in artifact["retained_members"].items():
                require(path not in anchored, "An original member is attributed more than once")
                anchored[path] = (source, artifact, member)

    zip_cache = {}

    def original(path):
        require(path in anchored, "Required report is not retained from an original ZIP: " + path)
        source, artifact, member = anchored[path]
        archive = bundle_module.safe_path(package, artifact["path"])
        if archive not in zip_cache:
            zip_cache[archive] = bundle_module.archive_members(archive)
        raw = zip_cache[archive][member]
        require(raw == bundle_module.safe_path(package, path).read_bytes(), "Retained report differs from ZIP")
        return bundle_module.strict_json(raw), {
            "zip": archive.relative_to(common_root).as_posix(),
            "zip_sha256": artifact["sha256"], "member": member,
            "report_sha256": bundle_module.sha(raw), "source_group": source["name"],
            "source_run_id": source["run_id"], "source_run_attempt": source["run_attempt"],
            "source_workflow_conclusion": source["conclusion"],
        }

    descriptors = {}
    for report in b["reports"]:
        name = report.get("suite") if report["kind"] == "rag" else report.get("name")
        if report["kind"] in {"rag", "integration"}:
            require(name not in descriptors, "Duplicate model report descriptor")
            descriptors[name] = report
    require(set(descriptors) == {"bilingual_2026_12_04", "isolated_2026_12_06", "integration"},
            "A complete original model suite set is required")
    reports, specs, source_assertions = {}, {}, {}
    for suite in ("bilingual_2026_12_04", "isolated_2026_12_06"):
        descriptor = descriptors[suite]
        reports[suite], specs[suite] = original(descriptor["path"])
        summary, summary_source = original(descriptor["summary"])
        require(summary.get("new_model_inference") is True and summary.get("suite") == suite
                and summary.get("checkout_sha") == b["checkout_sha"]
                and summary.get("audited_report_sha256") == specs[suite]["report_sha256"]
                and summary.get("audit_error") is None,
                "Original RAG execution summary is absent or not bound to this live report")
        require(summary.get("manifest", "").endswith("selector-" + label + ".json"),
                "Requested version label differs from the original frozen checkpoint")
        source_assertions[suite] = {
            "new_model_inference_at_source": summary["new_model_inference"],
            "manifest": summary["manifest"], "manifest_sha256": summary["manifest_sha256"],
            "implementation_digest_sha256": summary["implementation_digest_sha256"],
            "source_process_exit_code": summary["process_exit_code"],
            "source_status": summary["status"], "summary_source": summary_source,
        }
    descriptor = descriptors["integration"]
    for suite, name in (("fixture", "live.json"), ("holdout", "holdout-live.json"),
                        ("challenge", "challenge-live.json")):
        reports[suite], specs[suite] = original(descriptor["directory"] + "/" + name)
    acceptance, acceptance_source = original(descriptor["acceptance"])
    require(acceptance.get("execution_failures") == [], "Integration execution is incomplete")
    require(acceptance.get("status") in {"accepted", "diagnostic_failure"},
            "Integration acceptance is not a complete original evaluation")
    source_assertions["integration"] = {
        "acceptance_source": acceptance_source, "status": acceptance["status"],
        "accepted": acceptance["accepted"], "diagnostic_failures": acceptance["diagnostic_failures"],
        "execution_failures": acceptance["execution_failures"],
    }
    for suite, report in reports.items():
        require(report.get("schema") == "keum.rag_selection_evaluation.v1"
                and report.get("mode") == "live"
                and report.get("model_execution") == "configured_endpoint"
                and report.get("replay_source_report_sha256") is None,
                "Comparison accepts original live inference only, not policy-only or recorded replay")
        require(report["case_count"] == SUITES[suite], "Original suite size differs: " + suite)
        transition.case_index(report)
    return b, reports, specs, {
        "label": label, "package": str(package), "head_sha": b["head_sha"],
        "checkout_sha": b["checkout_sha"],
        "bundle_sha256": bundle_module.sha((package / "bundle.json").read_bytes()),
        "workflow_observations": workflow_observations, "source_execution": source_assertions,
    }


def paired_outcomes(before, after, transition):
    counts = Counter({key: 0 for key in (
        "raw_paired_completed", "raw_improvements", "raw_regressions", "raw_unchanged_correct",
        "raw_unchanged_incorrect", "raw_newly_completed", "raw_no_longer_completed", "raw_neither_completed",
        "pipeline_improvements", "pipeline_regressions", "pipeline_unchanged_correct", "pipeline_unchanged_incorrect")})
    for cid, right in transition.case_index(after).items():
        left = transition.case_index(before)[cid]
        lc, rc = transition.counted_case(left), transition.counted_case(right)
        if lc["raw_completed"] and rc["raw_completed"]:
            counts["raw_paired_completed"] += 1
            old, new = lc["raw_exact"], rc["raw_exact"]
            key = "improvements" if not old and new else "regressions" if old and not new else "unchanged_correct" if new else "unchanged_incorrect"
            counts["raw_" + key] += 1
        else:
            key = "newly_completed" if rc["raw_completed"] else "no_longer_completed" if lc["raw_completed"] else "neither_completed"
            counts["raw_" + key] += 1
        old, new = lc["pipeline_exact"], rc["pipeline_exact"]
        key = "improvements" if not old and new else "regressions" if old and not new else "unchanged_correct" if new else "unchanged_incorrect"
        counts["pipeline_" + key] += 1
    counts["raw_unchanged"] = counts["raw_unchanged_correct"] + counts["raw_unchanged_incorrect"]
    counts["pipeline_unchanged"] = counts["pipeline_unchanged_correct"] + counts["pipeline_unchanged_incorrect"]
    return dict(counts)


def original_errors(report, registry, transition):
    original = transition.compare_reports(report, report, registry)
    index = transition.case_index(report)
    return [{
        "id": row["id"], "query": row["query"], "category": row["category"],
        "expected_ids": row["expected_ids"], "raw": row["raw_after"],
        "selected_ids": row["selected_after"], "effective_selected_ids": row["pipeline_after"],
        "raw_exact": row["raw_exact_after"], "pipeline_exact": row["pipeline_exact_after"],
        "selection_status": index[row["id"]]["selection_status"],
        "answer_status": index[row["id"]]["answer_status"],
        "corrected_by_policy": row["corrected_by_policy"], "visible_records": row["visible_records"],
        "original_policy": row["original_policy"],
    } for row in original["errors"]]


def markdown(result, before_label, after_label):
    lines = [f"# Фактические live-ответы {before_label} → {after_label}", "",
             f"Исходные SHA: `{result['before_head']}` → `{result['after_head']}`.", "",
             "Сравниваются первоначальные ответы двух разных CI runs, извлечённые из их исходных ZIP. "
             "Этот анализ не вызывает модель и не использует policy-only replay в качестве нового результата.", "",
             "## Точность и исходные quality gates", "",
             f"| Набор | {before_label} raw exact / completed | {after_label} raw exact / completed | {before_label} pipeline / все | {after_label} pipeline / все | Gates до → после |",
             "| --- | ---: | ---: | ---: | ---: | --- |"]
    for suite, item in result["suites"].items():
        left, right = item["before"], item["after"]
        gates = " → ".join("passed" if item[key]["gates_passed"] else "FAILED" for key in ("original_gates_before", "original_gates_after"))
        lines.append(f"| {suite} | {left['raw_exact']}/{left['raw_completed']} | {right['raw_exact']}/{right['raw_completed']} | {left['pipeline_exact']}/{left['case_count']} | {right['pipeline_exact']}/{right['case_count']} | {gates} |")
    left, right = result["aggregate_counts"]["before"], result["aggregate_counts"]["after"]
    lines.append(f"| **Всего** | **{left['raw_exact']}/{left['raw_completed']}** | **{right['raw_exact']}/{right['raw_completed']}** | **{left['pipeline_exact']}/{left['case_count']}** | **{right['pipeline_exact']}/{right['case_count']}** | |")
    lines += ["", "Raw denominator включает завершённые ответы, включая invalid output с нулевой оценкой. "
              "Случай без вызова модели не получает raw credit. Недоступные ответы и исчерпание бюджета отражены отдельно в JSON.", "",
              "## Парные изменения", "",
              "| Набор | Raw общие completed | Raw улучшения / ухудшения / прежняя точность | Pipeline улучшения / ухудшения / прежняя точность |",
              "| --- | ---: | ---: | ---: |"]
    for suite, item in result["suites"].items():
        c = item["paired_outcomes"]
        lines.append(f"| {suite} | {c['raw_paired_completed']} | {c['raw_improvements']} / {c['raw_regressions']} / {c['raw_unchanged']} | {c['pipeline_improvements']} / {c['pipeline_regressions']} / {c['pipeline_unchanged']} |")
    c = result["aggregate_paired_outcomes"]
    lines += [f"| **Всего** | **{c['raw_paired_completed']}** | **{c['raw_improvements']} / {c['raw_regressions']} / {c['raw_unchanged']}** | **{c['pipeline_improvements']} / {c['pipeline_regressions']} / {c['pipeline_unchanged']}** |", "",
              f"Изменение покрытия raw: появились completed — {c['raw_newly_completed']}; исчезли — {c['raw_no_longer_completed']}; отсутствовали с обеих сторон — {c['raw_neither_completed']}.", "",
              "Прежняя точность означает неизменную правильность exact-match, а не идентичность строки ответа. Изменения raw strings и наборов ID учитываются отдельно в JSON.", "",
              "## Исходные ошибки и непройденные пороги", ""]
    for phase, label in (("before", before_label), ("after", after_label)):
        lines += [f"### {label}", ""]
        for suite, item in result["suites"].items():
            failures = item["original_gates_" + phase]["gate_failures"]
            for failure in failures:
                lines.append(f"- **{suite}, quality gate:** {failure}")
            for error in item["original_errors_" + phase]:
                flags = ", ".join(key for key in ("raw", "pipeline") if not error[key + "_exact"])
                lines.append(f"- **{suite} / {error['id']} ({flags})**: {error['query']} "
                             f"Ожидалось `{error['expected_ids']}`; raw `{error['selected_ids']}`; pipeline `{error['effective_selected_ids']}`.")
        lines.append("")
    lines += ["## Границы", "",
              "Проверены неизменность всех вопросов, эталонных ID, retrieval/visible context, модели/digest, "
              "параметров и исходных порогов. Все 216 пар, ошибки обоих запусков, raw strings, effective IDs, "
              "availability, исходные политики и контексты ошибок сохранены в `analysis.json`.", "",
              "Контроль целостности и provenance исходных пакетов выполнен. Полный replay замороженного исходника "
              "остаётся отдельным `evidence_tools.bundle` audit. Сравнение описательное; независимая человеческая "
              "оценка, научная истинность и причинный эффект одной правки не устанавливаются.", ""]
    return "\n".join(lines)


def run(args):
    repository, before_package, after_package, output = (p.resolve() for p in
        (args.repository, args.before_package, args.after_package, args.output))
    bundle_module, transition = load_modules(repository)
    require = bundle_module.require
    require(not output.exists(), "Use a new output directory; previous comparisons are immutable")
    common_root = Path(os.path.commonpath([repository, before_package, after_package]))
    before_bundle, before_reports, before_specs, before_provenance = collect_sources(
        before_package, common_root, args.before_label, bundle_module, transition)
    after_bundle, after_reports, after_specs, after_provenance = collect_sources(
        after_package, common_root, args.after_label, bundle_module, transition)
    require(before_bundle["head_sha"] != after_bundle["head_sha"], "The two evaluated heads must differ")
    require({s["source_run_id"] for s in before_specs.values()}.isdisjoint(
            {s["source_run_id"] for s in after_specs.values()}), "The comparison must use different source model runs")
    catalog = repository / "data/catalog.json"
    manifest = {
        "schema": "keum.selector-transition-inputs.v1",
        "before_head": before_bundle["head_sha"], "after_head": after_bundle["head_sha"],
        "catalog": {"path": catalog.relative_to(common_root).as_posix(), "sha256": bundle_module.sha(catalog.read_bytes())},
        "suites": {suite: {"before": before_specs[suite], "after": after_specs[suite]} for suite in SUITES},
    }
    result = transition.analyze(manifest, common_root)
    registry = {"concept:" + str(row["id"]): {"id": "concept:" + str(row["id"]),
                "label": row["name"], "description": row["description"]} for row in bundle_module.read(catalog)}
    paired_totals = Counter()
    for suite, item in result["suites"].items():
        old, new = before_reports[suite], after_reports[suite]
        item["paired_outcomes"] = paired_outcomes(old, new, transition)
        paired_totals.update(item["paired_outcomes"])
        item["original_errors_before"] = original_errors(old, registry, transition)
        item["original_errors_after"] = original_errors(new, registry, transition)
        old_index, new_index = transition.case_index(old), transition.case_index(new)
        for row in item["cases"]:
            for phase, index in (("before", old_index), ("after", new_index)):
                original = index[row["id"]]
                row["raw_completed_" + phase] = bool(transition.counted_case(original)["raw_completed"])
                row["selection_status_" + phase] = original["selection_status"]
                row["answer_status_" + phase] = original["answer_status"]
                row["original_policy_" + phase] = original["selection_policy"]
        item["original_report_metrics"] = {
            phase: {key: report.get(key) for key in ("selection_quality", "end_to_end_quality", "model_identity", "model_configuration", "generated_at")}
            for phase, report in (("before", old), ("after", new))
        }
    require(result["aggregate_counts"]["before"]["case_count"] == 216
            and result["aggregate_counts"]["after"]["case_count"] == 216, "Expected the complete original 216-case cohort")
    result.update({
        "comparison_kind": "original_live_ci_v9_v10" if (args.before_label, args.after_label) == ("v9", "v10") else "original_live_ci_other_versions",
        "version_labels": {"before": args.before_label, "after": args.after_label},
        "source_provenance": {"before": before_provenance, "after": after_provenance},
        "source_original_live_inference_verified": True,
        "new_model_inference_during_comparison": False, "policy_only_replay_used_as_after": False,
        "complete_frozen_source_replay": "separate_evidence_tools.bundle_audit_required",
        "causal_attribution": "not_established_by_one_pair_of_exposed_regression_runs",
        "aggregate_paired_outcomes": dict(paired_totals),
        "path_resolution_root": str(common_root),
        "analysis_implementation_sha256": {
            str(Path(__file__).resolve()): bundle_module.sha(Path(__file__).read_bytes()),
            "evidence_tools/selector_transition.py": bundle_module.sha((repository / "evidence_tools/selector_transition.py").read_bytes()),
            "evidence_tools/bundle.py": bundle_module.sha((repository / "evidence_tools/bundle.py").read_bytes()),
        },
    })
    output.mkdir(parents=True)
    (output / "inputs.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    (output / "analysis.json").write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    (output / "SUMMARY.md").write_text(markdown(result, args.before_label, args.after_label), encoding="utf-8")
    return {"status": result["status"], "comparison_kind": result["comparison_kind"],
            "before_head": result["before_head"], "after_head": result["after_head"],
            "aggregate_counts": result["aggregate_counts"],
            "aggregate_paired_outcomes": result["aggregate_paired_outcomes"], "output": str(output)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", type=Path, default=DEFAULT_REPOSITORY)
    parser.add_argument("--before-package", type=Path, default=DEFAULT_REPOSITORY / "data/selector_v9_ci_2026-12-07")
    parser.add_argument("--after-package", type=Path, default=HERE / "ci_audit_v10")
    parser.add_argument("--before-label", default="v9")
    parser.add_argument("--after-label", default="v10")
    parser.add_argument("--output", type=Path, default=HERE / "v9-v10-live-comparison")
    args = parser.parse_args()
    try:
        result = run(args)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"status": "blocked", "error": str(exc), "new_model_inference": False}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
