"""Reproduce bibliography remediation, scoped status and independent review packets."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import io
import json
from pathlib import Path
import subprocess
import zipfile

from . import bibliography_status, human_review_packets, replay
from concept_engine import editorial_review

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = Path("data/bibliography_remediation_2026-12-10")
BASELINE = DIRECTORY / "baseline"
STATUS = DIRECTORY / "status"
SPEC = DIRECTORY / "status-inputs.json"
PACKET = DIRECTORY / "review_packets/current"
ARTIFACT_SHA = "6a8b2613dac1a7db2babdb3871bc8177391996c5d0a69b91c2a2e23ab14f0456"
PAGE_STATUS_START = "<!-- BEGIN GENERATED PAGE ATTRIBUTION STATUS -->"
PAGE_STATUS_END = "<!-- END GENERATED PAGE ATTRIBUTION STATUS -->"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError("Bibliography pipeline: " + message)


def read(path):
    raw = Path(path).read_bytes()
    return json.loads(gzip.decompress(raw) if Path(path).suffix == ".gz" else raw)


def verify_baseline(root=ROOT):
    root = Path(root).resolve()
    receipt = read(root / BASELINE / "receipt.json")
    require(receipt["source_artifact_sha256"] == ARTIFACT_SHA and
            receipt["source_commit"] == "521876f6352503f22e0068b35a3ea98ee92d4189" and
            receipt["source_run_id"] == 48485618570 and receipt["source_artifact_id"] == 16372473550,
            "baseline provenance differs")
    parts = receipt.get("source_artifact_parts", [])
    expected_paths = [str(BASELINE / f"source-artifact.zip.part-{index:02d}") for index in (1, 2)]
    require([part.get("path") for part in parts] == expected_paths,
            "original CI archive part order or paths differ")
    archive = bytearray()
    for part in parts:
        raw = (root / part["path"]).read_bytes()
        require(len(raw) == part["size_bytes"] and sha(raw) == part["sha256"], "original archive part changed")
        archive.extend(raw)
    require(len(archive) == receipt.get("source_artifact_size_bytes") == 12623797 and
            sha(archive) == ARTIFACT_SHA, "original CI artifact changed")
    with zipfile.ZipFile(io.BytesIO(archive)) as source:
        for member, binding in receipt["files"].items():
            stored = (root / binding["path"]).read_bytes()
            require(sha(stored) == binding["stored_sha256"], "retained baseline file changed")
            raw = gzip.decompress(stored) if binding["path"].endswith(".gz") else stored
            require(sha(raw) == binding["sha256"] and len(raw) == binding["size_bytes"] and raw == source.read(member),
                    "baseline member does not reproduce original artifact bytes")
    return {"status": "verified", "artifact_sha256": ARTIFACT_SHA, "artifact_id": 16372473550,
            "members_verified": len(receipt["files"]), "new_source_requests": 0}


def metadata_replay(root=ROOT, report=None, *, reject_stale=True, live_revisions=False):
    from . import metadata_remediation
    root = Path(root).resolve()
    before = report if report is not None else read(root / BASELINE / "metadata-conflicts.json.gz")
    if live_revisions:
        require(report is not None, "live revisions require an explicit current report")
        from . import live_metadata_revisions
        after, audit = live_metadata_revisions.apply(before, root=root)
    else:
        after, audit = metadata_remediation.apply_remediation(before, root=root)
    old_ids = [r["conflict_id"] for r in before["findings"]]
    new_ids = [r["conflict_id"] for r in after["findings"]]
    require(old_ids == new_ids and len(set(new_ids)) == len(new_ids), "remediation removed, reordered or duplicated findings")
    require(after["summary"].get("canonical_records_changed") == 0 and
            after["summary"].get("claims_promoted") == 0, "metadata review changes canonical or scientific status")
    if reject_stale:
        require(not after.get("input_errors") and after["summary"].get("stale_resolutions", 0) == 0,
                "input errors or stale metadata decisions remain")
    if report is None:
        expected = read(root / DIRECTORY / "metadata/after.json.gz")
        require(after == expected, "published after-report differs from complete decision replay")
    return after, audit


def status_documents(root=ROOT):
    root = Path(root).resolve()
    spec = read(root / SPEC)
    report = bibliography_status.generate(spec, root)
    documents = {"status-inputs.json": bibliography_status.encoded(spec),
                 "status.json": bibliography_status.encoded(report),
                 "README.md": bibliography_status.render_markdown(report).encode("utf-8")}
    return report, documents


def page_attribution_document(report, current):
    """Refresh current counters while preserving the separately dated history."""
    text = current.decode("utf-8")
    require(text.count(PAGE_STATUS_START) == 1 and text.count(PAGE_STATUS_END) == 1 and
            text.index(PAGE_STATUS_START) < text.index(PAGE_STATUS_END),
            "page-attribution.md requires one ordered generated status block")
    registry = report["registry_snapshot"]
    metrics = {row["name"]: row["value"] for row in registry["metrics"]}
    rows = [
        ("Атрибуции фрагментов", metrics["passage_attributions"]),
        ("Источники с локализованным фрагментом", metrics["reference_ids_with_passages"]),
        ("Различные места в источниках", metrics["unique_source_locations"]),
        ("Различные PDF-страницы", metrics["unique_pdf_pages"]),
        ("Различные HTML-разделы", metrics["unique_html_sections"]),
        ("Различные JATS-таблицы", metrics.get("unique_jats_tables", 0)),
        ("Пары «концепция — источник» с фрагментом", metrics["located_pairs"]),
        ("Всего тематических пар", metrics["thematic_pairs"]),
        ("Пары без локализованного фрагмента", metrics["pairs_without_passage"]),
        ("Атрибуции с методом `ai_assisted_source_review`", metrics.get("passages_by_method:ai_assisted_source_review", 0)),
        ("Атрибуции с методом `human_source_review`", metrics.get("passages_by_method:human_source_review", 0)),
    ]
    lines = [PAGE_STATUS_START, "", "## Текущее состояние канонического реестра", "",
             "Счётчики автоматически пересчитываются из канонических JSON. "
             "Проверка `python -m bibliography_tools.pipeline docs --check` отклоняет устаревшие значения.", "",
             "| Показатель | Значение |", "| --- | ---: |"]
    lines.extend(f"| {label} | {value} |" for label, value in rows)
    lines += ["", "Количество атрибуций, разных мест и тематических пар учитывается раздельно. "
              "Метод `human_source_review` отражает запись в реестре и сам по себе не удостоверяет личность или независимость рецензента. "
              "Генерация сводки не выполняет чтение источников, человеческую рецензию или научное одобрение.", "",
              "SHA-256 текущего `data/page_attributions.json`: `" +
              registry["input_manifest"]["passages"]["sha256"] + "`.", "",
              "[Полный аудит покрытия](bibliography-coverage-audit.md) и "
              "[датированные срезы](current-status.md) содержат происхождение счётчиков и границы проверки.", "",
              PAGE_STATUS_END]
    start = text.index(PAGE_STATUS_START)
    end = text.index(PAGE_STATUS_END) + len(PAGE_STATUS_END)
    return (text[:start] + "\n".join(lines) + text[end:]).encode("utf-8")


def docs(root=ROOT, check=False):
    root = Path(root).resolve()
    report, documents = status_documents(root)
    targets = {root / STATUS / name: raw for name, raw in documents.items()}
    targets[root / "mkdocs/current-status.md"] = documents["README.md"]
    page_path = root / "mkdocs/page-attribution.md"
    require(page_path.is_file(), "missing status document: mkdocs/page-attribution.md")
    targets[page_path] = page_attribution_document(report, page_path.read_bytes())
    for path, raw in targets.items():
        if check:
            require(path.is_file() and path.read_bytes() == raw, "stale status document: " + str(path.relative_to(root)))
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
    return {"status": "verified" if check else "generated", "report_sha256": report["report_sha256"],
            "documents": len(targets), "human_reviews_created": 0}


def verify_packet(root=ROOT):
    root = Path(root).resolve()
    directory = root / PACKET
    manifest = read(directory / "manifest.json")
    for row in manifest["files"]:
        path = (directory / row["path"]).resolve()
        require(path.is_relative_to(directory.resolve()) and path.is_file() and not path.is_symlink(), "invalid packet member")
        raw = path.read_bytes()
        require(sha(raw) == row["sha256"] and len(raw) == row["bytes"], "packet member bytes changed")
    raw = (directory / "packet.json").read_bytes()
    require(sha(raw) == manifest["packet_sha256"], "packet digest differs")
    inputs = editorial_review.read_inputs(human_review_packets.input_paths(root))
    report = human_review_packets.check_packet(raw, inputs, code_root=root)
    template = read(directory / "decisions-template.json")
    require(template == human_review_packets.decision_template(json.loads(raw), sha(raw)),
            "blank review template was filled or modified")
    require(manifest.get("human_decisions_created") == 0 and manifest.get("identity_authenticated") is False,
            "packet generation falsely claims human review")
    require((root / "mkdocs/labs/bibliography-review.html").read_bytes() == (directory / "index.html").read_bytes(),
            "published human review page differs from the checked packet")
    return report


def verify(root=ROOT):
    base = verify_baseline(root)
    _, passages = replay.replay(root)
    after, metadata = metadata_replay(root)
    packet = verify_packet(root)
    status = docs(root, check=True)
    return {"schema": "keum.bibliography-remediation-verification.v1", "status": "verified",
            "baseline": base, "source_replay": passages, "metadata_replay": metadata,
            "metadata_after_summary": after["summary"], "independent_review_packet": packet,
            "status_documents": status, "new_network_requests_in_this_replay": 0,
            "human_reviews_created": 0, "scientific_claims_approved": 0, "canonical_files_written": 0}


def online(metadata_path, discovery_path, output_dir, root=ROOT):
    """Apply decisions to this live run; missing/stale evidence is never auto-closed."""
    root = Path(root).resolve()
    report = read(metadata_path)
    raw = Path(discovery_path).read_bytes()
    if Path(discovery_path).suffix == ".gz":
        raw = gzip.decompress(raw)
    require(report["discovery_input"]["sha256"] == sha(raw), "live discovery does not match metadata report")
    requested_target = Path(output_dir)
    target = requested_target.resolve()
    require(target.is_relative_to(root / "build"), "live reports must be under build/")
    require(not requested_target.exists() and not requested_target.is_symlink() and not target.exists(),
            "live output directory must be new; retained reports must not be overwritten or mixed")
    protected = {Path(metadata_path).resolve(), Path(discovery_path).resolve()}
    require(not protected.intersection((target / name).resolve() for name in
            ("metadata-after.json", "metadata-remediation-audit.json", "status.json", "README.md")),
            "live output would overwrite an input")
    after, audit = metadata_replay(root, report, reject_stale=False, live_revisions=True)
    target.mkdir(parents=True, exist_ok=False)
    for name, value in (("metadata-after.json", after), ("metadata-remediation-audit.json", audit)):
        (target / name).write_bytes(replay.canonical_bytes(value))
    require(not after.get("input_errors") and after["summary"].get("stale_resolutions", 0) == 0,
            "input errors or stale metadata decisions remain; complete after-report and audit were saved")
    stamp = datetime.now(timezone.utc).isoformat()
    spec = read(root / SPEC)
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    spec["metadata_snapshots"].append({"id": "live-remediated-" + stamp,
        "observed_at": stamp, "source_commit": commit,
        "source_state": "working_tree_bytes", "scope": "canonical_discovery_historical_union",
        "path": str((target / "metadata-after.json").relative_to(root))})
    spec["compare"] = [*spec.get("compare", []), ["ci-10dec", spec["metadata_snapshots"][-1]["id"]]]
    current = bibliography_status.generate(spec, root)
    (target / "status.json").write_bytes(bibliography_status.encoded(current))
    (target / "README.md").write_text(bibliography_status.render_markdown(current))
    return {"status": "verified_current_editorial_scope", "observed_at": stamp, "after": after["summary"],
            "metadata_remediation": audit["counts"], "human_reviews_created": 0, "scientific_claims_approved": 0}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    validation = sub.add_parser("verify")
    validation.add_argument("--output", type=Path, required=True)
    document = sub.add_parser("docs")
    document.add_argument("--check", action="store_true")
    live = sub.add_parser("online")
    live.add_argument("--metadata-report", type=Path, required=True)
    live.add_argument("--discovery", type=Path, required=True)
    live.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "docs":
        result = docs(check=args.check)
    elif args.command == "online":
        result = online(args.metadata_report, args.discovery, args.output_dir)
    else:
        result = verify()
        path = args.output.resolve()
        require(path.is_relative_to(ROOT / "build"), "verification outputs must be under build/")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(replay.canonical_bytes(result))
    print(json.dumps({key: value for key, value in result.items() if key not in
        {"source_replay", "metadata_replay", "independent_review_packet"}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
