"""Measure sensitivity to independent refinements; do not infer observational accuracy."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import time

import numpy as np

from .coupled import run_experiment, source_binding
from .settings import json_ready


def metrics(result):
    history = result["history"][-1]
    return {
        "surface_direct_W_m2": history["surface_direct_W_m2"],
        "surface_diffuse_W_m2": history["surface_diffuse_W_m2"],
        "O3_column_m2": history["species_columns_m2"]["O3"],
        "O1D_column_m2": history["species_columns_m2"]["O1D"],
        "red_6300_R": history["emission_lines"]["A_6300"]["vertical_R"],
    }


def run_refinements(*, progress=None):
    binding = source_binding()
    base = dict(case="clear", duration_s=20, coupling_step_s=20,
                uv_step_nm=20, visible_step_nm=25, n_streams=2,
                vertical_refinement=1, eddy_diffusivity_m2_s=10)
    variants = {
        "baseline": {},
        "time_step_half": {"coupling_step_s": 10},
        "spectral_step_half": {"uv_step_nm": 10, "visible_step_nm": 12.5},
        "angular_double": {"n_streams": 4},
        "vertical_double": {"vertical_refinement": 2},
    }
    runs = {}
    for name, changes in variants.items():
        if progress:
            progress({"case": name, "status": "running"})
        started = time.monotonic()
        result = run_experiment({**base, **changes})
        runs[name] = {"parameters": result["parameters"], "metrics": metrics(result),
                      "wall_seconds": time.monotonic()-started,
                      "maximum_atom_relative_drift": max(abs(v) for v in result["diagnostics"]["relative_element_column_drift"].values()),
                      "diffuse_relative_balance_error": result["history"][-1]["diffuse_balance_relative_error"],
                      "source_unchanged_during_run": result["diagnostics"]["source_unchanged_during_run"]}
        if progress:
            progress({"case": name, "status": "completed", "metrics": runs[name]["metrics"]})
    reference = runs["baseline"]["metrics"]
    for name, run in runs.items():
        run["relative_change_from_baseline"] = {
            metric: (value-reference[metric])/max(abs(value), abs(reference[metric]), 1e-30)
            for metric, value in run["metrics"].items()
        }
    return json_ready({
        "schema": "keum.atmosphere-refinement.v1", "source_binding": binding,
        "source_unchanged_during_study": binding == source_binding(),
        "purpose": "Measured sensitivity on a short clear-sky initial-value case; refinement axes are varied separately, not a proof of joint asymptotic convergence.",
        "runs": runs,
        "limitations": ["Does not certify an unresolved forward Mie peak or optically thick UV sublayers.",
                        "Atmospheric profile, rate temperature clipping and missing reaction families remain model limitations.",
                        "A single halving does not establish an error bound or validate against observations."]})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/advanced-atmosphere/convergence.json"))
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    result = run_refinements(progress=lambda value: print(json.dumps(value), flush=True))
    if not result["source_unchanged_during_study"]:
        raise RuntimeError("Sources changed during refinement study")
    from .cli import write_json
    print(write_json(args.output, result, force=args.force))


if __name__ == "__main__":
    main()
