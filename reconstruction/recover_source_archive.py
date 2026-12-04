#!/usr/bin/env python3
"""Recover the KEUM_Exact_Trace_49 archive into a private, ignored build output.

Only manifest-bound JPEG originals and matching passive contour SVGs are copied.
The supported SVG profile is deliberately narrow: title/desc, background rects,
and closed absolute M/coordinate/Z paths. Shape counts describe pixel contours;
they do not establish geometric fidelity, concept identity or expert approval.
All archive contents selected for copying are validated before any output write.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import stat
import zipfile
import xml.etree.ElementTree as ET

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
BUILD_ROOT = ROOT / "build"
DEFAULT_OUTPUT = BUILD_ROOT / "recovered-49"
DEFAULT_MANIFEST = ROOT / "reconstruction/results/manifest.json"
ARCHIVE_ROOT = "KEUM_Exact_Trace_49"
MAX_ARCHIVE_BYTES = 128 << 20
MAX_MEMBER_BYTES = 8 << 20
MAX_TOTAL_BYTES = 128 << 20
MAX_MANIFEST_BYTES = 2 << 20
MAX_MEMBERS = 256
MAX_IMAGE_PIXELS = 16_000_000
MAX_VERTICES = 1_000_000
NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
TOKEN = re.compile(r"M|Z|" + NUMBER)
REVIEW_CHECKS = ["source_provenance", "concept_mapping", "topology", "text_labels", "alignment", "geometry"]


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _json(data):
    if len(data) > MAX_MANIFEST_BYTES:
        raise ValueError("manifest exceeds byte limit")
    try:
        return json.loads(data, object_pairs_hook=_unique_pairs)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("invalid JSON manifest") from exc


def _read_bounded(path, limit):
    with Path(path).open("rb") as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ValueError("input exceeds byte limit")
    return data


def _digest(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _dimensions(value):
    return (isinstance(value, list) and len(value) == 2
            and all(type(v) is int and 0 < v <= 16384 for v in value)
            and value[0] * value[1] <= MAX_IMAGE_PIXELS)


def _source_records(data):
    document = _json(data)
    if not isinstance(document, dict) or document.get("schema") != "keum.reconstruction.v1":
        raise ValueError("unsupported source manifest schema")
    rows = document.get("records")
    if (not isinstance(rows, list) or not rows or type(document.get("count")) is not int
            or document["count"] != len(rows) or len(rows) * 2 + 1 > MAX_MEMBERS):
        raise ValueError("source manifest count mismatch or limit exceeded")
    result, filenames = {}, set()
    for row in rows:
        if not isinstance(row, dict) or type(row.get("image_id")) is not int or row["image_id"] <= 0:
            raise ValueError("invalid source image ID")
        name = row.get("source_filename")
        if (row["image_id"] in result or not isinstance(name, str)
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*\.(?:jpg|jpeg)", name, re.I)
                or name in filenames or not _digest(row.get("sha256")) or not _dimensions(row.get("original_size"))):
            raise ValueError("duplicate or invalid source ID, filename, SHA or dimensions")
        result[row["image_id"]] = row
        filenames.add(name)
    return result


def _zip_members(archive):
    infos = archive.infolist()
    if not infos or len(infos) > MAX_MEMBERS:
        raise ValueError("ZIP member count exceeds limit")
    members, names, total = {}, set(), 0
    for info in infos:
        name = info.filename
        raw_parts = name.rstrip("/").split("/")
        if (not name or name != info.orig_filename or "\\" in name or "\0" in name
                or name.startswith("/") or any(p in ("", ".", "..") or ":" in p for p in raw_parts)):
            raise ValueError("unsafe ZIP member path")
        normalized = name.rstrip("/")
        if normalized in names:
            raise ValueError("duplicate ZIP member name")
        names.add(normalized)
        kind = stat.S_IFMT(info.external_attr >> 16)
        if kind not in (0, stat.S_IFREG, stat.S_IFDIR) or (kind == stat.S_IFDIR and not info.is_dir()):
            raise ValueError("ZIP symlink or special member is forbidden")
        if info.flag_bits & 1 or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise ValueError("encrypted or unsupported ZIP member")
        if info.file_size < 0 or info.file_size > MAX_MEMBER_BYTES or (info.is_dir() and info.file_size):
            raise ValueError("ZIP member exceeds byte limit")
        total += info.file_size
        if total > MAX_TOTAL_BYTES or info.file_size > max(1, info.compress_size) * 200:
            raise ValueError("ZIP expansion exceeds limit")
        members[name] = info
    regular = {name for name, info in members.items() if not info.is_dir()}
    if any("/".join(name.split("/")[:i]) in regular for name in members for i in range(1, len(name.split("/")))):
        raise ValueError("ZIP file/directory path collision")
    return members


def _member_bytes(archive, members, name):
    info = members.get(name)
    if info is None or info.is_dir():
        raise ValueError("missing whitelisted ZIP member: " + name)
    with archive.open(info) as handle:
        data = handle.read(MAX_MEMBER_BYTES + 1)
    if len(data) != info.file_size or len(data) > MAX_MEMBER_BYTES:
        raise ValueError("ZIP member size mismatch")
    return data


def _jpeg_size(data):
    """Check JPEG frame bounds before asking the image decoder to allocate."""
    if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
        raise ValueError("source is not a complete JPEG")
    position = 2
    while position < len(data):
        if data[position] != 255:
            break
        while position < len(data) and data[position] == 255:
            position += 1
        if position >= len(data):
            break
        marker = data[position]
        position += 1
        if marker in (0xDA, 0xD9):
            break
        if marker == 1 or 0xD0 <= marker <= 0xD7:
            continue
        if position + 2 > len(data):
            break
        size = int.from_bytes(data[position:position + 2], "big")
        if size < 2 or position + size > len(data):
            break
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            if size < 8:
                break
            dimensions = [int.from_bytes(data[position + 5:position + 7], "big"),
                          int.from_bytes(data[position + 3:position + 5], "big")]
            if not _dimensions(dimensions):
                raise ValueError("JPEG dimensions exceed pixel limit")
            return dimensions
        position += size
    raise ValueError("missing or malformed JPEG frame")


def _check_source(data, row):
    if _sha(data) != row["sha256"]:
        raise ValueError("source SHA-256 disagrees with source manifest")
    if _jpeg_size(data) != row["original_size"]:
        raise ValueError("source dimensions disagree with source manifest")
    decoded = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
    if decoded is None or list(decoded.shape[1::-1]) != row["original_size"]:
        raise ValueError("source JPEG cannot be decoded at its declared dimensions")


def _path_shape(data, width, height):
    """Validate the archive's explicit closed absolute polygon-contour profile."""
    contours = vertices = point_count = 0
    opened, x, previous, end = False, None, None, 0
    bounds = [math.inf, math.inf, -math.inf, -math.inf]
    for match in TOKEN.finditer(data):
        token, gap = match.group(), data[end:match.start()]
        end = match.end()
        if token in ("M", "Z"):
            if gap.strip():
                raise ValueError("unsupported SVG path syntax")
            if token == "M":
                if opened:
                    raise ValueError("SVG contour must close before another starts")
                opened, point_count = True, 0
            else:
                if not opened or x is not None or point_count < 3:
                    raise ValueError("SVG contour requires at least three complete vertices")
                opened = False
                contours += 1
        else:
            if not opened:
                raise ValueError("SVG coordinates outside a contour")
            if x is None:
                if (previous == "M" and gap.strip()) or (previous != "M" and (not gap or not gap.isspace())):
                    raise ValueError("unsupported SVG point separator")
            elif re.fullmatch(r"\s*,\s*", gap) is None:
                raise ValueError("SVG coordinate pair needs a comma")
            number = float(token)
            limit = width if x is None else height
            if not math.isfinite(number) or not 0 <= number <= limit:
                raise ValueError("SVG coordinate outside source dimensions")
            if x is None:
                x = number
            else:
                bounds = [min(bounds[0], x), min(bounds[1], number), max(bounds[2], x), max(bounds[3], number)]
                x = None
                vertices += 1
                point_count += 1
                if vertices > MAX_VERTICES:
                    raise ValueError("SVG vertex count exceeds limit")
        previous = token
    if opened or x is not None or data[end:].strip() or not contours:
        raise ValueError("empty, open or malformed SVG contour path")
    return contours, vertices, bounds


def _svg_shape(data, size):
    try:
        text = data.decode("utf-8-sig")
        if "\0" in text:
            raise ValueError("SVG must be UTF-8 XML, not an alternate NUL-bearing encoding")
        without_declaration = re.sub(r"^\s*<\?xml\s+[^?]*\?>", "", text, count=1)
        if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b|<\?", without_declaration, re.I):
            raise ValueError("SVG entities, DTDs or processing instructions are forbidden")
        root = ET.fromstring(text)
    except (UnicodeError, ET.ParseError, RecursionError) as exc:
        raise ValueError("invalid SVG XML") from exc
    namespace = "{http://www.w3.org/2000/svg}"
    if root.tag != namespace + "svg" or set(root.attrib) != {"width", "height", "viewBox"}:
        raise ValueError("unsupported SVG root or attributes")
    try:
        width, height = float(root.attrib["width"]), float(root.attrib["height"])
        view_box = [float(v) for v in re.split(r"[\s,]+", root.attrib["viewBox"].strip())]
    except ValueError as exc:
        raise ValueError("invalid SVG dimensions") from exc
    if [width, height] != size or view_box != [0, 0, *size]:
        raise ValueError("SVG dimensions/viewBox disagree with source")
    counts, contours, vertices = Counter(), 0, 0
    bounds = [math.inf, math.inf, -math.inf, -math.inf]
    allowed = {"title": set(), "desc": set(), "rect": {"x", "y", "width", "height", "fill"},
               "path": {"d", "fill", "fill-rule"}}
    for child in root:
        tag = child.tag.removeprefix(namespace) if isinstance(child.tag, str) and child.tag.startswith(namespace) else ""
        if tag not in allowed or len(child) or not set(child.attrib).issubset(allowed[tag]):
            raise ValueError("active, external or unsupported SVG element/attribute")
        if "fill" in child.attrib and not re.fullmatch(r"(?:[A-Za-z]+|#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3})?)", child.attrib["fill"]):
            raise ValueError("SVG fill must be a static color")
        if tag == "rect":
            if (child.get("x", "0") != "0" or child.get("y", "0") != "0"
                    or child.get("width") not in ("100%", str(size[0]))
                    or child.get("height") not in ("100%", str(size[1]))):
                raise ValueError("only a source-sized SVG background rectangle is supported")
        if tag == "path":
            if child.get("fill-rule", "evenodd") not in ("evenodd", "nonzero"):
                raise ValueError("unsupported SVG fill rule")
            count, points, box = _path_shape(child.get("d", ""), width, height)
            contours += count
            vertices += points
            if vertices > MAX_VERTICES:
                raise ValueError("SVG vertex count exceeds limit")
            bounds = [min(bounds[0], box[0]), min(bounds[1], box[1]), max(bounds[2], box[2]), max(bounds[3], box[3])]
        counts[tag] += 1
    if not counts["path"]:
        raise ValueError("SVG needs contour graphics, not just a background")
    return {"width": size[0], "height": size[1], "view_box": view_box,
            "graphics_elements": {key: counts[key] for key in ("path", "rect")},
            "contours": contours, "vertices": vertices, "coordinate_bounds_px": bounds}


def _safe_output(output, inputs):
    output = Path(output).expanduser().absolute()
    build = BUILD_ROOT.absolute()
    if ".." in output.parts or output == build or not output.is_relative_to(build):
        raise ValueError("output must be a new directory strictly inside ignored build/")
    current = build
    for component in (None, *output.relative_to(build).parts):
        if component is not None:
            current /= component
        if current.is_symlink() or (current.exists() and not current.is_dir()):
            raise ValueError("output path contains a symlink or non-directory")
    if any(Path(path).resolve().is_relative_to(output.resolve()) for path in inputs):
        raise ValueError("output cannot contain an input archive or manifest")
    return output


def _matches_existing(output, files):
    actual, directories = set(), set()
    for base, children, names in os.walk(output, followlinks=False):
        for name in children + names:
            path = Path(base) / name
            if path.is_symlink():
                return False
            rel = path.relative_to(output).as_posix()
            if path.is_dir():
                directories.add(rel)
            elif path.is_file():
                actual.add(rel)
            else:
                return False
    expected_dirs = {str(Path(name).parent) for name in files if Path(name).parent != Path(".")}
    return (actual == set(files) and directories == expected_dirs
            and all(_read_bounded(output / name, max(MAX_MEMBER_BYTES, len(data))) == data for name, data in files.items()))


def _write_output(output, files):
    if output.exists():
        if not _matches_existing(output, files):
            raise ValueError("existing output is foreign, incomplete or changed; refusing overwrite")
        return "already_present"
    created_dirs, created_files = [], []
    try:
        # Exclusive mkdir and xb writes never replace a concurrently created
        # output. Audit is written last, after all validated assets and indexes.
        pending = [parent for parent in output.parents if parent.is_relative_to(BUILD_ROOT) and not parent.exists()]
        for parent in reversed(pending):
            parent.mkdir()
            created_dirs.append(parent)
        output.mkdir()
        created_dirs.append(output)
        for name, data in files.items():
            target = output / name
            if not target.parent.exists():
                target.parent.mkdir()
                created_dirs.append(target.parent)
            with target.open("xb") as handle:
                info = os.fstat(handle.fileno())
                created_files.append((target, info.st_dev, info.st_ino))
                handle.write(data)
    except BaseException:
        # Roll back only our own new inodes; never recursively delete another
        # writer's files or an existing output tree.
        for path, device, inode in reversed(created_files):
            try:
                info = path.lstat()
                if (info.st_dev, info.st_ino) == (device, inode):
                    path.unlink()
            except OSError:
                pass
        for path in reversed(created_dirs):
            try:
                path.rmdir()
            except OSError:
                pass
        raise
    return "created"


def recover_archive(archive, *, expected_sha256=None, output=DEFAULT_OUTPUT, manifest=DEFAULT_MANIFEST):
    """Return a compact audit after creating or verifying an identical output."""
    output = _safe_output(output, (archive, manifest))
    if expected_sha256 is not None and not _digest(expected_sha256):
        raise ValueError("expected archive SHA-256 must be 64 lowercase hexadecimal characters")
    raw = _read_bounded(archive, MAX_ARCHIVE_BYTES)
    archive_sha = _sha(raw)
    if expected_sha256 is not None and archive_sha != expected_sha256:
        raise ValueError("whole archive SHA-256 mismatch")
    source_manifest = _read_bounded(manifest, MAX_MANIFEST_BYTES)
    sources = _source_records(source_manifest)
    files, records, queue = {}, [], []
    with zipfile.ZipFile(io.BytesIO(raw)) as zipped:
        members = _zip_members(zipped)
        manifest_name = ARCHIVE_ROOT + "/manifest.json"
        archive_manifest = _member_bytes(zipped, members, manifest_name)
        claims = _json(archive_manifest)
        if not isinstance(claims, list) or len(claims) != len(sources):
            raise ValueError("archive manifest count differs from source manifest")
        indexed = {}
        for claim in claims:
            if (not isinstance(claim, dict) or type(claim.get("index")) is not int
                    or claim["index"] not in sources or claim["index"] in indexed):
                raise ValueError("unknown or duplicate archive image ID")
            indexed[claim["index"]] = claim
        used = {manifest_name}
        for image_id, source in sorted(sources.items()):
            claim = indexed[image_id]
            svg_name = f"svg/{image_id:02d}_{Path(source['source_filename']).stem}.svg"
            size = source["original_size"]
            if (claim.get("original") != source["source_filename"] or claim.get("svg") != svg_name
                    or type(claim.get("width")) is not int or type(claim.get("height")) is not int
                    or [claim["width"], claim["height"]] != size
                    or type(claim.get("contours")) is not int or claim["contours"] <= 0
                    or type(claim.get("vertices")) is not int or not 3 * claim["contours"] <= claim["vertices"] <= MAX_VERTICES):
                raise ValueError("archive path/dimension/shape claims disagree with source manifest or limits")
            source_name = "originals/" + source["source_filename"]
            original_member, svg_member = ARCHIVE_ROOT + "/" + source_name, ARCHIVE_ROOT + "/" + svg_name
            original = _member_bytes(zipped, members, original_member)
            model = _member_bytes(zipped, members, svg_member)
            _check_source(original, source)
            shape = _svg_shape(model, size)
            if (shape["contours"], shape["vertices"]) != (claim["contours"], claim["vertices"]):
                raise ValueError("SVG contour/vertex counts disagree with archive claims")
            files[source_name], files[svg_name] = original, model
            used.update((original_member, svg_member))
            source_binding = {"path": source_name, "archive_path": original_member,
                              "sha256": source["sha256"], "bytes": len(original), "original_size": size}
            model_binding = {"kind": "svg", "path": svg_name, "archive_path": svg_member,
                             "sha256": _sha(model), "bytes": len(model), "source_sha256": source["sha256"],
                             "representation": "automatic_pixel_contour_trace", "shape": shape}
            records.append({"image_id": image_id, "source": source_binding, "model": model_binding,
                            "status": "recovered-unreviewed", "geometry_verified": False,
                            "semantic_verified": False, "independent_expert_review_established": False})
            queue.append({"image_id": image_id, "status": "pending_manual_review",
                          "source": source_binding, "model": model_binding, "required_checks": REVIEW_CHECKS,
                          "concept_mapping_status": "unassigned_requires_manual_review"})
        ignored = sorted(name for name, info in members.items() if name not in used and not info.is_dir())
    common = {"archive_sha256": archive_sha, "source_manifest_sha256": _sha(source_manifest),
              "archive_manifest_sha256": _sha(archive_manifest), "count": len(records)}
    index = {"schema": "keum.recovered_source_index.v1", **common, "records": records,
             "scope": "Exact source-byte recovery and bounded passive contour syntax; no visual fidelity or concept mapping approval"}
    review_queue = {"schema": "keum.recovered_manual_review_queue.v1", **common, "records": queue}
    files["index.json"] = _json_bytes(index)
    files["manual_review_queue.json"] = _json_bytes(review_queue)
    duplicates = defaultdict(list)
    for record in records:
        duplicates[record["source"]["sha256"]].append(record["image_id"])
    audit = {"schema": "keum.source_archive_recovery_audit.v1", **common,
             "status": "recovered-unreviewed", "archive_bytes": len(raw), "archive_entries": len(members),
             "copied_asset_count": 2 * len(records), "source_hashes_and_dimensions_matched": len(records),
             "svg_structure_dimensions_and_shape_counts_matched": len(records),
             "ignored_members_not_copied": ignored,
             "duplicate_source_bytes_preserved": [{"sha256": sha, "image_ids": ids} for sha, ids in duplicates.items() if len(ids) > 1],
             "contours": sum(r["model"]["shape"]["contours"] for r in records),
             "vertices": sum(r["model"]["shape"]["vertices"] for r in records),
             "manual_review_queue_count": len(queue), "geometry_verified_count": 0,
             "semantic_verified_count": 0, "independent_expert_review_count": 0,
             "scientific_validation_established": False,
             "index": {"path": "index.json", "sha256": _sha(files["index.json"])},
             "manual_review_queue": {"path": "manual_review_queue.json", "sha256": _sha(files["manual_review_queue.json"])},
             "limitations": ["Contour vectors retain raster outlines, not exact author geometry.",
                             "Image slots are preserved, including duplicate bytes; no concept ID is inferred.",
                             "Source hashes establish agreement with the supplied manifest, not independent source authenticity."]}
    files["audit.json"] = _json_bytes(audit)
    # Recheck filesystem protections immediately before committing the validated plan.
    output = _safe_output(output, (archive, manifest))
    write_status = _write_output(output, files)
    return {"write_status": write_status, "expected_archive_sha256_checked": expected_sha256 is not None, **audit}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--expected-sha256")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    try:
        audit = recover_archive(args.archive, expected_sha256=args.expected_sha256, manifest=args.manifest, output=args.output)
    except (ValueError, OSError, zipfile.BadZipFile, RuntimeError, cv2.error) as exc:
        parser.error(str(exc))
    print(json.dumps(audit, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
