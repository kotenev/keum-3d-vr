"""Read-only archive reintegration under independent OpenBLAS kernels.

Every output stays in this build directory. No coupled solves are permitted.
The production diagnostics module is imported unchanged in each subprocess.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, redirect_stdout
import hashlib
import io
import json
import math
import os
from pathlib import Path
import platform
import struct
import subprocess
import sys
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[3]
OUTPUT = Path(__file__).resolve().parent
DATA = ROOT / "data/atmosphere_limits_2026-12-08"
INPUTS = [DATA / "campaign.zip", DATA / "campaign-manifest.json",
          DATA / "residual-audit/spectral-audit.json",
          ROOT / "research_tools/atmosphere_spectral_diagnostics.py",
          ROOT / "research_tools/atmosphere_v22_quadrature.py"]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, sort_keys=True, indent=2, allow_nan=False)
        stream.write("\n")


def ordered_bits(value):
    bits = struct.unpack(">Q", struct.pack(">d", float(value)))[0]
    return (~bits & ((1 << 64) - 1)) if bits >> 63 else bits | (1 << 63)


def difference(original, actual):
    delta = actual - original
    return {"archived": original, "reintegrated": actual, "difference": delta,
            "absolute_difference": abs(delta),
            "relative_difference": abs(delta) / max(abs(original), abs(actual)) if original or actual else 0.,
            "ulp_distance": abs(ordered_bits(original) - ordered_bits(actual)),
            "archived_ulp": math.ulp(float(original)),
            "difference_in_archived_ulp": delta / math.ulp(float(original)),
            "archived_hex": float(original).hex(), "reintegrated_hex": float(actual).hex()}


def compare(original, actual):
    counts = {"numeric_leaves": 0, "other_leaves": 0}
    differences = []

    def visit(a, b, path):
        if isinstance(a, dict) and isinstance(b, dict):
            for key in sorted(set(a) | set(b)):
                child = path + "/" + key.replace("~", "~0").replace("/", "~1")
                if key not in a or key not in b:
                    differences.append({"path": child, "kind": "missing_key"})
                else:
                    visit(a[key], b[key], child)
        elif isinstance(a, list) and isinstance(b, list):
            if len(a) != len(b):
                differences.append({"path": path, "kind": "length"})
            for index, (left, right) in enumerate(zip(a, b)):
                visit(left, right, path + "/" + str(index))
        elif (isinstance(a, (int, float)) and not isinstance(a, bool)
              and isinstance(b, (int, float)) and not isinstance(b, bool)):
            counts["numeric_leaves"] += 1
            if a != b:
                differences.append({"path": path, "kind": "numeric", **difference(a, b)})
        else:
            counts["other_leaves"] += 1
            if type(a) is not type(b) or a != b:
                differences.append({"path": path, "kind": "non_numeric", "archived": a, "reintegrated": b})

    visit(original, actual, "")
    return {"counts": counts, "differences": differences,
            "non_numeric_or_structure_differences": [row for row in differences if row["kind"] != "numeric"],
            "differences_outside_top_metrics": [row for row in differences if not row["path"].startswith("/metrics/")]}


def worker(core):
    sys.path.insert(0, str(ROOT))
    import numpy as np
    import scipy
    from threadpoolctl import threadpool_info
    from research_tools import atmosphere_spectral_diagnostics as audit
    from labs.concave.advanced import chemistry, coupled, radiation
    original_hashes = {str(path.relative_to(ROOT)): sha(path) for path in INPUTS}
    config = io.StringIO()
    with redirect_stdout(config):
        np.show_config()
    with (OUTPUT / (core + "-numpy-config.txt")).open("x") as stream:
        stream.write(config.getvalue())
    guards = {"coupled.run_experiment": 0, "chemistry.integrate_chemistry": 0,
              "radiation.solve_column": 0}

    def forbidden(name):
        def stop(*args, **kwargs):
            guards[name] += 1
            raise AssertionError("Coupled solve forbidden in archive audit: " + name)
        return stop

    with ExitStack() as stack:
        for module, attribute, name in [(coupled, "run_experiment", "coupled.run_experiment"),
                                        (chemistry, "integrate_chemistry", "chemistry.integrate_chemistry"),
                                        (radiation, "solve_column", "radiation.solve_column")]:
            stack.enter_context(patch.object(module, attribute, side_effect=forbidden(name)))
        results, verification = audit.load_archived_pair(DATA / "campaign.zip", DATA / "campaign-manifest.json")
        actual = audit.compare_archived_pair(*results)
    archived_report = audit.strict_json((DATA / "residual-audit/spectral-audit.json").read_bytes())
    archived = archived_report["archive_comparison"]
    checked = compare(archived, actual)
    assert archived_report["inputs"] == verification
    assert archived_report["report_sha256"] == audit.canonical_sha256({
        key: value for key, value in archived_report.items() if key != "report_sha256"})
    assert original_hashes == {str(path.relative_to(ROOT)): sha(path) for path in INPUTS}
    info = threadpool_info()
    assert all(item["num_threads"] == 1 for item in info if item["user_api"] == "blas")
    report = {"core_request": core, "environment": {key: os.environ.get(key) for key in
              ("OPENBLAS_CORETYPE", "OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS")},
              "runtime": {"python": sys.version, "python_executable": sys.executable,
                          "numpy": np.__version__, "scipy": scipy.__version__,
                          "threadpool_info": info},
              "input_hashes": original_hashes, "input_hashes_unchanged": True,
              "archive_input_verification_exact": True, "archive_report_digest_exact": True,
              "comparison": checked,
              "metrics": {metric: {key: difference(archived["metrics"][metric][key], value)
                                    for key, value in row.items()}
                          for metric, row in actual["metrics"].items()},
              "coupled_solve_guards": guards, "raw_field_reintegrations": 2,
              "ci_refined_O3_exact_match": actual["metrics"]["O3_column_m2"]["refined"] == 1.0089572096255523e23,
              "archived_refined_O3_exact_match": actual["metrics"]["O3_column_m2"]["refined"] == 1.0089572096255521e23}
    save(OUTPUT / (core + ".json"), report)
    print(json.dumps({"core": core, "difference_count": len(checked["differences"]),
                      "outside_top_metrics": len(checked["differences_outside_top_metrics"]),
                      "ci_O3_match": report["ci_refined_O3_exact_match"],
                      "O3_refined": actual["metrics"]["O3_column_m2"]["refined"]}))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker")
    args = parser.parse_args()
    if args.worker:
        worker(args.worker)
        return
    cpu = Path("/proc/cpuinfo").read_text().split("\n\n")[0]
    fields = {key.strip(): value.strip() for key, value in
              (line.split(":", 1) for line in cpu.splitlines() if ":" in line)}
    flags = set(fields["flags"].split())
    requirements = {"Nehalem": {"sse2", "ssse3", "sse4_1", "sse4_2"},
                    "Haswell": {"sse2", "ssse3", "sse4_1", "sse4_2", "avx", "avx2", "fma"}}
    assert all(required <= flags for required in requirements.values())
    save(OUTPUT / "cpu.json", {"machine": platform.machine(), "model_name": fields["model name"],
                               "safe_kernel_requirements": {name: sorted(values) for name, values in requirements.items()},
                               "flags": sorted(flags)})

    def run(core):
        environment = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1",
                           PYTHONDONTWRITEBYTECODE="1")
        environment.pop("OPENBLAS_CORETYPE", None)
        if core != "default":
            environment["OPENBLAS_CORETYPE"] = core
        result = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker", core],
                                cwd=ROOT, env=environment, capture_output=True, text=True, check=False)
        with (OUTPUT / (core + "-subprocess.log")).open("x") as stream:
            stream.write(result.stdout + result.stderr)
        return {"core": core, "returncode": result.returncode, "stdout": result.stdout, "stderr": result.stderr}

    with ThreadPoolExecutor(max_workers=3) as executor:
        results = list(executor.map(run, ("default", "Nehalem", "Haswell")))
    save(OUTPUT / "subprocess-results.json", results)
    print(json.dumps(results, indent=2))
    assert all(row["returncode"] == 0 for row in results)


if __name__ == "__main__":
    main()
