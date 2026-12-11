"""Read-only actual CLI acceptance/rejection checks for the reviewed dispatches."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
AVX512 = "AVX512F,AVX512CD,AVX512_SKX,AVX512_CLX,AVX512_CNL,AVX512_ICL"
DIRECTORY = "data/atmosphere_transport_benchmarks_2026-12-11/extended"
SOURCES = ["research_tools/independent_transport_audit.py", "research_tools/test_independent_transport_audit.py"]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def execute(specification):
    name, disabled, blas, expect_success = specification
    environment = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
    environment.pop("NPY_DISABLE_CPU_FEATURES", None)
    environment.pop("OPENBLAS_CORETYPE", None)
    environment["NPY_DISABLE_CPU_FEATURES"] = disabled
    if blas:
        environment["OPENBLAS_CORETYPE"] = blas
    command = [sys.executable, "-m", "research_tools.independent_transport_audit", "verify", "--directory", DIRECTORY]
    result = subprocess.run(command, cwd=ROOT, env=environment, capture_output=True, check=False)
    (HERE / (name + ".stdout.json")).write_bytes(result.stdout)
    (HERE / (name + ".stderr.log")).write_bytes(result.stderr)
    report = json.loads(result.stdout) if result.returncode == 0 else None
    outcome = {"name": name, "command": command, "cwd": str(ROOT),
               "environment": {key: environment.get(key) for key in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "OPENBLAS_CORETYPE", "NPY_DISABLE_CPU_FEATURES")},
               "returncode": result.returncode, "expected_success": expect_success,
               "outcome_matches_expectation": (result.returncode == 0) == expect_success,
               "stdout_file": name + ".stdout.json", "stderr_file": name + ".stderr.log"}
    if report is not None:
        outcome.update(verification_passed=report["verification_passed"],
                       production_solver_calls=report["new_production_solver_calls"],
                       component_verification_passed=report["component_verification_passed"],
                       numeric_difference_count=report["numeric_difference_count"],
                       interval_field_count=len(report["allowed_numeric_paths"]),
                       archived_report_sha256=report["archived_report_sha256"],
                       plan_sha256=report["plan_sha256"],
                       auditor_source_sha256=report["auditor_source_sha256"],
                       stratified_reference_diagnostics=report["stratified_reference_diagnostics"],
                       negative_flags={key: report[key] for key in (
                           "full_atmosphere_convergence_established", "observational_validation", "external_radiative_transport_validation")},
                       coarse_order_passed=report["coarse_advection_order_check"]["passed"])
    else:
        outcome["failure_tail"] = result.stderr.decode().splitlines()[-1:]
    return outcome


def main():
    before = {name: sha(ROOT / name) for name in SOURCES}
    manifest_before = sha(ROOT / DIRECTORY / "manifest.json")
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(execute, [
            ("portable-no-avx512", AVX512, None, True),
            ("portable-no-avx512-haswell", AVX512, "Haswell", True),
            ("portable-fma3-off-expected-refusal", "FMA3", None, False),
        ]))
    after = {name: sha(ROOT / name) for name in SOURCES}
    stable = before == after
    archive_stable = manifest_before == sha(ROOT / DIRECTORY / "manifest.json")
    evidence = {"schema": "keum.transport-dispatch-cli-validation.v1", "read_only": True,
                "new_physical_solver_calls": 0, "sources_before": before, "sources_after": after,
                "sources_stable_during_replay": stable,
                "archive_manifest_file_sha256": manifest_before,
                "archive_manifest_unchanged": archive_stable,
                "outcomes": outcomes}
    (HERE / "portable-cli-dispatch-validation.json").write_text(json.dumps(evidence, indent=2) + "\n")
    print(json.dumps({"sources_stable": stable, "archive_stable": archive_stable,
                      "outcomes": [{key: value for key, value in outcome.items()
                                    if key not in ("command", "cwd", "environment", "stratified_reference_diagnostics")}
                                   for outcome in outcomes]}, indent=2))
    return 0 if stable and archive_stable and all(outcome["outcome_matches_expectation"] for outcome in outcomes) else 1


if __name__ == "__main__":
    raise SystemExit(main())
