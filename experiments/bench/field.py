"""Combine complete ABBA cycles with simultaneous reciprocal zenith observations."""

import argparse
from math import fsum
from pathlib import Path

from experiments.closure import field
from experiments.continuum.medium import R
from experiments.persistent import save, sha
from experiments.stability import swap


def analyze(angles, phase, spatial_bound):
    # Bound on R * (path-mean minus local log-index gradient), specified
    # independently from additional stations along the path.
    if not 0 < spatial_bound < float("inf"):
        raise ValueError("Supply a finite positive spatial bound")
    a = field.records(angles, field.COLUMNS)
    b = field.records(phase, swap.COLUMNS)
    if not a or a.keys() != b.keys() or any(len(v) != 1 for v in a.values()):
        raise ValueError("Need one reciprocal reading for each pair")
    groups = {}
    for key, pair in b.items():
        field.combine(a[key][0], pair)
        groups.setdefault(pair[0]["sequence"], []).extend(pair)
    result = {}
    for seq, rows in groups.items():
        cycle = swap.reduce_cycle(rows)
        ids = sorted({r["pair"] for r in rows})
        readings = [a[key][0] for key in ids]
        if len({(float(r["arc_m"]), float(r["arc_bound_m"])) for r in readings}) != 1:
            raise ValueError("Keep the same survey baseline")
        angles4 = [field.normalized(r) for r in readings]
        avg = [fsum(v[i] for v in angles4) / 4 for i in (0, 1)]
        g = [x * R * 1.0e-9 for x in cycle["observed_ppm_km"]]
        diff = [avg[0] - g[1] - spatial_bound, avg[1] - g[0] + spatial_bound]
        cycle.update(
            angle_mean=avg,
            scaled_gradient=g,
            geometry_interval=diff,
            outside=diff[0] <= 1 <= diff[1],
            inverse=diff[0] <= -1 <= diff[1],
        )
        result[seq] = cycle
    return {
        "angle_sha": sha(angles.read_bytes()),
        "phase_sha": sha(phase.read_bytes()),
        "spatial_bound": spatial_bound,
        "cycles": result,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("angles", type=Path)
    cli.add_argument("phase", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--spatial-bound", type=float, required=True)
    opt = cli.parse_args()
    save(opt.output, analyze(opt.angles, opt.phase, opt.spatial_bound))
