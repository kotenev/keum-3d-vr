"""Recompute prepared review coverage without promoting AI or emulator evidence.

This command audits explicitly named packets and the optional canonical human
ledger. It does not claim an exhaustive search for unsubmitted external reviews.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from bibliography_tools import human_review_packets, source_review_plan
from concept_engine import editorial_review
from evidence_tools import selector_v11_protocol
from reconstruction import review_corpus
from web_support import xr_evidence

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = "data/external_review_followup_2026-12-11"
HUMAN_PACKET = "data/bibliography_remediation_2026-12-10/review_packets/current/packet.json"
HUMAN_LEDGER = "data/editorial_review_decisions_independent.jsonl"
HOLDOUT = "data/selector_v11_followup_2026-12-08/clarified-holdout"
XR = "data/xr_evidence_followup_2026-12-06/emulator-review-packet"
CODE_PATHS = ("research_tools/external_review_audit.py", "reconstruction/review_corpus.py",
              "bibliography_tools/source_review_plan.py", "evidence_tools/selector_v11_protocol.py",
              "web_support/xr_evidence.py", *human_review_packets.CODE_PATHS)


def audit(root=ROOT):
    root = Path(root)
    bindings = {}

    def raw(path, optional=False):
        target = root / path
        if optional and not target.exists():
            bindings[path] = {"present": False}
            return b""
        value = target.read_bytes()
        bindings[path] = {"present": True, "sha256": source_review_plan.sha(value), "bytes": len(value)}
        return value

    def read(path):
        return json.loads(raw(path))

    for path in CODE_PATHS:
        raw(path)
    pages = source_review_plan.verify(root / DIRECTORY / "bibliography", root)
    images = review_corpus.verify(root / DIRECTORY / "images", root)
    for component in ("bibliography", "images"):
        manifest_path = f"{DIRECTORY}/{component}/manifest.json"
        manifest = read(manifest_path)
        for path in manifest["files"]:
            raw(f"{DIRECTORY}/{component}/{path}")
        for path in manifest["inputs"]:
            raw(path)
    image_manifest = read(DIRECTORY + "/images/source_manifest.json")
    available_sources = []
    for row in image_manifest["records"]:
        path = row.get("repository_path")
        if path is None:
            continue
        relative = Path(path)
        if relative.is_absolute() or ".." in relative.parts or not (root / path).resolve().is_relative_to(root.resolve()):
            raise ValueError("Recorded image path escapes the repository")
        value = raw(path)
        if source_review_plan.sha(value) != row["sha256"]:
            raise ValueError("Current image bytes differ from the source manifest: " + path)
        available_sources.append({"image_id": row["image_id"], "path": path,
                                  "sha256": row["sha256"], "bytes": len(value)})
    inputs = editorial_review.read_inputs(human_review_packets.input_paths(root))
    for path in human_review_packets.input_paths(root).values():
        raw(path.relative_to(root).as_posix())
    human = human_review_packets.check_packet(raw(HUMAN_PACKET), inputs,
                                              raw(HUMAN_LEDGER, optional=True), code_root=root)
    human_counts = {row["name"]: row["value"] for row in human["metrics"]}
    packet = read(HOLDOUT + "/review/reviewer-packet.json")
    reviewed = selector_v11_protocol.validate_reviews(
        packet, read(HOLDOUT + "/review/operator-binding.json"),
        [read(HOLDOUT + "/ai-reviews/reviewer-a.json"), read(HOLDOUT + "/ai-reviews/reviewer-b.json")],
        read(HOLDOUT + "/ai-reviews/adjudication.json"))
    benchmark = read(HOLDOUT + "/benchmark.json")
    xr_manifest = read(XR + "/manifest.json")
    raw("data/xr_evidence_followup_2026-12-06/README.md")
    xr_reports = {}
    for scene in ("atlas", "knowledge"):
        capture_name, audit_name = scene + "-capture.json", scene + "-audit.json"
        capture_raw, audit_raw = raw(XR + "/" + capture_name), raw(XR + "/" + audit_name)
        for name, value in ((capture_name, capture_raw), (audit_name, audit_raw)):
            if xr_manifest["files"][name] != {"sha256": source_review_plan.sha(value), "bytes": len(value)}:
                raise ValueError("XR packet hash changed: " + name)
        report = xr_evidence.audit(json.loads(capture_raw), xr_manifest["source_bindings"])
        report.update(capture_sha256=source_review_plan.sha(capture_raw), source_commit=xr_manifest["source_commit"])
        if report["status"] != "valid_capture" or report != json.loads(audit_raw):
            raise ValueError("Stored XR audit does not reproduce")
        xr_reports[scene] = report
    operator = read(XR + "/operator-template.json")
    for path in xr_evidence.SOURCES:
        raw(path)
    return {"schema": "keum.external-review-progress-audit.v1", "status": "reproduced_with_external_work_remaining",
            "input_files": bindings, "bibliography_work_plan": pages, "image_review_inventory": images,
            "available_image_source_checks": {"verified_count": len(available_sources), "records": available_sources,
                "scope": "Exact bytes at explicit repository_path entries only; dimensions and semantic/geometry fidelity are not independently remeasured."},
            "bibliography_human_review": {"counts": human_counts, "outcomes": human["outcomes"],
                                          "identity_authenticated": human["identity_authenticated"],
                                          "ledger_supplied": bindings[HUMAN_LEDGER]["present"]},
            "published_candidate_holdout": {"case_count": len(packet["cases"]), "review_status": reviewed["status"],
                "independent_human_validation": reviewed["independent_human_validation"],
                "identity_verification": reviewed["identity_verification"],
                "benchmark_evaluation_status": benchmark["evaluation_status"],
                "independent_holdout": False,
                "scope": "Published AI-authored candidate and saved AI-assisted reviews; neither independent authorship nor concealed first-use validation is established."},
            "retained_xr_packet": {"runtime_evidence_kind": "IWER_emulation",
                "source_commit": xr_manifest["source_commit"],
                "four_source_files_match_current_bytes": xr_evidence.source_bindings(root) == xr_manifest["source_bindings"],
                "capture_audits": xr_reports,
                "operator_scenarios_not_recorded": sum(row["status"] == "not_recorded" for row in operator["scenarios"]),
                "physical_headset_qualification": False, "independent_hardware_review": False},
            "completed_manual_image_reviews_imported_by_this_audit": 0,
            "scope": "Regenerated work queues, explicit current bibliography ledger, saved candidate-holdout reviews, and named XR packet only. No human, physical-device, source-reading or observational validation is performed by generation."}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "verify"))
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--report", type=Path, default=Path(DIRECTORY) / "audit.json")
    args = parser.parse_args(argv)
    try:
        report = audit(args.root)
        expected = source_review_plan.encoded(report)
        if args.action == "prepare":
            args.report.parent.mkdir(parents=True, exist_ok=True)
            with args.report.open("xb") as stream:
                stream.write(expected)
        elif args.report.read_bytes() != expected:
            raise ValueError("External-review audit no longer reproduces; preserve this report and prepare a new version")
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.exit(2, "external-review audit blocked: " + str(exc) + "\n")
    print(json.dumps({"status": report["status"], "report": str(args.report),
                      "unlocalized_pairs": report["bibliography_work_plan"]["unlocalized_pairs"],
                      "source_reading_groups": report["bibliography_work_plan"]["source_reading_groups"],
                      "image_slots": report["image_review_inventory"]["source_slots"],
                      "independent_human_validation": report["published_candidate_holdout"]["independent_human_validation"],
                      "physical_headset_qualification": False}, ensure_ascii=False))


if __name__ == "__main__":
    main()
