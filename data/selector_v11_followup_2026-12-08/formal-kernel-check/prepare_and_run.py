from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "build/selector-v11-max/formal-kernel-check"
RUNTIME = ROOT / "build/selector-v11-max/formal-runtime"
URL = "https://github.com/leanprover/lean4/releases/download/v4.28.0/lean-4.28.0-linux.tar.zst"
EXPECTED_SHA = "ceb3a3f844f7aebf63245e2b51c28d5b0ed38942c19f93cf3febd520302160bd"
EXPECTED_SIZE = 520948633


def now():
    return datetime.now(timezone.utc).isoformat()


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for piece in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(piece)
    return h.hexdigest()


def write(name, value):
    with (OUT / name).open("x", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


coverage = json.loads((ROOT / "formalization/coverage.json").read_text())
source_names = sorted(set(coverage["files_sha256"]) | {
    "formalization/coverage.json", "validation/formal_proofs.py",
    "validation/test_formal_proofs.py", ".github/workflows/formal-proofs.yml",
})
before = {name: sha(ROOT / name) for name in source_names}
write("source-bindings-before.json", before)
events = []
failure = None
env = dict(os.environ)
env["XDG_CACHE_HOME"] = str(RUNTIME / "cache")


def run(name, args, *, cwd=ROOT, timeout=1200):
    event = {"step": name, "arguments": args, "cwd": str(cwd), "started_at": now()}
    print("START", name, flush=True)
    with (OUT / (name + ".log")).open("x", encoding="utf-8") as log:
        try:
            result = subprocess.run(args, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=timeout)
            event["returncode"] = result.returncode
        except Exception as exc:
            event["exception"] = repr(exc)
            event["returncode"] = None
            raise
        finally:
            event["finished_at"] = now()
            events.append(event)
            print("FINISH", name, event.get("returncode"), flush=True)
    if result.returncode:
        raise RuntimeError(f"{name} returned {result.returncode}; see {name}.log")


started = now()
try:
    if shutil.disk_usage(ROOT).free < 8 * 1024**3:
        raise RuntimeError("Less than 8 GiB free before pinned Lean/cache setup")
    run("source-tests", [sys.executable, "-m", "unittest", "validation.test_formal_proofs", "-v"])
    run("source-preflight", [sys.executable, "-m", "validation.formal_proofs", "--source-only", "--output", str(OUT / "preflight.json")])
    archive = RUNTIME / "lean-4.28.0-linux.tar.zst"
    if archive.exists():
        raise RuntimeError("Refusing to overwrite an existing Lean download")
    run("download", ["curl", "--fail", "--location", "--retry", "3", "--max-time", "300", URL, "--output", str(archive)], timeout=350)
    observed = {"url": URL, "observed_size_bytes": archive.stat().st_size, "observed_sha256": sha(archive),
                "expected_size_bytes": EXPECTED_SIZE, "expected_sha256": EXPECTED_SHA, "verified_at": now()}
    observed["verified"] = observed["observed_size_bytes"] == EXPECTED_SIZE and observed["observed_sha256"] == EXPECTED_SHA
    write("download-receipt.json", observed)
    if not observed["verified"]:
        raise RuntimeError("Official release size/SHA256 differs from frozen workflow")
    run("extract", ["tar", "--zstd", "-xf", str(archive), "-C", str(RUNTIME)], timeout=300)
    bindir = RUNTIME / "lean-4.28.0-linux/bin"
    env["PATH"] = str(bindir) + os.pathsep + env["PATH"]
    run("observed-version", [str(bindir / "lean"), "--version"])
    run("mathlib-cache", [str(bindir / "lake"), "exe", "cache", "get",
                          "Mathlib.NumberTheory.Real.GoldenRatio",
                          "Mathlib.Analysis.SpecialFunctions.Trigonometric.Inverse",
                          "Mathlib.Analysis.SpecialFunctions.Trigonometric.Deriv",
                          "Mathlib.Analysis.SpecificLimits.Basic",
                          "Mathlib.LinearAlgebra.FiniteDimensional.Lemmas",
                          "Mathlib.Combinatorics.SimpleGraph.LapMatrix", "Mathlib.Tactic"],
        cwd=ROOT / "formalization", timeout=1500)
    run("kernel", [sys.executable, "-m", "validation.formal_proofs", "--lake", str(bindir / "lake"), "--output", str(OUT / "report.json")], timeout=1500)
except Exception as exc:
    failure = repr(exc)
    print("BLOCKED", failure, flush=True)
finally:
    after = {name: sha(ROOT / name) for name in source_names}
    write("source-bindings-after.json", after)
    summary = {"schema": "keum.supplementary-formal-execution.v1", "started_at": started, "finished_at": now(),
               "status": "completed" if failure is None else "blocked", "error": failure,
               "source_files_unchanged": before == after, "events": events,
               "runtime_directory": str(RUNTIME.relative_to(ROOT)),
               "canonical_records_changed": False, "empirical_validation": False,
               "kernel_checked": False}
    report_path = OUT / "report.json"
    if report_path.exists():
        report = json.loads(report_path.read_text())
        summary["kernel_checked"] = report.get("kernel_checked") is True
        summary["verification_report_sha256"] = sha(report_path)
    write("execution-summary.json", summary)
    print(json.dumps({key: value for key, value in summary.items() if key != "events"}), flush=True)
sys.exit(0 if failure is None and before == after else 1)
