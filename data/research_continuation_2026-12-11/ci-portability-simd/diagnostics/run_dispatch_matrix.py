"""Run independent NumPy/BLAS dispatch processes; archive fields are read-only."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PROBE = HERE / "probe_numpy_dispatch.py"
ROOT = HERE.parents[3]
AVX512 = "AVX512F,AVX512CD,AVX512_SKX,AVX512_CLX,AVX512_CNL,AVX512_ICL"
VARIANTS = {
    "default": None,
    "no_avx512": AVX512,
    "no_avx512_avx2": AVX512 + ",AVX2",
    "no_avx512_avx2_fma3": AVX512 + ",AVX2,FMA3",
    "baseline_only": "SSSE3,SSE41,POPCNT,SSE42,AVX,F16C,FMA3,AVX2," + AVX512,
    "no_fma3": "FMA3",
}


def run(entry):
    variant, disabled, blas = entry
    name = variant + ("-haswell" if blas else "-blas-default")
    env = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
    env.pop("NPY_DISABLE_CPU_FEATURES", None)
    env.pop("OPENBLAS_CORETYPE", None)
    if disabled:
        env["NPY_DISABLE_CPU_FEATURES"] = disabled
    if blas:
        env["OPENBLAS_CORETYPE"] = blas
    command = [sys.executable, str(PROBE)]
    completed = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, check=False)
    (HERE / (name + ".json")).write_bytes(completed.stdout)
    (HERE / (name + ".stderr.log")).write_bytes(completed.stderr)
    return {"name": name, "command": command, "cwd": str(ROOT),
            "environment": {key: env.get(key) for key in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "OPENBLAS_CORETYPE", "NPY_DISABLE_CPU_FEATURES")},
            "returncode": completed.returncode, "stdout_file": name + ".json", "stderr_file": name + ".stderr.log"}


def main():
    variants = [(name, features, blas) for name, features in VARIANTS.items() for blas in (None, "Haswell")]
    with ThreadPoolExecutor(max_workers=2) as pool:
        commands = list(pool.map(run, variants))
    (HERE / "commands.json").write_text(json.dumps({"production_solver_calls": 0, "commands": commands}, indent=2) + "\n")
    if any(row["returncode"] != 0 for row in commands):
        print(json.dumps({"failed": [row for row in commands if row["returncode"] != 0]}, indent=2))
        return 1
    difference = runpy.run_path(str(PROBE))["differences"]
    baseline = json.loads((HERE / "default-blas-default.json").read_bytes())
    comparisons = []
    for row in commands:
        data = json.loads((HERE / row["stdout_file"]).read_bytes())
        components = difference(baseline["stratified_components"], data["stratified_components"])
        archived_differences = data["differences_from_archived_report"]
        recomputed_differences = difference(baseline["recomputed_report"], data["recomputed_report"])
        comparisons.append({"name": row["name"],
                            "report_differences_from_archive": archived_differences,
                            "report_differences_from_default": recomputed_differences,
                            "stratified_component_differences_from_default": components,
                            "stratified_continuum_errors": {name: case["continuum_relative_rms"] for name, case in data["recomputed_report"]["cases"].items() if name.startswith("stratified_")}})
    (HERE / "comparisons.json").write_text(json.dumps({"schema": "keum.transport-numpy-dispatch-matrix.v1", "production_solver_calls": 0, "baseline": "default-blas-default", "variants": comparisons}, indent=2) + "\n")
    print(json.dumps({"variants": [{"name": row["name"], "archive_report_differences": len(row["report_differences_from_archive"]), "default_component_differences": len(row["stratified_component_differences_from_default"]), "stratified_continuum_errors": row["stratified_continuum_errors"]} for row in comparisons]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
