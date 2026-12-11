"""Verify an additive primary-passage review without rewriting published inputs.

The saved source check records a real reproduction of exact anchors. Offline
verification binds that record; --online separately reacquires the source bytes.
Neither operation is a human review or scientific validation of a KEUM claim.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from concept_engine import check_page_sources, page_review

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = Path("data/research_followup_2026-12-11/primary-passages")
INPUTS = ("data/catalog.json", "data/references.json", "data/page_attributions.json")
MANIFEST_SHA256 = "5d8b66a93651a734471b708671ea1d019570ac806c63c28b12cd5f22a545322d"


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError("Primary passage supplement: " + message)


def combined_reviews(catalog, references, baseline, supplement):
    require(baseline.get("schema") == supplement.get("schema") == "keum.page-attributions.v1", "schema differs")
    extra = supplement["reviews"]
    require(bool(extra) and all(row.get("review_method") == "ai_assisted_source_review" for row in extra),
            "supplement must declare AI-assisted source reading")
    rows = baseline["reviews"] + extra
    page_review.validate_reviews(rows, catalog, references)
    require(all(row.get("whole_work_reviewed") is False and row.get("scientific_support_for_concept") is False
                for row in extra), "passage scope cannot promote a claim")
    return {"schema": baseline["schema"], "policy": baseline["policy"], "reviews": rows}


def calculate(root=ROOT, directory=None):
    root = Path(root)
    directory = Path(directory) if directory is not None else root / DIRECTORY
    manifest_raw = (directory / "manifest.json").read_bytes()
    require(sha(manifest_raw) == MANIFEST_SHA256, "recorded source-reading manifest changed")
    manifest = json.loads(manifest_raw)
    require(manifest.get("schema") == "keum.primary-passage-supplement.v1", "manifest schema differs")
    require(set(manifest["baseline_sha256"]) == set(INPUTS), "baseline input set differs")
    for name in INPUTS:
        require(sha((root / name).read_bytes()) == manifest["baseline_sha256"][name], "published input changed: " + name)
    require(set(manifest["files_sha256"]) == {"supplement.json", "source-checks.json", "source-receipts.json"},
            "supplement file set differs")
    for name, expected in manifest["files_sha256"].items():
        require(sha((directory / name).read_bytes()) == expected, "supplement bytes changed: " + name)
    catalog, references, baseline = [json.loads((root / name).read_bytes()) for name in INPUTS]
    supplement = json.loads((directory / "supplement.json").read_bytes())
    combined = combined_reviews(catalog, references, baseline, supplement)
    checks = json.loads((directory / "source-checks.json").read_bytes())
    rows = supplement["reviews"]
    require(checks.get("schema") == "keum.page-source-checks.v1" and checks.get("blocked_count") == 0
            and checks.get("matched_count") == len(rows), "source anchors were not all reproduced")
    results = checks["results"]
    require(len(results) == len(rows) and len({r["review_id"] for r in results}) == len(rows), "source-check set differs")
    indexed = {r["review_id"]: r for r in results}
    receipts = json.loads((directory / "source-receipts.json").read_bytes())
    receipt_by_url = {r["url"]: r for r in receipts}
    require(len(receipt_by_url) == len(receipts), "duplicate source receipt")
    for row in rows:
        check = indexed.get(row["id"], {})
        require(all(check.get(key) == row.get(key) for key in ("reference_id", "concept_id", "source_url"))
                and check.get("locator_kind") == row["locator"]["kind"]
                and check.get("status", "").startswith("matched_"), "source-check identity differs")
        receipt = receipt_by_url.get(row["source_url"], {})
        require(receipt.get("status") == 200 and receipt.get("sha256") == check.get("observed_sha256")
                and receipt.get("bytes") == check.get("source_bytes") and bool(receipt.get("retrieved_at")),
                "source receipt differs from reproduced bytes")
    before = page_review.audit(catalog, references, baseline["reviews"])
    after = page_review.audit(catalog, references, combined["reviews"])
    new_pairs = sorted({(r["concept_id"], r["reference_id"]) for r in rows}
                       - {(r["concept_id"], r["reference_id"]) for r in baseline["reviews"] if r["status"] == "verified"})
    report = {
        "schema": "keum.primary-passage-followup-report.v1", "baseline": before, "combined_supplement": after,
        "new_attribution_rows": len(rows), "newly_located_pair_count": len(new_pairs),
        "newly_located_pairs": [{"concept_id": cid, "reference_id": rid} for cid, rid in new_pairs],
        "source_representations": len(receipts), "source_anchors_reproduced": len(results),
        "source_check_scope": "Previously retrieved bytes matched at the recorded check; offline verification does not make a new network request.",
        "manifest_sha256": sha((directory / "manifest.json").read_bytes()),
        "published_baseline_modified": False, "new_human_reviews": 0, "scientific_claims_approved": 0,
        "whole_works_reviewed": 0, "independent_human_validation": False,
    }
    require(after["pending_links"] == before["pending_links"] - len(new_pairs), "pair accounting differs")
    return report, combined, supplement, catalog, references


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "verify", "online"))
    parser.add_argument("--directory", type=Path, default=ROOT / DIRECTORY)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--cache", type=Path, default=ROOT / "build/source-cache-followup")
    args = parser.parse_args(argv)
    report, combined, supplement, catalog, references = calculate(directory=args.directory)
    if args.action == "prepare":
        for name, value in (("report.json", report), ("combined-attributions.json", combined)):
            with (args.directory / name).open("xb") as handle:
                handle.write(encoded(value))
    elif args.action == "verify":
        require((args.directory / "report.json").read_bytes() == encoded(report), "report differs")
        require((args.directory / "combined-attributions.json").read_bytes() == encoded(combined), "combined review differs")
    else:
        require(args.output is not None, "online result needs an explicit separate output")
        report = check_page_sources.check_sources(supplement, catalog, references, args.cache, online=True, refresh=True)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("xb") as handle:
            handle.write(encoded(report))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(report.get("blocked_count", 0) > 0)


if __name__ == "__main__":
    raise SystemExit(main())
