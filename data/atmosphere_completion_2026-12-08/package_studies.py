#!/usr/bin/env python3
"""Verify completed studies through their real resume path and package full evidence.

Run from the repository root. No solver or study input is patched or mocked.
Checkpoints stay in ZIP archives; only the small plan/report are duplicated for
review. ZIP metadata is fixed for reproducible bytes, not presented as file time.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import io
import json
import lzma
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
import zlib


ROOT = Path(__file__).resolve().parents[2]
EXPECTED_BINDING = "69d4d0721b4c16ab76c6c8f83c5ee4110c6a96cf8e93b15caedef873995a0408"
EXPECTED_PLANS = {
    "clear": "e1e5bc63e48214687361d05ad8966eb8038f6361e349d210f4603af2c7645976",
    "overcast": "73f4c8677921dda1b11754575aed3592cf50e5227c5bf6ed0de5ccb3878fb974",
}
VARIANTS = {"baseline", "time_step_half", "spectral_step_half", "angular_double", "vertical_double"}
MAX_FILE_BYTES = 10 * 1024 * 1024
PART_BYTES = 8 * 1024 * 1024
THREAD_ENV = {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical_sha256(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def read_json(path):
    return json.loads(path.read_bytes())


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def snapshot(folder):
    result = {}
    for path in sorted(folder.iterdir()):
        require(path.is_file() and not path.is_symlink(), "Study input must contain regular files only: " + str(path))
        raw = path.read_bytes()
        result[path.name] = {"sha256": sha256(raw), "bytes": len(raw), "mtime_ns": path.stat().st_mtime_ns}
    return result


def source_binding_from_disk():
    # Use the same public function as the real CLI; importing it does not solve.
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from labs.concave.advanced.coupled import source_binding
    return source_binding()


def json_sequence(raw):
    text = raw.decode("utf-8")
    values, decoder = [], json.JSONDecoder()
    while text.strip():
        text = text.lstrip()
        value, end = decoder.raw_decode(text)
        values.append(value)
        text = text[end:]
    return values


def verify_completed_resume(input_root, case):
    folder = input_root / case
    plan, report = read_json(folder / "plan.json"), read_json(folder / "report.json")
    require(plan["plan_sha256"] == EXPECTED_PLANS[case], case + ": wrong prespecified plan")
    require(plan["plan_sha256"] == canonical_sha256({k: v for k, v in plan.items() if k != "plan_sha256"}), case + ": plan hash mismatch")
    require(plan["source_binding"]["sha256"] == EXPECTED_BINDING, case + ": unexpected binding")
    require(plan["parameters"]["case"] == case and set(plan["variants"]) == VARIANTS, case + ": unexpected variants")
    require(report["status"] == "completed" and set(report["runs"]) == VARIANTS, case + ": incomplete report")
    binding_before = source_binding_from_disk()
    require(binding_before == plan["source_binding"], case + ": current sources differ from the frozen plan")
    before = snapshot(folder)
    required = {"plan.json", "report.json", *(name + ".json" for name in VARIANTS)}
    require(required <= set(before), case + ": missing completed checkpoints")
    command = [sys.executable, "-m", "labs.concave.advanced.study", "run", "--plan", str(folder / "plan.json"),
               "--output", str(folder), "--workers", "2", "--resume"]
    began_at = datetime.now(timezone.utc).isoformat()
    began = time.monotonic()
    execution = subprocess.run(command, cwd=ROOT, env={**os.environ, **THREAD_ENV},
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    elapsed = time.monotonic() - began
    ended_at = datetime.now(timezone.utc).isoformat()
    after = snapshot(folder)
    binding_after = source_binding_from_disk()
    require(execution.returncode == 0, f"{case}: real completed resume failed: {execution.stderr.decode(errors='replace')}")
    require(before == after, case + ": resume changed study file bytes, membership, or modification times")
    require(binding_before == binding_after == plan["source_binding"], case + ": sources changed during resume")
    events = json_sequence(execution.stdout)
    require(len(events) == len(VARIANTS) + 1, case + ": unexpected CLI events")
    progress, conclusion = events[:-1], events[-1]
    require(all(set(event) == {"variant", "status"} and event["status"] == "verified_checkpoint" for event in progress),
            case + ": CLI entered a calculation path instead of completed verification")
    require({event["variant"] for event in progress} == VARIANTS, case + ": not every checkpoint was verified")
    require(conclusion == {key: report[key] for key in ("status", "sensitivity_status", "plan_sha256")},
            case + ": resumed result differs from the original report")
    require(read_json(folder / "report.json") == report, case + ": report changed after resume")
    failures = [{"variant": name, "metric": metric, **comparison}
                for name, run in report["runs"].items() for metric, comparison in run["comparison"].items()
                if not comparison["within_declared_tolerance"]]
    evidence = {
        "schema": "keum.atmosphere-completed-resume-verification.v1", "case": case, "status": "passed",
        "command": command, "working_directory": str(ROOT), "environment_overrides": THREAD_ENV,
        "started_at_utc": began_at, "finished_at_utc": ended_at, "elapsed_wall_seconds": elapsed,
        "exit_code": execution.returncode, "source_binding_sha256_before": binding_before["sha256"],
        "source_binding_sha256_after": binding_after["sha256"], "source_unchanged": True,
        "files_before": before, "files_after": after, "file_bytes_and_mtimes_unchanged": True,
        "verified_checkpoint_count": len(progress), "progress_events": progress, "printed_result": conclusion,
        "no_new_calculations": True,
        "no_new_calculation_evidence": "The real completed-report resume branch verified all five existing checkpoints; no submitted/running/completed calculation events occurred and every study byte and mtime remained unchanged.",
        "sensitivity_gate_passed": report["sensitivity_gate_passed"], "sensitivity_status": report["sensitivity_status"],
        "declared_tolerance_exceedances": failures, "observational_validation": False,
        "asymptotic_convergence_established": False,
        "stdout": {"file": "resume.stdout.log", "sha256": sha256(execution.stdout), "bytes": len(execution.stdout)},
        "stderr": {"file": "resume.stderr.log", "sha256": sha256(execution.stderr), "bytes": len(execution.stderr)},
    }
    return evidence, execution.stdout, execution.stderr


def store_archive(folder, raw):
    """Keep every Git object below 10 MiB, using xz or 8 MiB parts if necessary."""
    if len(raw) < MAX_FILE_BYTES:
        representations = [("archive.zip", raw)]
        storage = "zip"
    else:
        compressed = lzma.compress(raw, preset=9)
        if len(compressed) < MAX_FILE_BYTES:
            representations = [("archive.zip.xz", compressed)]
            storage = "xz_of_zip"
        else:
            representations = [(f"archive.zip.xz.part-{index // PART_BYTES + 1:02d}", compressed[index:index + PART_BYTES])
                               for index in range(0, len(compressed), PART_BYTES)]
            storage = "concatenated_xz_of_zip"
    records = []
    for name, payload in representations:
        (folder / name).write_bytes(payload)
        records.append({"file": name, "bytes": len(payload), "sha256": sha256(payload)})
    return {"storage": storage, "zip_sha256": sha256(raw), "zip_bytes": len(raw), "stored_files": records,
            "maximum_stored_file_bytes_exclusive": MAX_FILE_BYTES, "part_bytes": PART_BYTES}


def restore_archive(folder, archive):
    payloads = []
    for record in archive["stored_files"]:
        raw = (folder / record["file"]).read_bytes()
        require(len(raw) == record["bytes"] and sha256(raw) == record["sha256"], "Stored archive bytes/hash mismatch")
        require(len(raw) < MAX_FILE_BYTES, "Stored archive object is not below 10 MiB")
        payloads.append(raw)
    raw = b"".join(payloads)
    if archive["storage"] in {"xz_of_zip", "concatenated_xz_of_zip"}:
        raw = lzma.decompress(raw)
    else:
        require(archive["storage"] == "zip", "Unknown archive representation")
    require(len(raw) == archive["zip_bytes"] and sha256(raw) == archive["zip_sha256"], "Restored ZIP bytes/hash mismatch")
    return raw


def verify_package(folder):
    manifest = read_json(folder / "archive-members.json")
    raw = restore_archive(folder, manifest["archive"])
    expected = manifest["members"]
    with zipfile.ZipFile(io.BytesIO(raw)) as archive, tempfile.TemporaryDirectory(prefix="keum-study-extraction-") as temporary:
        require(archive.testzip() is None, "ZIP CRC validation failed")
        require(len(archive.namelist()) == len(set(archive.namelist())) and set(archive.namelist()) == set(expected),
                "ZIP member list differs from manifest")
        for info in archive.infolist():
            name = PurePosixPath(info.filename)
            require(not name.is_absolute() and ".." not in name.parts and len(name.parts) == 1, "Unsafe ZIP member")
            require((info.external_attr >> 16) & 0o170000 == 0o100000, "ZIP member is not a regular file")
        archive.extractall(temporary)
        for name, record in expected.items():
            restored = Path(temporary, name).read_bytes()
            require(len(restored) == record["bytes"] and sha256(restored) == record["sha256"], "Extracted member bytes/SHA mismatch: " + name)
            crc = format(zlib.crc32(restored) & 0xffffffff, "08x")
            require(crc == record["crc32"] == format(archive.getinfo(name).CRC, "08x"), "Extracted member CRC mismatch: " + name)
            if name in {"plan.json", "report.json"}:
                require((folder / name).read_bytes() == restored, "Review copy differs from archived original: " + name)
    for name in ("stdout", "stderr"):
        log = read_json(folder / "resume-verification.json")[name]
        payload = (folder / log["file"]).read_bytes()
        require(len(payload) == log["bytes"] and sha256(payload) == log["sha256"], "Resume log hash mismatch")
    return {"status": "passed", "real_extraction_performed": True, "zip_crc_check": "passed",
            "member_bytes_sha256_crc32": "passed", "review_copies_match_archived_originals": True,
            "member_count": len(expected), "extracted_bytes": sum(x["bytes"] for x in expected.values()),
            "temporary_extraction_removed": True, "restored_zip_sha256": sha256(raw)}


def package_case(input_root, output, case):
    evidence, stdout, stderr = verify_completed_resume(input_root, case)
    source = input_root / case
    output.mkdir()
    for name in ("plan.json", "report.json"):
        shutil.copyfile(source / name, output / name)
    (output / "resume.stdout.log").write_bytes(stdout)
    (output / "resume.stderr.log").write_bytes(stderr)
    evidence["packaging_script_sha256"] = sha256(Path(__file__).read_bytes())
    write_json(output / "resume-verification.json", evidence)
    sources = {path.name: path for path in source.iterdir()}
    original_log = input_root / (case + ".log")
    require(original_log.is_file() and not original_log.is_symlink(), case + ": original run log is missing")
    sources["original-run.log"] = original_log
    members, buffer = {}, io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, path in sorted(sources.items()):
            raw = path.read_bytes()
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system, info.external_attr, info.compress_type = 3, 0o100644 << 16, zipfile.ZIP_DEFLATED
            archive.writestr(info, raw, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
            members[name] = {"source": str(path.relative_to(ROOT)), "sha256": sha256(raw), "bytes": len(raw),
                             "crc32": format(zlib.crc32(raw) & 0xffffffff, "08x")}
    manifest = {"schema": "keum.atmosphere-study-archive.v1", "case": case, "source_binding_sha256": EXPECTED_BINDING,
                "plan_sha256": EXPECTED_PLANS[case], "archive": store_archive(output, buffer.getvalue()),
                "members": members, "zip_metadata": "Fixed 1980-01-01 timestamp and regular Unix 0644 mode for reproducible archive bytes; actual before/after mtimes are in resume-verification.json.",
                "original_checkpoints_are_archived_only": True, "observational_validation": False,
                "asymptotic_convergence_established": False}
    write_json(output / "archive-members.json", manifest)
    verification = verify_package(output)
    require(snapshot(source) == evidence["files_after"], case + ": source study changed during packaging")
    require(source_binding_from_disk()["sha256"] == EXPECTED_BINDING, "Sources changed during packaging")
    for name, record in members.items():
        require(sha256(sources[name].read_bytes()) == record["sha256"], case + ": an archived input changed during packaging")
    write_json(output / "restoration-verification.json", verification)
    return {"case": case, "archive": manifest["archive"], "resume": {
                "status": evidence["status"], "elapsed_wall_seconds": evidence["elapsed_wall_seconds"],
                "verified_checkpoint_count": evidence["verified_checkpoint_count"], "no_new_calculations": True,
                "file_bytes_and_mtimes_unchanged": True},
            "restoration": verification, "sensitivity_gate_passed": evidence["sensitivity_gate_passed"],
            "declared_tolerance_exceedances": evidence["declared_tolerance_exceedances"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-root", type=Path, default=ROOT / "build/atmosphere-studies")
    parser.add_argument("--output", type=Path, default=ROOT / "data/atmosphere_completion_2026-12-08/studies")
    parser.add_argument("--verify-only", action="store_true", help="restore and verify existing packages without running resume or writing files")
    args = parser.parse_args(argv)
    output, input_root = args.output.resolve(), args.input_root.resolve()
    if args.verify_only:
        print(json.dumps({case: verify_package(output / case) for case in EXPECTED_PLANS}, ensure_ascii=False))
        return 0
    require(not output.exists(), "Output already exists; preserve the evidence and choose a new directory")
    require(output.is_relative_to(ROOT / "data/atmosphere_completion_2026-12-08") or output.is_relative_to(ROOT / "build"),
            "Package outputs must be in the dated evidence directory or build")
    require(not output.is_relative_to(input_root) and not input_root.is_relative_to(output), "Inputs and outputs must be separate")
    for case in EXPECTED_PLANS:
        require((input_root / case / "report.json").is_file(), "Both completed reports are required")
        require(read_json(input_root / case / "report.json").get("status") == "completed", "Both completed reports are required")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".study-packages-", dir=output.parent) as temporary:
        folder = Path(temporary)
        results = {case: package_case(input_root, folder / case, case) for case in EXPECTED_PLANS}
        require(not output.exists(), "Output appeared during packaging; refusing replacement")
        os.rename(folder, output)
    print(json.dumps({"status": "passed", "output": str(output), "studies": results}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
