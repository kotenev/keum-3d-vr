"""Combine reciprocal zenith angles with independent two-height phase measurements."""

import argparse
import csv
import math
from datetime import datetime
from pathlib import Path

from experiments.continuum.medium import R
from experiments.persistent import save, sha
from experiments.validation.interferometer import COLUMNS as PHASE
from experiments.validation.interferometer import assess, interval

COLUMNS = [
    "pair",
    "time_utc",
    "channel",
    "arc_m",
    "arc_bound_m",
    "za_deg",
    "zb_deg",
    "za_bound_arcsec",
    "zb_bound_arcsec",
    "calibration",
]
TEMPLATE = Path("mkdocs/assets/reciprocal-template.csv")
ARCSEC = 180 * 3600 / math.pi


def normalized(row):
    s, ds, a, b, da, db = map(float, (row[k] for k in COLUMNS[3:-1]))
    if (
        not all(map(math.isfinite, (s, ds, a, b, da, db)))
        or not (s > ds >= 0 and min(da, db) >= 0)
        or not (0 < a < 180 and 0 < b < 180)
        or not row["calibration"].strip()
    ):
        raise ValueError("Invalid reduced angles, baseline, calibration or bounds")
    center = math.fsum([a, b, -180.0]) * 3600
    pad = 16 * math.ulp(180.0) * 3600
    error = da + db + pad
    bounds = [
        d * R / ARCSEC / length for d in (center - error, center + error) for length in (s - ds, s + ds)
    ]
    if not all(map(math.isfinite, bounds)):
        raise ValueError("Invalid angular interval")
    return [min(bounds), max(bounds)]


def combine(row, pair):
    """Assume simultaneous colocated, horizontally uniform, near-surface paths."""
    phase = assess(pair)
    if any(row[k] != pair[0][k] for k in ("pair", "channel")) or (
        datetime.fromisoformat(row["time_utc"]) != datetime.fromisoformat(pair[0]["time_utc"])
        or datetime.fromisoformat(row["time_utc"]).utcoffset().total_seconds() != 0
    ):
        raise ValueError("Mismatched angle and phase observation")
    low, high = sorted(map(interval, pair))
    gaps = (high[0] - low[1], high[1] - low[0])
    # R times the vertical log-index gradient, including endpoint rounding.
    a, b = phase["observed"]
    pad = 32 * math.ulp(max(a, b))
    scaled = [R * math.log(v) / d for v in (a - pad, b + pad) for d in gaps]
    measured = normalized(row)
    result = {"phase": phase, "scaled_gradient": [min(scaled), max(scaled)], "angle": measured}
    for name, offset in (("outside", 1.0), ("inverse", -1.0)):
        band = [min(scaled) + offset, max(scaled) + offset]
        result[name] = {
            "expected": band,
            "compatible": max(band[0], measured[0]) <= min(band[1], measured[1]),
        }
    return result


def records(path, headers):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        r = csv.DictReader(stream)
        if r.fieldnames != headers:
            raise ValueError("Unexpected columns")
        groups = {}
        for row in r:
            if None in row or None in row.values():
                raise ValueError("Incomplete observation")
            groups.setdefault(row["pair"], []).append(row)
        return groups


def analyze(angles, phase):
    a = records(angles, COLUMNS)
    b = records(phase, PHASE)
    if not a or a.keys() != b.keys() or any(len(v) != 1 for v in a.values()):
        raise ValueError("Need one angle record per phase pair")
    return {
        "angle_sha": sha(angles.read_bytes()),
        "phase_sha": sha(phase.read_bytes()),
        "observations": {k: combine(v[0], b[k]) for k, v in a.items()},
    }


def report():
    # Hirt et al. (2010), Tables 1, 3, 4 and paragraph 44. No individual samples.
    arc = 800.0
    scale = arc * ARCSEC / R
    days = {}
    for day, n, rms, corrected, span in (
        ("2008-08-25", 186, 0.31, 0.22, None),
        ("2008-08-27", 373, 0.44, 0.23, None),
        ("2008-08-30", 369, 0.71, 0.41, None),
        ("2008-09-03", 538, 0.36, 0.17, [-2.0, 1.0]),
        ("2008-09-09", 521, 0.45, 0.42, [-3.5, 13.0]),
    ):
        r = {
            "epochs": n,
            "rms_difference": rms,
            "centered_rms": corrected,
            "estimated_precision_arcsec": scale * corrected / math.sqrt(2),
        }
        if span:
            x = [1 - k for k in reversed(span)]
            r.update(
                published_k=span,
                sum_excess_arcsec=[v * scale for v in x],
                outside_ppm_km=[(v - 1) * 1e9 / R for v in x],
                inverse_ppm_km=[(v + 1) * 1e9 / R for v in x],
            )
        days[day] = r
    return {
        "doi": "10.1029/2010JD014067",
        "approx_arc_m": arc,
        "unit_arcsec": scale,
        "epochs": sum(r["epochs"] for r in days.values()),
        "days": days,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("angles", type=Path)
    cli.add_argument("phase", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    save(args.output, analyze(args.angles, args.phase))
