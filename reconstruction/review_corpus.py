"""Normalize every declared image source for the existing manual-review validator.

Historical manifests and semantic links are inputs, never rewritten. Numeric IDs
for appended sources are an explicit alias table in this bundle, not new source
evidence. Missing hashes or dimensions remain missing and block completed review.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INPUTS = {
    "corpus": "reconstruction/results/corpus_59.json",
    "babbitt": "reconstruction/results/babbitt_33_manifest.json",
    "links": "reconstruction/results/concept_image_links_581.json",
    "recovered": "data/recovered_source_49_2026-12-04/manual_review_queue.json",
}


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2,
                       allow_nan=False) + "\n").encode("utf-8")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _unique(rows, key, label):
    result = {}
    for row in rows:
        value = row.get(key)
        if value is None or value in result:
            raise ValueError("Missing or duplicate " + label)
        result[value] = row
    return result


def _filename(value):
    if not isinstance(value, str) or not value or Path(value).name != value or value in {".", ".."}:
        raise ValueError("Source aliases must be plain filenames")
    return value


def _provenance(row):
    size, digest = row.get("original_size"), row.get("sha256")
    return (isinstance(size, list) and len(size) == 2
            and all(type(value) is int and value > 0 for value in size)
            and isinstance(digest, str) and len(digest) == 64
            and all(value in "0123456789abcdef" for value in digest))


def build(corpus, babbitt, links, recovered):
    if corpus.get("schema") != "keum.corpus.v2" or babbitt.get("schema") != "keum.babbitt.images.v1":
        raise ValueError("Unsupported source manifests")
    if links.get("schema") != "keum.traceability.v5" or recovered.get("schema") != "keum.recovered_manual_review_queue.v1":
        raise ValueError("Unsupported links or recovery queue")
    original = _unique(corpus["records"], "image_id", "original image ID")
    if not original or any(type(key) is not int or key <= 0 for key in original):
        raise ValueError("Original image IDs must be positive integers")
    if corpus["file_slots"] != len(original) or babbitt["count"] != len(babbitt["records"]):
        raise ValueError("Source counts disagree with records")
    _unique(babbitt["records"], "filename", "Babbitt filename")
    concepts = _unique(links["records"], "concept_id", "concept ID")
    rows, aliases = {}, {}

    def add(source, source_namespace):
        row = dict(source)
        filename = _filename(row["filename"])
        if filename in aliases:
            raise ValueError("Ambiguous source filename across manifests: " + filename)
        if source_namespace != "original_corpus":
            row["image_id"] = max(rows, default=0) + 1
        row["source_namespace"] = source_namespace
        row["provenance_status"] = "hash_and_dimensions_recorded" if _provenance(row) else "missing_hash_or_dimensions"
        rows[row["image_id"]] = row
        aliases[filename] = row["image_id"]

    for key in sorted(original):
        if not _provenance(original[key]):
            raise ValueError("Original source lacks valid recorded provenance")
        add(original[key], "original_corpus")
    # Preserve the input manifest order; the resulting explicit alias map is
    # bound to these exact bytes. Do not silently reuse a different map later.
    for row in babbitt["records"]:
        source = {"filename": row["filename"], "sha256": row.get("sha256"),
                  "original_size": [row.get("width"), row.get("height")],
                  "status": "unverified-candidates", "origin": "babbitt_manifest"}
        if not _provenance(source):
            raise ValueError("Babbitt source lacks valid recorded provenance")
        add(source, "babbitt_filename")
    referenced_filenames = set()
    for row in concepts.values():
        for field in ("image_ids", "candidate_image_ids"):
            values = row.get(field)
            if not isinstance(values, list) or len(set(values)) != len(values):
                raise ValueError("Missing or duplicate source links")
            for value in values:
                if type(value) is int:
                    if value not in original:
                        raise ValueError("Unknown numeric source in historical links")
                elif isinstance(value, str):
                    referenced_filenames.add(_filename(value))
                else:
                    raise ValueError("Unsupported source alias")
    for filename in sorted(referenced_filenames - set(aliases)):
        add({"filename": filename, "sha256": None, "original_size": None,
             "status": "missing_source_provenance", "origin": "filename_only_in_links"}, "unbound_filename")
    if links.get("source_image_count") != len(rows):
        raise ValueError("Declared source count differs from normalized source inventory")
    normalized, candidates, catalog_hints = [], defaultdict(set), defaultdict(set)
    for row in links["records"]:
        new = dict(row)
        for field, index in (("image_ids", catalog_hints), ("candidate_image_ids", candidates)):
            new[field] = [value if type(value) is int else aliases[value] for value in row[field]]
            for image_id in new[field]:
                index[image_id].add(row["concept_id"])
        normalized.append(new)
    recovery = _unique(recovered["records"], "image_id", "recovered image ID")
    tasks = []
    for image_id, row in sorted(rows.items()):
        item = recovery.get(image_id)
        if item and (item["source"]["sha256"] != row.get("sha256")
                     or item["source"]["original_size"] != row.get("original_size")):
            raise ValueError("Recovery queue source identity differs from manifest")
        tasks.append({"image_id": image_id, "filename": row["filename"],
                      "source_sha256": row.get("sha256"), "original_size": row.get("original_size"),
                      "provenance_status": row["provenance_status"],
                      "source_bytes_verified_this_run": False,
                      "source_acquisition_status": "supply_original_and_verify_hash" if _provenance(row) else "supply_original_then_establish_provenance",
                      "recorded_recovery_source": item["source"] if item else None,
                      "recorded_recovery_model": item["model"] if item else None,
                      "catalog_hint_concept_ids": sorted(catalog_hints[image_id]),
                      "candidate_concept_ids": sorted(candidates[image_id]),
                      "manual_review_status": "not_recorded_in_this_work_queue",
                      "geometry_verified": False, "scientific_claim_verified": False})
    groups = defaultdict(list)
    for row in rows.values():
        if row.get("sha256"):
            groups[row["sha256"]].append(row["image_id"])
    summary = {"source_slots": len(rows), "hash_bound_sources": sum(_provenance(r) for r in rows.values()),
               "unique_recorded_source_hashes": len(groups),
               "sources_missing_provenance": [r["filename"] for r in rows.values() if not _provenance(r)],
               "original_integer_ids_preserved": len(original), "filename_aliases_added": len(rows) - len(original),
               "recovery_models_recorded": len(recovery), "human_reviews_created": 0,
               "source_bytes_verified_this_run": 0, "scientific_claims_approved": 0}
    return {
        "source_manifest.json": {"schema": "keum.corpus.v3-review-aliases", "file_slots": len(rows),
                                 "records": list(rows.values()), "summary": summary,
                                 "duplicate_hash_groups": [ids for ids in groups.values() if len(ids) > 1]},
        "concept_image_links.json": {**links, "schema": "keum.traceability.v5", "records": normalized,
                                     "normalization_scope": "Filename aliases only; no semantic decisions or status promotions."},
        "alias_map.json": {"schema": "keum.image-source-aliases.v1", "filename_to_image_id": aliases,
                           "original_integer_ids": sorted(original),
                           "binding_rule": "Use this alias table only with its bound normalized manifest and links."},
        "review_queue.json": {"schema": "keum.complete-image-review-queue.v1", "summary": summary,
                              "records": tasks,
                              "scope": "Preparation queue; no completed manual review is inferred from historical hints, automatic contours, or byte hashes."},
    }


def documents(root=ROOT):
    root = Path(root)
    raw = {key: (root / path).read_bytes() for key, path in INPUTS.items()}
    docs = build(*(json.loads(raw[key]) for key in INPUTS))
    return docs, {path: {"sha256": sha(raw[key]), "bytes": len(raw[key])} for key, path in INPUTS.items()}


def prepare(output, root=ROOT):
    docs, inputs = documents(root)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    files = {}
    for name, value in docs.items():
        raw = encoded(value)
        (output / name).write_bytes(raw)
        files[name] = {"sha256": sha(raw), "bytes": len(raw)}
    manifest = {"schema": "keum.image-review-corpus-bundle.v1", "inputs": inputs, "files": files,
                "generator_sha256": sha(Path(__file__).read_bytes()), "summary": docs["review_queue.json"]["summary"]}
    (output / "manifest.json").write_bytes(encoded(manifest))
    return manifest


def verify(output, root=ROOT):
    docs, inputs = documents(root)
    output = Path(output)
    manifest = json.loads((output / "manifest.json").read_bytes())
    if manifest.get("schema") != "keum.image-review-corpus-bundle.v1" or manifest.get("inputs") != inputs:
        raise ValueError("Review bundle input bytes changed")
    if manifest.get("generator_sha256") != sha(Path(__file__).read_bytes()) or set(manifest["files"]) != set(docs):
        raise ValueError("Review bundle generator or file set changed")
    for name, value in docs.items():
        raw = (output / name).read_bytes()
        if raw != encoded(value) or manifest["files"][name] != {"sha256": sha(raw), "bytes": len(raw)}:
            raise ValueError("Review bundle output does not reproduce: " + name)
    if manifest.get("summary") != docs["review_queue.json"]["summary"]:
        raise ValueError("Review bundle summary differs")
    return {"status": "reproduced", **manifest["summary"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "verify"))
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = prepare(args.directory, args.root) if args.action == "prepare" else verify(args.directory, args.root)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.exit(2, "review corpus blocked: " + str(exc) + "\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
