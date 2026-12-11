"""Lossless, bounded-size publication and atomic restoration of evidence files.

Split files without changing or deleting their original bytes. Every part and
the concatenation carry byte counts and SHA-256. Restore validates all parts
before publishing a destination and refuses differing existing files, unsafe
names, duplicate JSON keys, and symlinks. No solver or archive extraction runs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile


SCHEMA = "keum.large-evidence-parts.v1"
DEFAULT_PART_BYTES = 8_000_000
MAXIMUM_PART_BYTES = 8_388_608


def fail_unless(condition, message):
    if not condition:
        raise ValueError(message)


def safe_filesystem_path(path, *, existing=False):
    path = Path(path).absolute()
    fail_unless(not any(p.is_symlink() for p in (path, *path.parents)), "Evidence symlink rejected")
    fail_unless(not path.exists() or path.is_file(), "Evidence path is not a regular file")
    if existing:
        fail_unless(path.is_file(), "Evidence file is missing")
    return path


def filename(value):
    fail_unless(isinstance(value, str) and value not in ("", ".", "..")
                and "/" not in value and "\\" not in value and ":" not in value
                and Path(value).name == value, "Unsafe evidence filename")
    return value


def sha256_file(path):
    with safe_filesystem_path(path, existing=True).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checked_json(raw):
    def pairs(items):
        out = {}
        for key, value in items:
            fail_unless(key not in out, "Duplicate JSON key")
            out[key] = value
        return out
    def reject(value):
        raise ValueError("Nonfinite JSON value: " + value)
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=reject)


def preserve_bytes(path, raw):
    path = safe_filesystem_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        fail_unless(path.read_bytes() == raw, "Refusing to overwrite differing evidence")
    else:
        with path.open("xb") as stream:
            stream.write(raw)


def split_file(source, manifest_path, part_bytes=DEFAULT_PART_BYTES):
    source = safe_filesystem_path(source, existing=True)
    manifest_path = safe_filesystem_path(manifest_path)
    fail_unless(type(part_bytes) is int and 1 <= part_bytes <= MAXIMUM_PART_BYTES,
                "part_bytes must be an integer in [1,8388608]")
    fail_unless(source != manifest_path, "Manifest cannot replace its source")
    filename(source.name)
    parts, total, digest = [], 0, hashlib.sha256()
    original_size = source.stat().st_size
    fail_unless(original_size > 0, "Cannot split empty evidence")
    with source.open("rb") as stream:
        while raw := stream.read(part_bytes):
            name = source.name + ".part" + str(len(parts) + 1).zfill(3)
            fail_unless(manifest_path.parent / name != manifest_path, "Manifest collides with part name")
            preserve_bytes(manifest_path.parent / name, raw)
            parts.append({"path": name, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
            digest.update(raw)
            total += len(raw)
    fail_unless(total == original_size and source.stat().st_size == original_size
                and sha256_file(source) == digest.hexdigest(), "Source changed while splitting")
    manifest = {"schema": SCHEMA, "archive": {"path": source.name, "bytes": total, "sha256": digest.hexdigest()},
                "parts": parts, "maximum_part_bytes": part_bytes,
                "splitter_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                "original_bytes_changed": False,
                "restore": "Concatenate listed verified parts in order; publish only after whole-file SHA-256 matches"}
    preserve_bytes(manifest_path, (json.dumps(manifest, indent=2, allow_nan=False) + "\n").encode())
    verify_parts(manifest_path)
    return manifest


def read_manifest(path):
    path = safe_filesystem_path(path, existing=True)
    manifest = checked_json(path.read_bytes())
    fail_unless(manifest.get("schema") == SCHEMA, "Unknown evidence-parts schema")
    fail_unless(manifest.get("original_bytes_changed") is False, "Parts must preserve original bytes")
    maximum = manifest["maximum_part_bytes"]
    fail_unless(type(maximum) is int and 1 <= maximum <= MAXIMUM_PART_BYTES, "Invalid part-size bound")
    archive = manifest["archive"]
    filename(archive["path"])
    fail_unless(type(archive["bytes"]) is int and archive["bytes"] > 0, "Invalid archive size")
    fail_unless(isinstance(archive["sha256"], str) and re.fullmatch("[0-9a-f]{64}", archive["sha256"]), "Invalid archive checksum")
    parts = manifest["parts"]
    fail_unless(isinstance(parts, list) and parts, "Missing evidence parts")
    fail_unless(len(parts) == (archive["bytes"] + maximum - 1) // maximum, "Unexpected number of parts")
    for index, part in enumerate(parts, 1):
        filename(part["path"])
        expected = archive["path"] + ".part" + str(index).zfill(3)
        fail_unless(part["path"] == expected, "Changed, duplicated or reordered part names")
        expected_size = min(maximum, archive["bytes"] - (index - 1) * maximum)
        fail_unless(type(part["bytes"]) is int and part["bytes"] == expected_size, "Invalid part byte count")
        fail_unless(isinstance(part["sha256"], str) and re.fullmatch("[0-9a-f]{64}", part["sha256"]), "Invalid part checksum")
    return path, manifest


def verify_parts(manifest_path, output=None):
    manifest_path, manifest = read_manifest(manifest_path)
    destination = None if output is None else safe_filesystem_path(output)
    if destination is not None:
        fail_unless(destination != manifest_path, "Destination collides with manifest")
        fail_unless(destination not in [manifest_path.parent / part["path"] for part in manifest["parts"]],
                    "Destination collides with a part")
        destination.parent.mkdir(parents=True, exist_ok=True)
    # Staging is on the destination filesystem, so an exclusive hard link can
    # publish validated bytes atomically without replacing a concurrent file.
    temporary_path = None
    if destination is not None:
        handle = tempfile.NamedTemporaryFile(prefix=".keum-evidence-", dir=destination.parent, delete=False)
        temporary_path = Path(handle.name)
    else:
        handle = tempfile.TemporaryFile()
    try:
        whole, total = hashlib.sha256(), 0
        with handle as staging:
            for part in manifest["parts"]:
                source = safe_filesystem_path(manifest_path.parent / part["path"], existing=True)
                digest, count = hashlib.sha256(), 0
                with source.open("rb") as stream:
                    while raw := stream.read(1_048_576):
                        digest.update(raw)
                        whole.update(raw)
                        staging.write(raw)
                        count += len(raw)
                fail_unless(count == part["bytes"] and digest.hexdigest() == part["sha256"], "Part hash or size mismatch")
                total += count
            archive = manifest["archive"]
            fail_unless(total == archive["bytes"] and whole.hexdigest() == archive["sha256"], "Whole-file hash or size mismatch")
            if destination is not None:
                staging.flush()
                os.fsync(staging.fileno())
        if destination is not None:
            if not destination.exists():
                try:
                    os.link(temporary_path, destination)
                except FileExistsError:
                    pass
            safe_filesystem_path(destination, existing=True)
            fail_unless(destination.stat().st_size == archive["bytes"] and sha256_file(destination) == archive["sha256"],
                        "Existing destination differs; preserved without overwrite")
        return {"verified": True, "archive": manifest["archive"], "parts_verified": len(manifest["parts"]),
                "bytes_changed": False, "output": None if destination is None else str(destination)}
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    split = commands.add_parser("split")
    split.add_argument("--source", required=True, type=Path)
    split.add_argument("--manifest", required=True, type=Path)
    split.add_argument("--part-bytes", type=int, default=DEFAULT_PART_BYTES)
    for name in ("verify", "restore"):
        sub = commands.add_parser(name)
        sub.add_argument("--manifest", required=True, type=Path)
        if name == "restore":
            sub.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.command == "split":
        value = split_file(args.source, args.manifest, args.part_bytes)
        result = {"archive": value["archive"], "parts_written": len(value["parts"])}
    else:
        result = verify_parts(args.manifest, args.output if args.command == "restore" else None)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
