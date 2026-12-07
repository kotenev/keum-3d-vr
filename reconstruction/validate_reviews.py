#!/usr/bin/env python3
"""Validate scoped manual geometry declarations against exact source/model bytes.

A successful v2 record establishes a complete, internally consistent declaration,
not the reviewer's identity, independent expertise or scientific truth. Historical
v1 drafts remain readable; their weak `verified` flag is never promoted silently.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path
import xml.etree.ElementTree as ET

try:
    from .alignment import replay_alignment, transform_point, validate_calibration_draft
except ImportError:
    from alignment import replay_alignment, transform_point, validate_calibration_draft

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "reconstruction/results/corpus_59.json"
LINKS = ROOT / "reconstruction/results/concept_image_links_581.json"
CHECKS = ("source_provenance", "concept_mapping", "topology", "text_labels", "alignment", "geometry")
MODEL_KINDS = {"svg", "candidates_json", "model_json"}


def rmse(a, b):
    return math.sqrt(sum((x[0] - y[0]) ** 2 + (x[1] - y[1]) ** 2 for x, y in zip(a, b)) / len(a))


def chamfer(a, b):
    def distance(x, y):
        return (x[0] - y[0]) ** 2 + (x[1] - y[1]) ** 2
    return (sum(min(distance(x, y) for y in b) for x in a) / len(a)
            + sum(min(distance(x, y) for x in a) for y in b) / len(b))


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _digest(value):
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _index(document, key, label):
    if not isinstance(document, dict) or not isinstance(document.get("records"), list):
        raise ValueError(f"invalid {label} records")
    result = {}
    for row in document["records"]:
        if not isinstance(row, dict) or type(row.get(key)) is not int or row[key] <= 0 or row[key] in result:
            raise ValueError(f"invalid or duplicate {label} ID")
        result[row[key]] = row
    return result


def _review_time(value, now):
    if not _text(value):
        raise ValueError("reviewed_at is required for a completed review")
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("reviewed_at must be an ISO timestamp") from exc
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("reviewed_at needs an explicit timezone")
    if stamp > now:
        raise ValueError("reviewed_at cannot be in the future")


def _file_hash(artifact, root, label, required):
    if artifact is None:
        if required:
            raise ValueError(f"{label} artifact binding is required")
        return False
    if not isinstance(artifact, dict) or not _digest(artifact.get("sha256")) or not _text(artifact.get("path")):
        raise ValueError(f"{label} requires a relative path and lowercase SHA-256")
    relpath = Path(artifact["path"])
    if relpath.is_absolute() or ".." in relpath.parts:
        raise ValueError(f"{label} path must stay inside its data root")
    if root is None:
        if required:
            raise ValueError(f"{label} bytes are required; supply its data root")
        return False
    base = Path(root).resolve()
    path = (base / relpath).resolve()
    try:
        path.relative_to(base)
    except ValueError as exc:
        raise ValueError(f"{label} path escapes its data root") from exc
    if not path.is_file():
        if required:
            raise ValueError(f"{label} artifact is missing: {relpath}")
        return False
    hasher = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            size += len(chunk)
            hasher.update(chunk)
    if not size or hasher.hexdigest() != artifact["sha256"]:
        raise ValueError(f"{label} bytes do not match the reviewed SHA-256")
    return True


def _model_content(binding, root, source, concept_id):
    """Check representation and embedded identity without inferring visual fit."""
    path = (Path(root).resolve() / binding["path"]).resolve()
    if binding["kind"] == "svg":
        try:
            element = ET.parse(path).getroot()
        except (ET.ParseError, OSError) as exc:
            raise ValueError("model artifact is not a readable SVG") from exc
        if element.tag not in ("svg", "{http://www.w3.org/2000/svg}svg"):
            raise ValueError("model artifact is not an SVG root element")
        graphics = {"path", "line", "polyline", "polygon", "circle", "ellipse", "rect", "use"}
        if not any(node.tag.rsplit("}", 1)[-1] in graphics for node in element.iter() if isinstance(node.tag, str)):
            raise ValueError("SVG model contains no graphics elements")
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeError, OSError) as exc:
        raise ValueError("model artifact is not readable JSON") from exc
    if not isinstance(data, dict) or not data:
        raise ValueError("JSON model needs a nonempty object")
    schema = data.get("schema")
    if schema not in ("keum.reconstruction.v1", "keum.graph.v1", "keum.concept.v1"):
        raise ValueError("JSON model has an unsupported geometry schema")
    is_candidate = schema == "keum.reconstruction.v1"
    if binding["kind"] == "candidates_json" and not is_candidate:
        raise ValueError("candidates_json needs the KEUM reconstruction schema")
    if is_candidate:
        # image_id in extraction output can be local to a subset run; exact
        # source bytes, rather than that ordinal, establish source identity.
        if data.get("sha256") != source["sha256"] or data.get("original_size") != source["original_size"]:
            raise ValueError("candidate metadata belongs to different source bytes or dimensions")
        geometry = data.get("geometry")
        if (not isinstance(geometry, dict) or any(not isinstance(geometry.get(key), list) for key in ("lines", "circles", "polygons"))
                or not any(geometry[key] for key in ("lines", "circles", "polygons"))):
            raise ValueError("candidate model requires nonempty primitive geometry")
        for line in geometry["lines"]:
            if not isinstance(line, dict) or not isinstance(line.get("xyxy"), list) or len(line["xyxy"]) != 4 or not all(_number(v) for v in line["xyxy"]):
                raise ValueError("candidate line has invalid coordinates")
        for circle in geometry["circles"]:
            if not isinstance(circle, dict) or not all(_number(circle.get(key)) for key in ("cx", "cy", "r")) or circle["r"] <= 0:
                raise ValueError("candidate circle has invalid coordinates")
        for polygon in geometry["polygons"]:
            vertices = polygon.get("vertices") if isinstance(polygon, dict) else None
            if (not isinstance(vertices, list) or len(vertices) < 3
                    or any(not isinstance(p, list) or len(p) != 2 or not all(_number(v) for v in p) for p in vertices)):
                raise ValueError("candidate polygon has invalid coordinates")
    if data.get("schema") == "keum.graph.v1":
        metadata = data.get("metadata")
        if not isinstance(metadata, dict) or type(metadata.get("entity_id")) is not int or metadata["entity_id"] != concept_id:
            raise ValueError("graph model metadata belongs to another concept")
    if data.get("schema") == "keum.concept.v1" and (type(data.get("id")) is not int or data["id"] != concept_id):
        raise ValueError("concept model metadata belongs to another concept")
    if not is_candidate:
        nodes, edges = data.get("nodes"), data.get("edges")
        if not isinstance(nodes, list) or not nodes or not isinstance(edges, list):
            raise ValueError("graph/concept model requires nonempty node geometry and an edge list")
        ids = set()
        for node in nodes:
            if not isinstance(node, dict) or not _text(node.get("id")) or node["id"] in ids:
                raise ValueError("model node IDs must be unique nonempty strings")
            position = node.get("position")
            if not isinstance(position, list) or len(position) != 3 or not all(_number(v) for v in position):
                raise ValueError("model node has invalid finite 3D coordinates")
            ids.add(node["id"])
        for edge in edges:
            if (not isinstance(edge, dict) or not _text(edge.get("source")) or not _text(edge.get("target"))
                    or edge["source"] not in ids or edge["target"] not in ids):
                raise ValueError("model edge refers to a missing node")


def _scope(record, size, required):
    scope = record.get("scope")
    if scope is None and not required:
        return None, [0, 0, size[0], size[1]]
    if not isinstance(scope, dict) or scope.get("kind") not in ("full_image", "region"):
        raise ValueError("v2 review needs a full_image or region scope")
    if scope["kind"] == "full_image":
        if "bounds" in scope:
            raise ValueError("full_image scope cannot carry partial region bounds")
        return scope, [0, 0, size[0], size[1]]
    bounds = scope.get("bounds")
    if (not isinstance(bounds, list) or len(bounds) != 4 or not all(_number(v) for v in bounds)
            or not 0 <= bounds[0] < bounds[2] <= size[0]
            or not 0 <= bounds[1] < bounds[3] <= size[1]):
        raise ValueError("scope bounds must be [left, top, right, bottom] in source pixels")
    return scope, bounds


def verify(record, manifest, links, *, source_root=None, model_root=None, now=None):
    """Check one annotation; bytes are mandatory for v2 `verified` declarations.

    IDs are looked up in supplied records, including sparse IDs; no fixed 412/581
    upper bound substitutes for actual membership. A concept/image mapping may be
    new, but a completed review must explicitly justify it in concept_mapping.
    """
    if not isinstance(record, dict) or record.get("schema") not in ("keum.manual-review.v1", "keum.manual-review.v2"):
        raise ValueError("unknown review schema")
    legacy = record["schema"].endswith(".v1")
    if legacy and ("alignment" in record or "alignment_draft" in record):
        raise ValueError("structured alignment requires a v2 review")
    image_id, concept_id = record.get("image_id"), record.get("concept_id")
    if type(image_id) is not int or image_id <= 0:
        raise ValueError("invalid image id")
    if type(concept_id) is not int or concept_id <= 0:
        raise ValueError("invalid concept id")
    images = _index(manifest, "image_id", "image")
    concepts = _index(links, "concept_id", "concept")
    if image_id not in images or concept_id not in concepts:
        raise ValueError("missing source or concept entry")
    source = images[image_id]
    size = source.get("original_size")
    if (not isinstance(size, list) or len(size) != 2 or any(type(v) is not int or v <= 0 for v in size)
            or not _digest(source.get("sha256"))):
        raise ValueError("source manifest needs dimensions and an exact SHA-256")
    declared_size = record.get("image_size")
    if (not isinstance(declared_size, list) or len(declared_size) != 2
            or any(type(v) is not int for v in declared_size) or declared_size != size):
        raise ValueError("source image dimensions mismatch")
    status = record.get("status", "draft")
    if status not in ("draft", "reviewed", "verified"):
        raise ValueError("invalid status")
    complete = status == "verified"
    if "alignment_draft" in record:
        if status != "draft" or "alignment" in record:
            raise ValueError("unfinished calibration is allowed only in a draft without a fitted alignment")
        validate_calibration_draft(record["alignment_draft"], image_size=size)
    if legacy and complete:
        raise ValueError("legacy v1 verified lacks source/model evidence; re-review and export v2")
    if not legacy and record.get("coordinate_system") != "source-image-pixels":
        raise ValueError("v2 coordinates must use source-image-pixels")
    points = record.get("points", {})
    if not isinstance(points, dict):
        raise ValueError("points must contain reference/model lists")
    a, b = points.get("reference", []), points.get("model", [])
    if not isinstance(a, list) or not isinstance(b, list):
        raise ValueError("points must contain reference/model lists")
    scope, bounds = _scope(record, size, required=complete) if not legacy else (None, [0, 0, *size])
    has_alignment = "alignment" in record
    alignment_result = (replay_alignment(record["alignment"], points, image_size=size)
                        if has_alignment else None)
    measured_b = ([transform_point(alignment_result["matrix"], point) for point in b]
                  if has_alignment else b)
    for point in a + b:
        if not isinstance(point, list) or len(point) != 2 or not all(_number(v) for v in point):
            raise ValueError("invalid point")
        if not 0 <= point[0] <= size[0] or not 0 <= point[1] <= size[1]:
            raise ValueError("point outside image")
        if not has_alignment and (not bounds[0] <= point[0] <= bounds[2] or not bounds[1] <= point[1] <= bounds[3]):
            raise ValueError("point outside declared review scope")
    if has_alignment:
        # A fitted model point is recorded in its original source-sized frame;
        # review scope applies to the actual transformed comparison. Tiny
        # arithmetic boundary tolerance is not subtracted from residual errors.
        tolerance = 1e-8 * max(size)
        for point in a + measured_b:
            if (not all(_number(v) for v in point)
                    or not bounds[0] - tolerance <= point[0] <= bounds[2] + tolerance
                    or not bounds[1] - tolerance <= point[1] <= bounds[3] + tolerance):
                raise ValueError("transformed validation point outside declared review scope")
    source_checked = model_checked = False
    if not legacy:
        source_binding = record.get("source")
        if source_binding is not None and (not isinstance(source_binding, dict)
                or source_binding.get("sha256") != source["sha256"]):
            raise ValueError("source binding disagrees with the source manifest")
        source_checked = _file_hash(source_binding, source_root, "source", complete)
        model_binding = record.get("model")
        if model_binding is not None and (not isinstance(model_binding, dict)
                or model_binding.get("kind") not in MODEL_KINDS):
            raise ValueError("model kind must be svg, candidates_json or model_json")
        model_checked = _file_hash(model_binding, model_root if model_root is not None else source_root, "model", complete)
        if model_checked:
            _model_content(model_binding, model_root if model_root is not None else source_root, source, concept_id)
        if status in ("reviewed", "verified"):
            if not _text(record.get("reviewer")) or not _text(record.get("notes")):
                raise ValueError("completed review needs reviewer and justification")
            _review_time(record.get("reviewed_at"), now or datetime.now(timezone.utc))
    error = rmse(a, measured_b) if a and len(a) == len(b) else None
    max_error = max(math.dist(x, y) for x, y in zip(a, measured_b)) if a and len(a) == len(b) else None
    if complete:
        if len(a) < 3 or len(a) != len(b):
            raise ValueError("verified requires at least three matched control point pairs")
        if len({tuple(p) for p in a}) != len(a) or len({tuple(p) for p in b}) != len(b):
            raise ValueError("verified control points must be distinct; duplicates are not independent checks")
        if record.get("point_usage") != "validation_only" or not _text(record.get("alignment_method")):
            raise ValueError("verified requires held-out validation points and an explicit alignment method")
        checks = record.get("checks")
        if not isinstance(checks, dict) or set(checks) != set(CHECKS):
            raise ValueError("verified requires all scoped review checks")
        for key in CHECKS:
            check = checks[key]
            allowed = ("passed", "not_applicable") if key == "text_labels" else ("passed",)
            if (not isinstance(check, dict) or check.get("status") not in allowed
                    or not _text(check.get("notes"))):
                raise ValueError(f"review check {key} needs a supported decision and explanation")
        acceptance = record.get("acceptance")
        if (not isinstance(acceptance, dict) or not _text(acceptance.get("basis"))
                or any(not _number(acceptance.get(key)) or acceptance[key] < 0 for key in ("rmse_px", "max_error_px"))):
            raise ValueError("verified needs explicit finite nonnegative error limits and their basis")
        if error > acceptance["rmse_px"] or max_error > acceptance["max_error_px"]:
            raise ValueError("measured geometric error exceeds declared acceptance limits")
    return {
        "schema": "keum.review-result.v2", "image_id": image_id, "concept_id": concept_id,
        "status": status, "source_sha256": source["sha256"],
        "model_sha256": (record.get("model") or {}).get("sha256") if not legacy else None,
        "source_bytes_verified": source_checked, "model_bytes_verified": model_checked,
        "catalog_link_status": concepts[concept_id].get("link_status", "unknown"),
        "point_count": len(a), "rmse_px": round(error, 4) if error is not None else None,
        "max_error_px": round(max_error, 4) if max_error is not None else None,
        "chamfer_px2": round(chamfer(a, measured_b), 4) if a and b else None,
        "alignment_replay": alignment_result,
        "calibration_draft_present": "alignment_draft" in record,
        "verification_scope": scope, "geometry_verified": complete,
        "manual_declaration_accepted": complete,
        "independent_expert_review_established": False, "scientific_claim_verified": False,
        "legacy_record": legacy,
        "warning": "Scoped manual declaration and byte integrity only. Metrics do not establish full-image fidelity, review independence or scientific truth."
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review", nargs="+", help="manual review JSON files")
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--links", type=Path, default=LINKS)
    parser.add_argument("--source-root", type=Path, default=ROOT)
    parser.add_argument("--model-root", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=Path("build/review_results.json"))
    args = parser.parse_args()
    try:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        links = json.loads(args.links.read_text(encoding="utf-8"))
        results = [verify(json.loads(Path(file).read_text(encoding="utf-8")), manifest, links,
                          source_root=args.source_root, model_root=args.model_root) for file in args.review]
        if args.output.resolve() in {Path(file).resolve() for file in args.review} | {args.manifest.resolve(), args.links.resolve()}:
            raise ValueError("output cannot replace an input")
        content = json.dumps({"schema": "keum.review-batch.v2", "results": results}, indent=2, ensure_ascii=False) + "\n"
        args.output.parent.mkdir(parents=True, exist_ok=True)
        if args.output.exists():
            if args.output.read_text(encoding="utf-8") != content:
                raise ValueError("output already exists with different content; choose a new result path")
        else:
            with args.output.open("x", encoding="utf-8") as handle:
                handle.write(content)
    except (ValueError, OSError) as exc:
        parser.exit(2, f"review validation blocked: {exc}\n")
    print(f"checked {len(results)} review records; accepted declarations: {sum(r['manual_declaration_accepted'] for r in results)}")


if __name__ == "__main__":
    main()
