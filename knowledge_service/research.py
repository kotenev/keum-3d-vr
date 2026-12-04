"""Read validated research statements with their assumptions and exact sources.

This is a deterministic evidence index, not an automatic theorem prover or a
scientific-approval endpoint. No network, LLM or canonical mutation is involved.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from concept_engine.research_registry import (
    DEFAULT_INDEX, ROOT, MATH_KINDS, _bound_bytes, _json, _path, validate_registry,
)


def research_index(*, repository_root=ROOT, index_path=DEFAULT_INDEX,
                   concept_id=None, kind=None, statement_id=None):
    """Return only explicitly registered statements after exact-byte validation.

    Filters never widen a statement's assumptions or synthesize conclusions from
    similarity. An unknown statement raises KeyError rather than a guessed answer.
    """
    if concept_id is not None and (type(concept_id) is not int or concept_id <= 0):
        raise ValueError("concept_id must be a positive integer")
    if kind is not None and kind not in MATH_KINDS | {"empirical_hypothesis"}:
        raise ValueError("Unknown research statement kind")
    if statement_id is not None and (not isinstance(statement_id, str) or not statement_id.strip()):
        raise ValueError("statement_id must be a nonempty string")
    root = Path(repository_root)
    raw_index = _path(root, index_path).read_bytes()
    manifest = _json(raw_index, "research registry")
    audit = validate_registry(manifest, repository_root=root)
    catalog = _json(_bound_bytes(root, manifest["catalog"], "Catalog"), "catalog")
    if concept_id is not None and concept_id not in {row["id"] for row in catalog}:
        raise KeyError("Unknown catalog concept: " + str(concept_id))
    readings, statements = {}, []
    for binding in manifest["evidence_files"]:
        # Revalidate the bytes actually returned, rather than trusting a cached
        # report if a source file changes between calls.
        data = _json(_bound_bytes(root, binding, "Research evidence"), binding["path"])
        readings.update({row["id"]: {**row, "evidence_file": binding["path"],
                                   "evidence_sha256": binding["sha256"]}
                         for row in data["readings"]})
        statements.extend({**row, "evidence_file": binding["path"],
                           "evidence_sha256": binding["sha256"]}
                          for row in data["hypotheses"])
    if statement_id is not None and statement_id not in {row["id"] for row in statements}:
        raise KeyError("Unknown registered research statement: " + statement_id)
    selected = [row for row in statements
                if (concept_id is None or concept_id in row["concept_ids"])
                and (kind is None or kind == row["kind"])
                and (statement_id is None or statement_id == row["id"])]
    selected.sort(key=lambda row: row["id"])
    for row in selected:
        row["source_readings"] = [readings[rid] for rid in row["source_reading_ids"]]
        row["concept_link_interpretation"] = "thematic_model_relation_not_empirical_confirmation"
    return {
        "schema": "keum.research-index.v1", "status": "valid_structure_and_bindings",
        "registry_sha256": hashlib.sha256(raw_index).hexdigest(),
        "filters": {"concept_id": concept_id, "kind": kind, "statement_id": statement_id},
        "statement_count": len(selected), "statements": selected, "audit": audit,
        "semantic_proof_verified": False, "empirical_confirmation_inferred": False,
        "canonical_promotions": 0,
        "policy": "Read assumptions, proof steps and limitations together. Exact hashes and finite computations do not certify semantic proof or empirical truth. Concept links only establish the declared thematic relation.",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", default=DEFAULT_INDEX)
    parser.add_argument("--concept-id", type=int)
    parser.add_argument("--kind", choices=sorted(MATH_KINDS | {"empirical_hypothesis"}))
    parser.add_argument("--statement-id")
    args = parser.parse_args(argv)
    try:
        report = research_index(index_path=args.index, concept_id=args.concept_id,
                                kind=args.kind, statement_id=args.statement_id)
    except (ValueError, KeyError, OSError) as exc:
        print(json.dumps({"status": "unavailable_or_invalid_binding", "error": str(exc),
                          "semantic_proof_verified": False}, ensure_ascii=False))
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
