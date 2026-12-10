"""Dated, input-bound bibliography counters and stable-ID snapshot comparisons.

A snapshot is a description of particular bytes, not a new online check.  The
canonical, discovered and historical views below are disjoint *subject* groups;
source kinds are reported separately because their evidence may overlap.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime
import gzip
import hashlib
import json
from pathlib import Path
import re

from concept_engine import editorial_review as editorial
from concept_engine.page_review import location_counts, validate_reviews

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "keum.bibliography-status.v1"
SPEC_SCHEMA = "keum.bibliography-status-inputs.v1"
OPEN = {"unresolved", "resolution_stale"}
CONTRADICTIONS = {"conflict", "invalid_value"}
MAX_BYTES = 64 * 1024 * 1024
SUBJECT_SCOPES = ("canonical_subject", "discovered_subject_outside_canonical", "historical_or_other_subject")


def encoded(value):
    return editorial.encoded(value)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def snapshot_identity(value):
    """Require a real date and full commit; a working tree retains its own hashes."""
    if not isinstance(value, dict):
        raise ValueError("snapshot_identity_required")
    for key in ("id", "source_state"):
        if not isinstance(value.get(key), str) or not value[key].strip():
            raise ValueError("snapshot_identity_incomplete")
    date_status = value.get("date_status", "recorded")
    commit_status = value.get("source_commit_status", "recorded")
    if value.get("observed_at") is None:
        if date_status != "not_recorded":
            raise ValueError("unknown_snapshot_date_requires_explicit_status")
    else:
        stamp = datetime.fromisoformat(value["observed_at"].replace("Z", "+00:00"))
        if stamp.tzinfo is None or date_status != "recorded":
            raise ValueError("snapshot_timezone_required")
    if value.get("source_commit") is None:
        if commit_status != "not_recorded":
            raise ValueError("unknown_snapshot_commit_requires_explicit_status")
    elif not isinstance(value["source_commit"], str) or not re.fullmatch(r"[0-9a-f]{40}", value["source_commit"]) or commit_status != "recorded":
        raise ValueError("full_snapshot_commit_required")
    checked_in = value.get("checked_in_commit")
    if checked_in is not None and (not isinstance(checked_in, str) or not re.fullmatch(r"[0-9a-f]{40}", checked_in)):
        raise ValueError("full_checked_in_commit_required")
    if value["source_state"] not in {"committed_snapshot", "working_tree_bytes", "archived_ci_artifact", "archived_report_bytes"}:
        raise ValueError("unknown_snapshot_source_state")
    return {"id": value["id"], "observed_at": value.get("observed_at"), "date_status": date_status,
            "source_commit": value.get("source_commit"), "source_commit_status": commit_status,
            "checked_in_commit": checked_in, "source_state": value["source_state"]}


def bound_document(path, root=ROOT):
    root = Path(root).resolve()
    path = (root / path).resolve() if not Path(path).is_absolute() else Path(path).resolve()
    stored = path.read_bytes()
    if len(stored) > MAX_BYTES:
        raise ValueError("stored_snapshot_too_large")
    if path.suffix == ".gz":
        with gzip.open(path, "rb") as handle:
            raw = handle.read(MAX_BYTES + 1)
    else:
        raw = stored
    if len(raw) > MAX_BYTES:
        raise ValueError("expanded_snapshot_too_large")
    data = editorial.parse(raw)
    label = path.relative_to(root).as_posix() if path.is_relative_to(root) else path.name
    return data, {"path": label, "sha256": sha(raw), "stored_sha256": sha(stored)}, path


def metric(name, value, unit, snapshot, scope, bindings, **extra):
    if isinstance(value, bool) or (value is not None and not isinstance(value, (int, float))):
        raise ValueError("counter_value_must_be_numeric_or_unknown")
    return {"name": name, "value": value, "unit": unit,
            "source_snapshot": snapshot["id"], "date": snapshot["observed_at"],
            "date_status": snapshot["date_status"], "source_commit_status": snapshot["source_commit_status"],
            "checked_in_commit": snapshot["checked_in_commit"],
            "source_commit": snapshot["source_commit"], "source_state": snapshot["source_state"],
            "scope": scope, "source_sha256": {name: row["sha256"] for name, row in bindings.items()}, **extra}


def registry_snapshot(spec, root=ROOT):
    identity = snapshot_identity(spec)
    paths = spec.get("paths", {"catalog": "data/catalog.json", "references": "data/references.json",
                               "passages": "data/page_attributions.json"})
    if set(paths) != {"catalog", "references", "passages"}:
        raise ValueError("registry_snapshot_requires_three_inputs")
    data, bindings = {}, {}
    for name, path in paths.items():
        data[name], bindings[name], _ = bound_document(path, root)
    catalog, refdoc, pages = (data[key] for key in ("catalog", "references", "passages"))
    if pages.get("schema") != "keum.page-attributions.v1":
        raise ValueError("unsupported_passage_registry")
    concepts = editorial._unique(catalog, "concept")
    refs = editorial._unique(refdoc.get("records"), "reference")
    reviews = validate_reviews(pages.get("reviews"), catalog, refdoc)
    if len(reviews) != len(pages["reviews"]):
        raise ValueError("registry_snapshot_requires_located_reviews")
    links = set()
    for row in catalog:
        linked = row["bibliography"]["reference_ids"]
        if len(set(linked)) != len(linked) or not set(linked) <= set(refs):
            raise ValueError("duplicate_or_unknown_thematic_link")
        links.update((row["id"], rid) for rid in linked)
    located = {(row["concept_id"], row["reference_id"]) for row in reviews}
    scope = "current_canonical_registry_bytes"
    counters = []

    def add(name, value, unit, inputs=("catalog", "references", "passages"), **extra):
        counters.append(metric(name, value, unit, identity, scope,
                               {key: bindings[key] for key in inputs}, **extra))

    add("concepts", len(concepts), "concept", ("catalog",))
    add("reference_records", len(refs), "bibliographic_record", ("references",))
    add("normalized_dois", len({str(row["doi"]).strip().casefold().removeprefix("https://doi.org/")
                                for row in refs.values() if row.get("doi")}), "doi", ("references",))
    add("thematic_pairs", len(links), "concept_reference_pair")
    add("passage_attributions", len(reviews), "attribution_row")
    add("located_pairs", len(located), "concept_reference_pair")
    add("pairs_without_passage", len(links - located), "concept_reference_pair")
    add("located_pair_percent", 100 * len(located) / len(links) if links else None, "percent",
        numerator=len(located), denominator=len(links), interpretation="localization coverage, not scientific accuracy")
    add("reference_ids_with_passages", len({row["reference_id"] for row in reviews}), "bibliographic_reference_id")
    add("source_representations_with_passages", len({(row["source_url"].split("#", 1)[0], row["locator"]["kind"])
                                                     for row in reviews}), "url_and_locator_kind")
    for key, count in location_counts(reviews).items():
        add(key, count, "source_location")
    for method, count in sorted(Counter(row["review_method"] for row in reviews).items()):
        add("passages_by_method:" + method, count, "attribution_row")
    add("independent_human_reviews_established_by_generation", 0, "review_event",
        interpretation="Generating this snapshot performs no human review; imported decisions are reported separately.")
    add("independent_work_count", None, "independent_work", ("references",), interpretation="not established")
    return {**identity, "scope": scope, "input_manifest": bindings, "metrics": counters,
            "passage_ids": sorted(row["id"] for row in reviews),
            "thematic_pair_fingerprint": sha(encoded(sorted(links))),
            "source_bytes_revalidated": False, "scientific_claims_approved": 0}


def metadata_snapshot(spec, root=ROOT):
    identity = snapshot_identity(spec)
    scope = spec.get("scope")
    if not isinstance(scope, str) or not scope.strip():
        raise ValueError("metadata_snapshot_scope_required")
    report, binding, _ = bound_document(spec["path"], root)
    if report.get("schema") != "keum.bibliography.metadata-conflicts.v1":
        raise ValueError("unsupported_metadata_snapshot")
    findings, observations = report.get("findings"), report.get("observations")
    if not isinstance(findings, list) or not isinstance(observations, list):
        raise ValueError("metadata_findings_and_observations_required")
    by_id, subject_kinds = {}, defaultdict(set)
    for observation in observations:
        subject_kinds[observation["subject"]].add(observation["kind"])
    summaries = []
    for row in findings:
        identifier = row.get("conflict_id")
        if not isinstance(identifier, str) or not identifier or identifier in by_id:
            raise ValueError("missing_or_duplicate_metadata_stable_id")
        by_id[identifier] = row
        kinds = subject_kinds[row["subject"]]
        subject_scope = (SUBJECT_SCOPES[0] if "canonical_record" in kinds else
                         SUBJECT_SCOPES[1] if "discovery_provider" in kinds else SUBJECT_SCOPES[2])
        summaries.append({"stable_id": identifier, "subject": row["subject"], "field": row["field"],
                          "classification": row["classification"], "status": row["status"],
                          "evidence_sha256": row["evidence_sha256"], "subject_scope": subject_scope,
                          "observation_kinds": sorted(kinds)})
    active = [row for row in summaries if row["status"] in OPEN]
    contradictions = [row for row in active if row["classification"] in CONTRADICTIONS]
    summary = report.get("summary", {})
    # metadata_conflicts already includes resolution_stale in unresolved_findings.
    # Do not add stale_resolutions a second time.
    for key, actual in (("findings", len(findings)), ("unresolved_findings", len(active)),
                        ("unresolved_contradictions", len(contradictions))):
        if summary.get(key) != actual:
            raise ValueError("metadata_summary_disagrees_with_rows")
    bindings = {"metadata_report": binding}
    counters = []

    def add(name, value, unit="metadata_finding", view_scope=scope, **extra):
        counters.append(metric(name, value, unit, identity, view_scope, bindings, **extra))

    add("all_findings", len(findings))
    add("open_findings", len(active))
    add("open_contradictions", len(contradictions))
    add("stale_resolution_findings", sum(row["status"] == "resolution_stale" for row in summaries))
    for status, count in sorted(Counter(row["status"] for row in summaries).items()):
        add("findings_by_status:" + status, count)
    for field, count in sorted(Counter(row["field"] for row in active).items()):
        add("open_by_field:" + field, count)
    for classification, count in sorted(Counter(row["classification"] for row in active).items()):
        add("open_by_classification:" + classification, count)
    for group in SUBJECT_SCOPES:
        subset = [row for row in active if row["subject_scope"] == group]
        add("open_findings:" + group, len(subset), view_scope=scope + "/" + group)
        add("open_contradictions:" + group,
            sum(row["classification"] in CONTRADICTIONS for row in subset), view_scope=scope + "/" + group)
    for kind in sorted({kind for row in active for kind in row["observation_kinds"]}):
        add("open_with_observation_kind:" + kind,
            sum(kind in row["observation_kinds"] for row in active),
            interpretation="overlapping evidence-origin view; do not sum these categories")
    if isinstance(summary.get("input_errors"), int):
        add("input_errors", summary["input_errors"], "input_error")
    return {**identity, "scope": scope, "input_manifest": bindings,
            "upstream_input_manifest": report.get("input_manifest", []),
            "references_input": report.get("references_input"),
            "discovery_input": report.get("discovery_input"), "metrics": counters,
            "findings": sorted(summaries, key=lambda row: row["stable_id"]),
            "finding_set_sha256": sha(encoded(sorted(by_id))),
            "scope_definitions": {
                SUBJECT_SCOPES[0]: "Subject has a canonical_record observation in this exact report; other origins can contribute.",
                SUBJECT_SCOPES[1]: "Subject has discovery_provider evidence and no canonical_record observation in this report.",
                SUBJECT_SCOPES[2]: "Subject has neither canonical_record nor discovery_provider observations in this report.",
                "observations": "Actual origin names are retained; historical input dates are not relabeled as fresh online results."},
            "source_bytes_revalidated": False, "scientific_claims_approved": 0}


def compare_snapshots(before, after):
    old = {row["stable_id"]: row for row in before["findings"]}
    new = {row["stable_id"]: row for row in after["findings"]}
    added, removed, shared = set(new) - set(old), set(old) - set(new), set(old) & set(new)
    transitions = []
    for identifier in sorted(shared):
        a, b = old[identifier], new[identifier]
        if any(a[key] != b[key] for key in ("status", "classification", "evidence_sha256", "subject_scope")):
            transitions.append({"stable_id": identifier, "before": a, "after": b})
    resolved = [identifier for identifier in sorted(shared)
                if old[identifier]["status"] in OPEN and new[identifier]["status"] == "resolved"]
    result = {"schema": "keum.bibliography-snapshot-comparison.v1",
              "before_snapshot": before["id"], "after_snapshot": after["id"],
              "before_commit": before["source_commit"], "after_commit": after["source_commit"],
              "same_declared_scope": before["scope"] == after["scope"],
              "identical_finding_population": not added and not removed,
              "added_ids": sorted(added), "removed_ids": sorted(removed),
              "removed_open_ids_not_claimed_resolved": sorted(identifier for identifier in removed if old[identifier]["status"] in OPEN),
              "explicitly_resolved_shared_ids": resolved, "changed_shared_findings": transitions,
              "policy": "An absent ID is not a resolved finding. Count deltas alone do not measure editorial improvement."}
    bindings = {"before": {"sha256": sha(encoded(before))}, "after": {"sha256": sha(encoded(after))}}
    values = {"added_findings": len(added), "removed_findings": len(removed),
              "shared_findings": len(shared), "changed_shared_findings": len(transitions),
              "explicitly_resolved_shared_findings": len(resolved)}
    result["metrics"] = [metric(name, value, "metadata_finding", after,
                                "stable_id_comparison:" + before["id"] + "→" + after["id"], bindings)
                         for name, value in values.items()]
    return result


def source_check_snapshot(spec, root=ROOT):
    """Describe a particular machine-check run without applying it to new rows."""
    identity = snapshot_identity(spec)
    report, binding, _ = bound_document(spec["path"], root)
    if report.get("schema") != "keum.page-source-checks.v1" or not isinstance(report.get("results"), list):
        raise ValueError("unsupported_source_check_snapshot")
    rows = report["results"]
    ids = [row.get("review_id") for row in rows]
    if any(not isinstance(identifier, str) or not identifier for identifier in ids) or len(set(ids)) != len(ids):
        raise ValueError("missing_or_duplicate_checked_review_id")
    statuses = Counter(row.get("status") for row in rows)
    if not set(statuses) <= {"matched_page_excerpt", "matched_section_excerpt", "matched_table_excerpt", "blocked"}:
        raise ValueError("unknown_source_check_status")
    values = {"checked_reviews": len(rows), "matched_count": sum(count for key, count in statuses.items() if key.startswith("matched_")),
              "blocked_count": statuses["blocked"],
              "unique_source_representations": len({(row["source_url"].split("#", 1)[0], row["locator_kind"]) for row in rows})}
    for key, count in values.items():
        if report.get(key) != count:
            raise ValueError("source_check_summary_disagrees_with_rows")
    if report.get("status_counts") != dict(statuses):
        raise ValueError("source_check_status_counts_disagree")
    if report.get("scientific_claims_approved") != 0 or report.get("new_passage_reviews") != 0 or report.get("ledger_modified") is not False:
        raise ValueError("source_checker_cannot_claim_new_reviews_or_scientific_approval")
    if any(row.get("scientific_support_established") is not False or row.get("whole_work_reviewed") is not False for row in rows):
        raise ValueError("source_check_row_implies_unsupported_scientific_approval")
    scope = spec.get("scope", "saved_machine_checks_of_previously_attributed_passages")
    reviewset = sorted(({key: row.get(key) for key in (
        "review_id", "reference_id", "concept_id", "locator_kind", "source_url", "source_version_pinned",
        "passage_anchor_representation", "observed_sha256", "pdf_page_index", "actual_pdf_page_count", "table_id", "heading_match")}
                        for row in rows), key=lambda row: row["review_id"])
    reviewset_sha256 = sha(encoded(reviewset))
    values["reference_ids_in_checks"] = len({row["reference_id"] for row in rows})
    values["new_passage_reviews"] = 0
    values["scientific_claims_approved"] = 0
    bindings = {"source_checks": binding}
    units = {"unique_source_representations": "url_and_locator_kind", "reference_ids_in_checks": "bibliographic_reference_id",
             "new_passage_reviews": "review_event", "scientific_claims_approved": "scientific_claim"}
    counters = [metric(name, value, units.get(name, "attribution_check"),
                       identity, scope, bindings, reviewset_sha256=reviewset_sha256) for name, value in values.items()]
    for state, count in sorted(statuses.items()):
        counters.append(metric("checks_by_status:" + state, count, "attribution_check", identity, scope, bindings,
                               reviewset_sha256=reviewset_sha256))
    return {**identity, "scope": scope, "mode": report.get("mode"), "input_manifest": bindings,
            "metrics": counters, "reviewset_sha256": reviewset_sha256, "checked_review_ids": sorted(ids),
            "reviewset": reviewset, "applies_to_current_registry_automatically": False,
            "fingerprint_limit": "Fingerprint binds saved check identities, locators and observed source versions. The v1 checker does not bind complete attribution rows or their semantic interpretation.",
            "scientific_claims_approved": 0}


def generate(spec, root=ROOT):
    if not isinstance(spec, dict) or spec.get("schema") != SPEC_SCHEMA:
        raise ValueError("unsupported_status_input_specification")
    registry = registry_snapshot(spec["registry_snapshot"], root)
    snapshots = [metadata_snapshot(value, root) for value in spec.get("metadata_snapshots", [])]
    source_checks = [source_check_snapshot(value, root) for value in spec.get("source_check_snapshots", [])]
    ids = [registry["id"], *(row["id"] for row in snapshots), *(row["id"] for row in source_checks)]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate_snapshot_id")
    lookup = {row["id"]: row for row in snapshots}
    comparisons = []
    for pair in spec.get("compare", []):
        if not isinstance(pair, list) or len(pair) != 2 or any(key not in lookup for key in pair):
            raise ValueError("unknown_snapshot_comparison")
        comparisons.append(compare_snapshots(lookup[pair[0]], lookup[pair[1]]))
    result = {"schema": SCHEMA, "registry_snapshot": registry, "metadata_snapshots": snapshots,
              "source_check_snapshots": source_checks,
              "comparisons": comparisons, "specification_sha256": sha(encoded(spec)),
              "counting_policy": "Counters retain their source date, commit, scope and hashes. Distinct units are never added together.",
              "new_online_checks_performed": False, "human_identity_authenticated": False}
    result["report_sha256"] = sha(encoded(result))
    return result


def _md(value):
    return str(value).replace("|", "\\|").replace("\n", " ")


def render_markdown(report):
    lines = ["# Библиография: датированные срезы и границы проверки", "",
             "Счётчики относятся к указанным входным файлам. Генерация этой страницы не выполняет новую онлайн-проверку, чтение источников или человеческую оценку.", ""]
    for snapshot in [report["registry_snapshot"], *report["metadata_snapshots"], *report.get("source_check_snapshots", [])]:
        lines += ["## " + _md(snapshot["id"]), "", "Дата среза: " + (snapshot["observed_at"] or "не зафиксирована") + ".",
                  "Коммит получения среза: `" + (snapshot["source_commit"] or "не зафиксирован") + "`; состояние: `" + snapshot["source_state"] + "`.",
                  "Коммит, в котором сохранены байты: `" + (snapshot["checked_in_commit"] or "отдельно не указан") + "`.",
                  "Охват: `" + snapshot["scope"] + "`.", "",
                  "| Показатель | Значение | Единица |", "| --- | ---: | --- |"]
        for value in snapshot["metrics"]:
            count = "не установлено" if value["value"] is None else (
                f"{value['value']:.6f}" if isinstance(value["value"], float) else str(value["value"]))
            lines.append("| " + _md(value["name"]) + " | " + count + " | " + _md(value["unit"]) + " |")
        lines += ["", "Привязки входов:", ""]
        lines += ["- `" + _md(row["path"]) + "`: SHA-256 `" + row["sha256"] + "`."
                  for row in snapshot["input_manifest"].values()]
        if "scope_definitions" in snapshot:
            lines += ["", "Группы субъектов canonical / discovery / historical-or-other взаимоисключающие. Признаки происхождения наблюдений пересекаются; их нельзя складывать."]
        if "reviewset_sha256" in snapshot:
            lines += ["", "Отпечаток проверенного набора: `" + snapshot["reviewset_sha256"] + "`.",
                      "Успех этого запуска не переносится на новые или изменённые атрибуции. Совпадение текста не подтверждает смысл, независимость рецензента или научную достоверность."]
        lines += [""]
    for comparison in report["comparisons"]:
        lines += ["## Сопоставление " + _md(comparison["before_snapshot"]) + " → " + _md(comparison["after_snapshot"]), "",
                  "Сопоставлены стабильные идентификаторы замечаний. Исчезнувшая запись не засчитывается как разрешённая.", ""]
        lines += ["- " + _md(row["name"]) + ": " + str(row["value"]) + "." for row in comparison["metrics"]]
        lines += [""]
    lines += ["Точные идентификаторы, переходы статусов и происхождение каждого счётчика сохранены в `status.json`.", ""]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--markdown-output", type=Path)
    parser.add_argument("--check", action="store_true", help="Compare generated files with saved bytes without writing")
    args = parser.parse_args(argv)
    spec = editorial.parse(args.spec.read_bytes())
    report = generate(spec, args.root)
    output = args.output_dir
    documents = {"status-inputs.json": encoded(spec), "status.json": encoded(report),
                 "README.md": render_markdown(report).encode("utf-8")}
    if args.check:
        for name, raw in documents.items():
            if not (output / name).is_file() or (output / name).read_bytes() != raw:
                parser.error("saved status snapshot differs from its declared inputs: " + name)
        if args.markdown_output and args.markdown_output.read_bytes() != documents["README.md"]:
            parser.error("published Markdown differs from the dated status snapshot")
        print(json.dumps({"status": "verified", "report_sha256": report["report_sha256"]}))
        return
    if output.exists():
        parser.error("output directory already exists; preserve the old snapshot and choose a new directory")
    output.mkdir(parents=True)
    for name, raw in documents.items():
        (output / name).write_bytes(raw)
    if args.markdown_output:
        args.markdown_output.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_output.write_bytes(documents["README.md"])
    print(json.dumps({"report": str(output / "status.json"), "report_sha256": report["report_sha256"]}))


if __name__ == "__main__":
    main()
