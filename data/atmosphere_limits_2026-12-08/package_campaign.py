"""Create a deterministic, lossless archive of an already completed campaign.

This command performs no atmospheric calculation. Run audit_campaign.py on a
fresh restoration after copying the resulting archive/manifest into the data
package and publishing the exact gallery/HTML from this campaign.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from labs.concave.advanced.coupled import source_binding
from labs.concave.advanced.server import strict_json


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def inventory(directory):
    result = {}
    for path in sorted(directory.rglob("*")):
        if path.is_symlink():
            raise ValueError("Campaign files must not be symlinks")
        if path.is_file():
            raw = path.read_bytes()
            result[path.relative_to(directory).as_posix()] = {"sha256": sha(raw), "bytes": len(raw)}
    return result


def package(campaign, output):
    campaign, output = Path(campaign).resolve(), Path(output).resolve()
    if not campaign.is_relative_to(ROOT / "build") or not campaign.is_dir():
        raise ValueError("Expected a completed campaign inside build/")
    if output.exists() or not output.is_relative_to(ROOT / "build") or output.is_relative_to(campaign):
        raise ValueError("Choose a new, separate output directory inside build/")
    plan = strict_json((campaign / "plan.json").read_bytes())
    complete = strict_json((campaign / "completion.json").read_bytes())
    binding = source_binding()
    if (complete["status"] != "completed" or complete["tasks_completed"] != len(plan["tasks"])
            or complete["plan_sha256"] != plan["plan_sha256"] or plan["source_binding"] != binding):
        raise ValueError("Campaign is incomplete or bound to other sources")
    files = inventory(campaign)
    output.mkdir(parents=True)
    archive = output / "campaign.zip"
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name, metadata in files.items():
            raw = (campaign / name).read_bytes()
            if sha(raw) != metadata["sha256"]:
                raise ValueError("Input changed while packaging: " + name)
            member = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            member.compress_type = zipfile.ZIP_DEFLATED
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            z.writestr(member, raw, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(archive) as z:
        if z.testzip() is not None or set(z.namelist()) != set(files):
            raise ValueError("Archive integrity check failed")
        for name, metadata in files.items():
            raw = z.read(name)
            if len(raw) != metadata["bytes"] or sha(raw) != metadata["sha256"]:
                raise ValueError("Restored member differs: " + name)
    if inventory(campaign) != files or source_binding() != binding:
        raise ValueError("Inputs changed during archive verification")
    manifest = {
        "schema": "keum.atmosphere-campaign-archive.v1",
        "plan_sha256": plan["plan_sha256"], "source_binding_sha256": binding["sha256"],
        "completed_tasks": complete["tasks_completed"], "aliases": len(plan["aliases"]),
        "archive": {"path": archive.name, "bytes": archive.stat().st_size, "sha256": sha(archive.read_bytes())},
        "files": files,
        "producer": {"script_sha256": sha(Path(__file__).read_bytes()), "zlib_version": zlib.ZLIB_VERSION,
                     "member_timestamp_policy": "Fixed 1980-01-01 ZIP metadata for deterministic packaging; actual execution times remain inside the archived JSON/JSONL"},
        "verification": {"zip_crc": True, "all_members_byte_identical": True,
                         "campaign_unchanged_during_packaging": True},
        "scientific_scope": "Lossless evidence packaging only; scientific acceptance is recorded separately in the unchanged reports",
    }
    (output / "campaign-manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False)+"\n")
    reports = output / "reports"
    reports.mkdir()
    names = ("plan.json", "completion.json", "clear-height-convergence.json", "overcast-height-convergence.json",
             "screen-comparison.json", "monte-carlo-comparison.json", "viewer-manifest.json", "attempt-001.json")
    for name in names:
        if (campaign / name).is_file():
            shutil.copyfile(campaign / name, reports / name)
    for case in plan["study_plans"]:
        target = reports / (case + "-study")
        target.mkdir()
        for name in ("plan.json", "report.json"):
            shutil.copyfile(campaign / "studies" / case / name, target / name)
    return {"archive": manifest["archive"], "files": len(files), "tasks": complete["tasks_completed"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(package(args.campaign, args.output), indent=2))
