"""Restore the three byte-identical PR11 ZIPs into a new build directory.

Only Python's standard library is required. Containers are checked before use;
restored size, SHA-256 and every ZIP member CRC are checked without extraction.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import lzma
from pathlib import Path
import re
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE_HEAD = "b8234a9a9bb6e467ebdedf3ec10027947ec8ec6e"
ORIGINALS = {
    "atmosphere-browser": (13101888, "17c0c9c83feb3ccb251f7186dea29739f326a8b2f6f127e6160c16660c330194"),
    "offline": (13783759, "0be5a7a0c896f106efd4888dcb94b3df0fc1c6db4483a0e059ddb696d62387f5"),
    "integration": (1742889, "d971d39be8c8da728b5bb13e12c5c2fa8f304be62edec34e91c6146df0915320"),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    result = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def storage():
    descriptor = json.loads((HERE / "storage-manifest.json").read_bytes())
    require(descriptor.get("schema") == "keum.original-artifact-storage.v1"
            and descriptor.get("source_head_sha") == SOURCE_HEAD, "Unknown storage scope")
    records = descriptor.get("artifacts")
    require(isinstance(records, list) and len(records) == 3
            and {r.get("name") for r in records} == set(ORIGINALS), "Exactly three PR11 artifacts are required")
    for record in records:
        name = record["name"]
        original = record["original_zip"]
        require((original["bytes"], original["sha256"]) == ORIGINALS[name], "Original PR11 identity changed")
        require(record["restored_file_name"] == name + ".zip", "Unexpected restored filename")
        format = record["storage_format"]
        require(format in {"xz", "zip", "concatenated_parts"}, "Unknown storage format")
        containers = record["containers"]
        require(isinstance(containers, list) and len(containers) == (2 if format == "concatenated_parts" else 1),
                "Unexpected storage container count")
        for container in containers:
            relative = Path(container["path"])
            require(not relative.is_absolute() and ".." not in relative.parts,
                    "Container paths must stay inside this archive")
            path = (HERE / relative).resolve()
            require(path.is_relative_to(HERE) and path.is_file(), "Missing or external storage container")
            require(type(container["bytes"]) is int and 0 < container["bytes"] <= 8 * 1024 * 1024,
                    "Container exceeds the documented eight-MiB bound")
            require(re.fullmatch(r"[0-9a-f]{64}", container["sha256"]) is not None, "Invalid container hash")
            require(path.stat().st_size == container["bytes"] and sha(path) == container["sha256"],
                    "Container bytes differ: " + container["path"])
    return records


def restore(record, output):
    expected_size, expected_hash = ORIGINALS[record["name"]]
    target = output / record["restored_file_name"]
    temporary = target.with_suffix(".zip.partial")
    digest, size = hashlib.sha256(), 0
    opener = lzma.open if record["storage_format"] == "xz" else open
    with temporary.open("xb") as destination:
        for container in record["containers"]:
            with opener(HERE / container["path"], "rb") as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    size += len(chunk)
                    require(size <= expected_size, "Restored data exceed the original ZIP size")
                    destination.write(chunk)
                    digest.update(chunk)
    require(size == expected_size and digest.hexdigest() == expected_hash,
            "Restored ZIP differs from the original PR11 artifact")
    with zipfile.ZipFile(temporary) as archive:
        bad_member = archive.testzip()
        require(bad_member is None, "ZIP CRC failed: " + str(bad_member))
        count = len(archive.infolist())
    require(not target.exists(), "Never overwrite an existing restored ZIP")
    temporary.rename(target)
    return {"name": record["name"], "path": target.name, "bytes": size,
            "sha256": digest.hexdigest(), "member_count": count, "zip_crc_valid": True,
            "storage_format": record["storage_format"],
            "containers": [value["path"] for value in record["containers"]]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build/pr11-restored-artifacts")
    args = parser.parse_args(argv)
    output = args.output.resolve()
    require(output.is_relative_to(ROOT / "build") and not output.exists(),
            "Choose a new output directory under build/; existing evidence is preserved")
    records = storage()
    output.mkdir(parents=True)
    report = {"schema": "keum.original-artifact-restoration.v1", "status": "running",
              "source_head_sha": SOURCE_HEAD, "observed_at_utc": datetime.now(timezone.utc).isoformat(),
              "storage_manifest_sha256": sha(HERE / "storage-manifest.json"),
              "restore_script_sha256": sha(__file__), "artifacts": [],
              "archive_members_extracted": False, "new_model_inference": False}
    try:
        for record in records:
            report["artifacts"].append(restore(record, output))
        report["status"] = "verified"
    except Exception as error:
        report.update(status="failed", error={"type": type(error).__name__, "message": str(error)})
        raise
    finally:
        (output / "restoration-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
