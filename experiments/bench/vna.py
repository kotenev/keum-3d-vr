"""Paired, independently remounted two-port sweeps at the calibrated sample faces."""

import argparse
import csv
from pathlib import Path

import numpy as np

from experiments.persistent import save, sha

from .coupon import COLUMNS, GRID, NAMES, PREDICTION, delay


def sparams(row):
    s = np.array([complex(float(row[k + "_re"]), float(row[k + "_im"])) for k in NAMES])
    if not np.isfinite(s).all() or max(abs(s)) > 2 or min(abs(s[1:3])) < 1.0e-6:
        raise ValueError("Check linear complex scattering data")
    return s


def read_sweeps(path, prediction=False):
    data = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        r = csv.DictReader(stream)
        if not prediction and r.fieldnames != COLUMNS:
            raise ValueError("Wrong headers")
        for row in r:
            if None in row or None in row.values():
                raise ValueError("Missing cell")
            mount, cal = (row.get(k, "model").strip() for k in ("mount", "calibration"))
            label = row["sample"]
            if prediction and label in ("narrow", "wide"):
                continue
            if label not in ("reference", "graded") or not mount or not cal:
                raise ValueError("Missing identification")
            sweep = data.setdefault((mount, cal), {}).setdefault(label, {})
            f = int(row["MHz"])
            if f in sweep:
                raise ValueError("Duplicate point")
            sweep[f] = sparams(row)
    if not data or len({key[0] for key in data}) != len(data):
        raise ValueError("Supply unique paired mounts")
    for pair in data.values():
        if set(pair) != {"reference", "graded"}:
            raise ValueError("Missing control")
        for k, sweep in pair.items():
            if sorted(sweep) != GRID.tolist():
                raise ValueError("Expected 29–31 GHz, 25 MHz steps")
            a = np.array([sweep[f] for f in GRID])
            if abs(np.angle(a[1:, 1:3] / a[:-1, 1:3])).max() > np.pi / 2:
                raise ValueError("Check phase continuity or sample more finely")
            pair[k] = a
    return data


def analyze(path):
    data = read_sweeps(path)
    if len(data) < 3:
        raise ValueError("At least three paired remounts required")
    model = read_sweeps(PREDICTION, True)["model", "model"]

    def ratio(pair):
        return pair["graded"][:, 1] / pair["reference"][:, 1]

    expected = ratio(model)
    rows = []
    for (mount, cal), pair in data.items():
        observed = ratio(pair)
        residual = observed / expected
        svals = np.vstack(list(pair.values()))
        singular = np.linalg.svd(svals.reshape(-1, 2, 2), compute_uv=False)
        rows.append(
            {
                "mount": mount,
                "calibration": cal,
                "change_ps_30GHz": delay(observed)[len(GRID) // 2],
                "mae_delay_ps": abs(delay(observed) - delay(expected)).mean(),
                "max_phase_error_deg": max(abs(np.angle(residual, deg=True))),
                "max_amplitude_error_dB": max(abs(20 * np.log10(abs(residual)))),
                "max_reciprocity_error": max(abs(svals[:, 1] - svals[:, 2])),
                "peak_singular_value": singular.max(),
            }
        )
    differences = [r["change_ps_30GHz"] for r in rows]
    return {
        "measured_sha": sha(path.read_bytes()),
        "prediction_sha": sha(PREDICTION.read_bytes()),
        "predicted_change_ps_30GHz": delay(expected)[len(GRID) // 2],
        "remount_span_ps": np.ptp(differences),
        "mounts": rows,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("input", type=Path)
    cli.add_argument("output", type=Path)
    opt = cli.parse_args()
    save(opt.output, analyze(opt.input))
