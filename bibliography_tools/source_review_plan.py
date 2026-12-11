"""Group the current unlocalized concept/source pairs by exact reference ID.

Reading one work can serve several review tasks, but each thematic pair still
needs its own locator and interpretation. Neither a shared DOI nor a title match
merges works. Existing located passages remain distinct from human validation.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import hashlib
import io
import json
from pathlib import Path

from concept_engine import page_review

ROOT = Path(__file__).resolve().parents[1]
INPUTS = ("data/catalog.json", "data/references.json", "data/page_attributions.json")


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _index(rows, label):
    result = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("id") is None or row["id"] in result:
            raise ValueError("Missing or duplicate " + label)
        result[row["id"]] = row
    return result


def build(catalog, references, attributions):
    concepts = _index(catalog, "concept ID")
    refs = _index(references["records"], "reference ID")
    if references.get("count") != len(refs) or attributions.get("schema") != "keum.page-attributions.v1":
        raise ValueError("Reference count or attribution schema differs")
    for row in concepts.values():
        linked = row["bibliography"]["reference_ids"]
        if len(set(linked)) != len(linked) or not set(linked) <= set(refs):
            raise ValueError("Duplicate or missing concept/source pair")
    tasks = page_review.queue(catalog, references, attributions["reviews"])
    pending, located = defaultdict(list), defaultdict(list)
    for row in tasks:
        (pending if row["status"] == "pending_full_text_review" else located)[row["reference_id"]].append(row)
    records = []
    for rid, todo in pending.items():
        reference = refs[rid]
        records.append({"reference_id": rid, "title": reference["title"], "author": reference.get("author"),
                        "year": reference.get("year"), "url": reference["url"], "doi": reference.get("doi"),
                        "metadata_verification": reference.get("verification"),
                        "pending_pair_count": len(todo), "already_located_pair_count": len(located[rid]),
                        "pending_pairs": [{"concept_id": row["concept_id"], "concept": row["concept"], "task_id": row["task_id"]}
                                          for row in sorted(todo, key=lambda row: row["concept_id"])],
                        "existing_passage_ids": sorted({pid for row in located[rid] for pid in row["evidence_ids"]}),
                        "review_status": "pending_source_passage_review"})
    records.sort(key=lambda row: (-row["pending_pair_count"], row["reference_id"]))
    cumulative = 0
    for rank, row in enumerate(records, 1):
        cumulative += row["pending_pair_count"]
        row["reading_priority"] = rank
        row["cumulative_pairs_scheduled"] = cumulative
    located_count = sum(len(rows) for rows in located.values())
    return {"schema": "keum.source-grouped-page-review-plan.v1",
            "summary": {"reference_records": len(refs), "thematic_pairs": len(tasks),
                        "located_pairs": located_count, "unlocalized_pairs": cumulative,
                        "source_reading_groups": len(records), "attribution_rows": len(attributions["reviews"]),
                        "human_reviews_created": 0, "new_passages_located": 0, "scientific_claims_approved": 0},
            "ranking": "Descending number of pending thematic pairs, then exact reference ID; workload only, not source quality or scientific support.",
            "identity_rule": "Separate reference IDs remain separate even when DOI/title match; editions and publication units require evidence.",
            "completion_rule": "Review each listed pair independently. Supply exact edition, source identity, locator, short excerpt/token digest, interpretation, and scope. No bulk approval from reading a source.",
            "records": records}


def source_csv(plan):
    stream = io.StringIO(newline="")
    columns = ("reading_priority", "reference_id", "title", "author", "year", "doi", "url", "pending_pair_count", "already_located_pair_count")
    writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(plan["records"])
    return stream.getvalue().encode("utf-8-sig")


def documents(root=ROOT):
    root = Path(root)
    raw = [(root / path).read_bytes() for path in INPUTS]
    plan = build(*(json.loads(value) for value in raw))
    docs = {"plan.json": encoded(plan), "sources.csv": source_csv(plan)}
    bindings = {path: {"sha256": sha(value), "bytes": len(value)} for path, value in zip(INPUTS, raw)}
    return plan, docs, bindings


def prepare(directory, root=ROOT):
    plan, docs, bindings = documents(root)
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=False)
    for name, raw in docs.items():
        (directory / name).write_bytes(raw)
    manifest = {"schema": "keum.source-review-plan-bundle.v1", "inputs": bindings,
                "generator_sha256": sha(Path(__file__).read_bytes()),
                "page_review_code_sha256": sha(Path(page_review.__file__).read_bytes()),
                "files": {name: {"sha256": sha(raw), "bytes": len(raw)} for name, raw in docs.items()},
                "summary": plan["summary"]}
    (directory / "manifest.json").write_bytes(encoded(manifest))
    return manifest


def verify(directory, root=ROOT):
    plan, docs, bindings = documents(root)
    directory = Path(directory)
    manifest = json.loads((directory / "manifest.json").read_bytes())
    if manifest.get("schema") != "keum.source-review-plan-bundle.v1" or manifest.get("inputs") != bindings:
        raise ValueError("Page-review plan inputs changed")
    if (manifest.get("generator_sha256") != sha(Path(__file__).read_bytes())
            or manifest.get("page_review_code_sha256") != sha(Path(page_review.__file__).read_bytes())
            or manifest.get("summary") != plan["summary"] or set(manifest["files"]) != set(docs)):
        raise ValueError("Page-review plan implementation, summary, or output set differs")
    for name, expected in docs.items():
        raw = (directory / name).read_bytes()
        if raw != expected or manifest["files"][name] != {"sha256": sha(raw), "bytes": len(raw)}:
            raise ValueError("Page-review plan output does not reproduce: " + name)
    return {"status": "reproduced", **plan["summary"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "verify"))
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = prepare(args.directory, args.root) if args.action == "prepare" else verify(args.directory, args.root)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.exit(2, "source review planning blocked: " + str(exc) + "\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
