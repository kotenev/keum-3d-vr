"""Read-only replay of archived transport fields under NumPy dispatch variants."""
from __future__ import annotations

import contextlib
import gzip
import hashlib
import io
import json
import math
import os
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
import numpy as np
from research_tools import atmosphere_transport_benchmarks as transport


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def differences(left, right, path="$", out=None):
    out = [] if out is None else out
    if isinstance(left, dict) and isinstance(right, dict):
        assert left.keys() == right.keys(), path
        for key in left:
            differences(left[key], right[key], path + "." + key, out)
    elif isinstance(left, list) and isinstance(right, list):
        assert len(left) == len(right), path
        for index, (a, b) in enumerate(zip(left, right)):
            differences(a, b, path + "[" + str(index) + "]", out)
    elif type(left) is not type(right) or left != right:
        row = {"path": path, "left": left, "right": right}
        if type(left) in (float, int) and type(right) in (float, int):
            magnitude = max(abs(left), abs(right))
            row.update(absolute_difference=abs(left-right),
                       relative_difference=abs(left-right)/max(magnitude, 1e-300),
                       ulps_at_larger_magnitude=abs(left-right)/math.ulp(magnitude),
                       left_hex=float(left).hex(), right_hex=float(right).hex())
        out.append(row)
    return out


def stratified_components(task, record):
    p = transport.DIFFUSION
    cells = task["cells"]
    edges, background, initial, _ = transport.stratified_reference(cells, 0.)
    expected = transport.stratified_reference(cells, p["duration_s"])[2]
    widths = np.diff(edges)
    final = np.asarray(record["final"], dtype=float)
    difference = final - expected
    squared = difference * difference
    weighted_squared = squared * widths
    normalization = p["surface_background_m3"] * p["amplitude_mixing_ratio"]
    s = np.linspace(0, 1, cells + 1)
    length, height = p["length_m"], p["density_scale_height_m"]
    a, k = 1 / (2 * height), np.pi / length
    rate = p["diffusivity_m2_s"] * (k * k + a * a)
    primitive = np.exp(-a * edges) * (-a * np.sin(k * edges) - k * np.cos(k * edges)) / (a * a + k * k)
    return {
        "reference_inputs": {"diffusion_constants": p, "cells": cells, "linspace": s.tolist(),
                             "a": float(a), "k": float(k), "rate": float(rate),
                             "time_decay": float(np.exp(-rate * p["duration_s"]))},
        "edges": edges.tolist(), "background": background.tolist(),
        "initial": initial.tolist(), "expected": expected.tolist(), "weights": widths.tolist(),
        "primitive_at_edges": primitive.tolist(),
        "final": final.tolist(), "difference": difference.tolist(),
        "squared": squared.tolist(), "weighted_squared": weighted_squared.tolist(),
        "weights_sum": float(np.sum(widths)), "weighted_square_sum": float(np.sum(weighted_squared)),
        "weighted_average": float(np.average(squared, weights=widths)),
        "normalization": float(normalization),
        "numerator": float(np.sqrt(np.average(squared, weights=widths))),
        "continuum_relative_rms": transport.relative_rms(final, expected, weights=widths, normalization=normalization),
        "budget_before": float(initial @ widths), "budget_after": float(final @ widths),
        "budget_changes_fsum": math.fsum(record["boundary_changes_m2"]),
    }


def main():
    directory = ROOT / "data/atmosphere_transport_benchmarks_2026-12-11/extended"
    manifest = json.loads((directory / "manifest.json").read_bytes())
    seals = {name: sha(directory / name) for name in manifest["files_sha256"]}
    assert seals == manifest["files_sha256"], "Frozen archive byte mismatch"
    source_seals = transport.sources()
    plan = json.loads((directory / "plan.json").read_bytes())
    assert plan["source_files_sha256"] == source_seals
    archived = json.loads((directory / "report.json").read_bytes())
    records = {name: json.loads(gzip.decompress((directory / (name + ".json.gz")).read_bytes()))
               for name in transport.tasks()}
    with patch.object(transport.dynamics, "diffuse_column", side_effect=AssertionError("production solver forbidden")) as diffuse, \
         patch.object(transport.dynamics, "advect_periodic", side_effect=AssertionError("production solver forbidden")) as advect, \
         patch.object(transport, "execute_task", side_effect=AssertionError("production task forbidden")), \
         patch.object(transport, "run_diffusion", side_effect=AssertionError("production run forbidden")):
        recomputed = transport.summarize(plan, records)
        components = {name: stratified_components(task, records[name])
                      for name, task in transport.tasks().items()
                      if task["kind"] == "stratified_continuum"}
        assert diffuse.call_count == advect.call_count == 0
    runtime = io.StringIO()
    with contextlib.redirect_stdout(runtime):
        np.show_runtime()
    assert seals == {name: sha(directory / name) for name in seals}
    assert source_seals == transport.sources()
    print(json.dumps({
        "schema": "keum.transport-numpy-dispatch-diagnostic.v1",
        "environment": {key: os.environ.get(key) for key in ("OPENBLAS_CORETYPE", "OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "NPY_DISABLE_CPU_FEATURES")},
        "runtime": runtime.getvalue(), "production_solver_calls": 0,
        "archive_file_sha256": seals, "manifest_file_sha256": sha(directory / "manifest.json"),
        "source_file_sha256": source_seals,
        "differences_from_archived_report": differences(archived, recomputed),
        "recomputed_report": recomputed, "stratified_components": components,
    }, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
