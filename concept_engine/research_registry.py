"""Validate research-ledger structure and exact file bindings, never its truth.

This gate neither rereads publishers nor proves mathematics or biology. It
keeps partial reading, conditional proofs, proposed experiments and finite
checks distinguishable, and cannot promote canonical scientific flags.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
REGISTRY_SCHEMA = "keum.research.registry.v1"
REPORT_SCHEMA = "keum.research.registry-audit.v1"
DEFAULT_INDEX = "data/research_registry_2026-12-03.json"
MATH_KINDS = {"mathematical_theorem", "mathematical_counterexample"}
PARTIAL_EXTENTS = {"section", "excerpt", "transcription", "abstract", "metadata_only", "partial_work"}
NO_PROMOTION_FLAGS = {"scientific_verified", "primary_verified", "scientific_evidence_for_claim",
    "primary_source_verified", "empirical_proven", "semantic_proof_verified", "machine_proof_verified",
    "finite_checks_are_universal_proof", "finite_checks_prove_universal_claim",
    "numerical_tests_prove_theorem", "computational_verification_is_proof"}
COMPUTATION_SECTIONS = {"computational_verification", "computational_checks", "numerical_checks", "finite_checks"}


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _text(value, label):
    _require(isinstance(value, str) and bool(value.strip()), label + " must be nonempty text")
    return value


def _identifier(value, label):
    _text(value, label)
    _require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]*", value), label + " has an invalid identifier")
    return value


def _texts(value, label, *, allow_empty=False):
    _require(isinstance(value, list) and (allow_empty or bool(value)), label + " must be a nonempty list")
    for item in value:
        _text(item, label + " item")
    return value


def _url(value, label):
    _text(value, label)
    _require(value == value.strip() and not any(c.isspace() for c in value), label + " contains whitespace")
    try:
        parts = urlsplit(value)
        _ = parts.port
    except ValueError as exc:
        raise ValueError(label + " is not a valid URL") from exc
    _require(parts.scheme in ("http", "https") and parts.hostname and not parts.username and not parts.password,
             label + " must be a public HTTP(S) source URL without credentials")


def _path(root, value):
    _text(value, "Snapshot path")
    path = Path(value)
    _require(not path.is_absolute() and ".." not in path.parts and "\\" not in value,
             "Snapshot paths must be relative to the repository without traversal")
    resolved = (root / path).resolve()
    _require(resolved.is_relative_to(root.resolve()), "Snapshot path escapes the repository")
    return resolved


def _json(raw, label):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            _require(key not in result, label + ": duplicate JSON key " + key)
            result[key] = value
        return result

    def invalid_constant(value):
        raise ValueError(label + ": nonfinite JSON number " + value)

    def finite_float(value):
        number = float(value)
        _require(math.isfinite(number), label + ": nonfinite JSON number " + value)
        return number

    return json.loads(raw, object_pairs_hook=unique, parse_constant=invalid_constant, parse_float=finite_float)


def _bound_bytes(root, binding, label):
    _require(isinstance(binding, dict), label + " must be a path/hash binding")
    digest = binding.get("sha256")
    _require(isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest), label + " needs a SHA-256 digest")
    path = _path(root, binding.get("path"))
    _require(path.is_file(), label + " file is missing: " + str(binding.get("path")))
    raw = path.read_bytes()
    _require(hashlib.sha256(raw).hexdigest() == digest, label + " exact-byte SHA-256 mismatch: " + binding["path"])
    return raw


def _no_promotions(value, path="evidence", computational=False):
    if isinstance(value, dict):
        for key, child in value.items():
            if key in NO_PROMOTION_FLAGS:
                _require(child is False, path + "." + key + " cannot promote scientific or universal-proof status")
            if key == "canonical_records_changed":
                _require(child is False, path + ".canonical_records_changed must remain false")
            if key == "canonical_mutations":
                _require(isinstance(child, dict) and all(v is False for v in child.values()),
                         path + ".canonical_mutations must contain only false flags")
            if computational and key == "status":
                _require(isinstance(child, str) and child not in {"proved", "proven", "proved_under_assumptions", "empirical_proven"},
                         path + " finite checks cannot be a universal proof")
            if key == "proof_is_not_replaced_by_tests":
                _require(child is True, path + " must not replace proof by finite tests")
            _no_promotions(child, path + "." + key, computational or key in COMPUTATION_SECTIONS)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _no_promotions(child, path + "[" + str(index) + "]", computational)


def _reading(row):
    label = "Reading " + row["id"]
    _url(row.get("source_url"), label + " source_url")
    _text(row.get("locator"), label + " locator")
    _text(row.get("read_scope"), label + " read_scope")
    if "publication_type" in row:
        _text(row["publication_type"], label + " publication_type")
    _require(row.get("content_read") is True, label + " must represent content actually read; blocked access belongs separately")
    _require(type(row.get("whole_work_read")) is bool, label + " needs an explicit whole_work_read boolean")
    extent = row.get("reading_extent", "partial_work")
    _require(isinstance(extent, str) and extent in PARTIAL_EXTENTS | {"full_work"}, label + " has an unknown reading_extent")
    if row["whole_work_read"]:
        _require(extent == "full_work", label + " claims a whole work with a partial or unspecified scope")
    else:
        _require(extent != "full_work", label + " declares full_work while whole_work_read is false")


def _hypothesis(row, readings, concept_ids):
    label = "Hypothesis " + row["id"]
    for key in ("statement", "kind", "status"):
        _text(row.get(key), label + " " + key)
    for key in ("assumptions", "limitations"):
        _texts(row.get(key), label + " " + key)
    concepts = row.get("concept_ids")
    _require(isinstance(concepts, list) and all(type(i) is int and i in concept_ids for i in concepts),
             label + " refers to unknown or invalid concept IDs")
    _require(len(concepts) == len(set(concepts)), label + " repeats concept IDs")
    source_ids = _texts(row.get("source_reading_ids"), label + " source_reading_ids", allow_empty=True)
    _require(len(source_ids) == len(set(source_ids)), label + " repeats source reading IDs")
    _require(set(source_ids) <= readings.keys(), label + " refers to an unknown or blocked reading")
    if not source_ids:
        _require(row.get("source_basis") == "self_contained_derivation", label + " needs reading references or an explicit self-contained basis")
        _text(row.get("source_note"), label + " source_note")
    if row["kind"] in MATH_KINDS:
        _require(row["status"] == "proved_under_assumptions", label + " mathematical proofs require proved_under_assumptions")
        _texts(row.get("proof_steps"), label + " proof_steps")
    elif row["kind"] == "empirical_hypothesis":
        _require(row["status"] == "proposed_not_tested", label + " empirical proposals cannot be marked proved")
        _require(bool(source_ids), label + " empirical proposals require source reading references")
        for key in ("predictions", "falsifiers"):
            _texts(row.get(key), label + " " + key)
        protocol = row.get("protocol")
        _require(isinstance(protocol, dict) and bool(protocol), label + " requires a nonempty protocol object")
        observed = row.get("observed_results")
        _require(isinstance(observed, dict) and observed.get("status") == "not_run", label + " new proposed observations must be explicitly not_run")
        _require(not row.get("proof_steps"), label + " cannot present empirical proof steps as a completed proof")
        for key in ("data", "results", "observations", "outcomes"):
            _require(observed.get(key) in (None, [], {}), label + " cannot contain collected outcomes while not_run")
        for key in ("value", "estimate", "effect", "ci", "p_value", "dataset_path", "dataset_sha256"):
            _require(observed.get(key) is None, label + " cannot contain an observed estimate/dataset while not_run")
        count_keys = {"n_plants", "n_subjects", "n_participants", "n_observations", "n_samples"}
        count_keys.update(key for key in observed if key.startswith("n_observed"))
        for key in count_keys:
            if key in observed:
                _require(type(observed[key]) is int and observed[key] == 0, label + " cannot have observed samples while not_run")
    else:
        raise ValueError(label + " has unsupported kind " + row["kind"])


def validate_registry(manifest, *, repository_root=ROOT):
    """Check pinned JSON/assets and declarations; return no semantic approval."""
    root = Path(repository_root)
    _require(isinstance(manifest, dict) and manifest.get("schema") == REGISTRY_SCHEMA, "Unsupported research registry schema")
    _no_promotions(manifest, "registry")
    catalog = _json(_bound_bytes(root, manifest.get("catalog"), "Catalog"), "catalog")
    _require(isinstance(catalog, list) and bool(catalog), "Catalog must be a nonempty concept list")
    ids = [row.get("id") for row in catalog if isinstance(row, dict)]
    _require(len(ids) == len(catalog) and all(type(i) is int for i in ids) and len(ids) == len(set(ids)), "Catalog concept IDs must be unique integers")
    concept_ids = set(ids)
    files = manifest.get("evidence_files")
    _require(isinstance(files, list) and bool(files), "Registry needs evidence_files")
    seen_paths, identifiers, readings, hypotheses, extras = set(), {}, {}, [], {}
    artifacts_checked = set()
    for binding in files:
        raw = _bound_bytes(root, binding, "Research evidence")
        path = _path(root, binding["path"])
        _require(path not in seen_paths, "Duplicate evidence file: " + binding["path"])
        seen_paths.add(path)
        evidence = _json(raw, binding["path"])
        _require(isinstance(evidence, dict), "Research evidence must be an object")
        _require(isinstance(evidence.get("schema"), str) and re.fullmatch(r"keum\.research\.[a-z0-9.-]+\.v1", evidence["schema"]), "Unsupported research evidence schema")
        _no_promotions(evidence, binding["path"])
        for collection in ("readings", "hypotheses"):
            _require(isinstance(evidence.get(collection), list), binding["path"] + " requires " + collection)
        _require(evidence["readings"] or evidence["hypotheses"], "Empty research evidence document")
        for collection in ("readings", "hypotheses", "blocked_readings", "counterexamples"):
            rows = evidence.get(collection, [])
            _require(isinstance(rows, list), collection + " must be a list")
            for row in rows:
                _require(isinstance(row, dict), collection + " entries must be objects")
                identifier = _identifier(row.get("id"), collection + " id")
                _require(identifier not in identifiers, "Duplicate research ID: " + identifier)
                identifiers[identifier] = collection
                if collection == "readings":
                    _reading(row)
                    readings[identifier] = row
                elif collection == "hypotheses":
                    hypotheses.append(row)
                elif collection == "blocked_readings":
                    _url(row.get("source_url"), identifier + " source_url")
                    _text(row.get("locator"), identifier + " locator")
                    _require(row.get("content_read") is False and row.get("whole_work_read") is False,
                             identifier + " blocked reading cannot claim content or whole-work reading")
        artifacts = evidence.get("artifacts", {})
        _require(isinstance(artifacts, dict), "Evidence artifacts must be a path-to-hash mapping")
        for artifact_path, metadata in artifacts.items():
            _require(isinstance(metadata, dict), "Artifact digest metadata must be an object")
            _bound_bytes(root, {**metadata, "path": artifact_path}, "Evidence artifact")
            artifacts_checked.add(artifact_path)
        recognized = {"schema", "reviewed_on", "reviewer", "scope", "readings", "hypotheses", "blocked_readings",
                      "computational_verification", "artifacts", "canonical_mutations"}
        extras[binding["path"]] = sorted(set(evidence) - recognized)
    known_hypotheses = {h["id"] for h in hypotheses}
    dependency_graph = {}
    for row in hypotheses:
        _hypothesis(row, readings, concept_ids)
        dependencies = _texts(row.get("depends_on", []), row["id"] + " depends_on", allow_empty=True)
        _require(len(set(dependencies)) == len(dependencies) and set(dependencies) <= known_hypotheses and row["id"] not in dependencies,
                 row["id"] + " has an invalid hypothesis dependency")
        dependency_graph[row["id"]] = dependencies
    visited, visiting = set(), set()
    def visit(identifier):
        _require(identifier not in visiting, "Circular declared proof dependencies: " + identifier)
        if identifier in visited:
            return
        visiting.add(identifier)
        for dependency in dependency_graph[identifier]:
            visit(dependency)
        visiting.remove(identifier)
        visited.add(identifier)
    for identifier in dependency_graph:
        visit(identifier)
    return {
        "schema": REPORT_SCHEMA,
        "status": "valid_structure_and_bindings",
        "structural_validation_only": True,
        "semantic_proof_verified": False,
        "source_content_revalidated": False,
        "empirical_hypotheses_proven": 0,
        "canonical_promotions": 0,
        "evidence_files": len(files),
        "artifacts_checked": len(artifacts_checked),
        "readings": len(readings),
        "full_readings": sum(r["whole_work_read"] for r in readings.values()),
        "whole_works_reported_read": sum(r["whole_work_read"] for r in readings.values()),
        "full_articles_reported_read": sum(r["whole_work_read"] and r.get("publication_type") == "journal-article" for r in readings.values()),
        "full_supplementary_documents_reported_read": sum(
            r["whole_work_read"] and r.get("publication_type") == "supplementary-material"
            for r in readings.values()),
        "reading_count_unit": "Declared document or passage reading entries; supplemental PDFs are not additional independent articles",
        "partial_readings": sum(not r["whole_work_read"] for r in readings.values()),
        "hypotheses": len(hypotheses),
        "mathematical_statements_with_declared_proofs": sum(h["kind"] in MATH_KINDS for h in hypotheses),
        "empirical_proposals_not_run": sum(h["kind"] == "empirical_hypothesis" for h in hypotheses),
        "hypothesis_kinds": {kind: sum(h["kind"] == kind for h in hypotheses)
                             for kind in sorted(MATH_KINDS | {"empirical_hypothesis"})},
        "declared_status_counts": {status: sum(h["status"] == status for h in hypotheses)
                                   for status in ("proved_under_assumptions", "proposed_not_tested")},
        "reading_ids": sorted(readings),
        "hypothesis_ids": sorted(h["id"] for h in hypotheses),
        "extra_sections_not_indexed_as_proved_hypotheses": extras,
        "limitations": ["Hashes check exact files, not the truth or adequacy of their contents.",
                        "Reading counts are declared reading entries, not a deduplicated count of distinct verified works.",
                        "Proof steps and source-reading completeness are declarations requiring independent review.",
                        "Finite computation is not universal proof; proposed empirical work has no observations yet.",
                        "No canonical claim or bibliography verification flag is changed."],
    }


def build_registry(evidence_paths, *, repository_root=ROOT, catalog_path="data/catalog.json"):
    """Bind supplied reviewed files. Validation is still required before saving."""
    root = Path(repository_root)
    def binding(path):
        return {"path": path, "sha256": hashlib.sha256(_path(root, path).read_bytes()).hexdigest()}
    return {"schema": REGISTRY_SCHEMA, "scope": "Structural and exact-file validation only; no semantic proof or canonical promotion",
            "catalog": binding(catalog_path), "evidence_files": [binding(path) for path in evidence_paths]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", default=DEFAULT_INDEX)
    parser.add_argument("--refresh-index", action="store_true", help="Explicitly rebind reviewed files; never edits evidence or canonical records")
    parser.add_argument("--evidence", nargs="+", help="Evidence paths for a new index; otherwise refresh the existing path list")
    args = parser.parse_args(argv)
    try:
        index_path = _path(ROOT, args.index)
        existing = _json(index_path.read_bytes(), args.index) if index_path.exists() else None
        if args.refresh_index:
            if existing is not None:
                _require(isinstance(existing, dict) and existing.get("schema") == REGISTRY_SCHEMA,
                         "Refusing to overwrite a file that is not a research registry")
            paths = args.evidence or ([x["path"] for x in existing["evidence_files"]] if existing else None)
            _require(paths, "Creating a registry requires --evidence paths")
            manifest = build_registry(paths)
        else:
            _require(not args.evidence, "--evidence requires explicit --refresh-index")
            _require(existing is not None, "Research registry index is missing")
            manifest = existing
        report = validate_registry(manifest)
        if args.refresh_index:
            index_path.parent.mkdir(parents=True, exist_ok=True)
            index_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        report["registry_sha256"] = hashlib.sha256(index_path.read_bytes()).hexdigest()
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError) as exc:
        print(json.dumps({"schema": REPORT_SCHEMA, "status": "invalid_structure_or_binding",
                          "structural_validation_only": True, "semantic_proof_verified": False,
                          "canonical_promotions": 0, "error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
