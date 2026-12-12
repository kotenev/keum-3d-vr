"""Audit simultaneous vertical pairs from calibrated local optical-path measurements."""

import argparse
import csv
import math
from datetime import datetime
from pathlib import Path

from experiments.continuum.medium import R
from experiments.persistent import save, sha

COLUMNS = [
    "pair",
    "time_utc",
    "channel",
    "height_m",
    "height_bound_m",
    "length_m",
    "length_bound_m",
    "excess_path_m",
    "path_bound_m",
    "calibration",
]
TEMPLATE = Path("mkdocs/assets/refractometer-template.csv")


def interval(row):
    """Absolute worst-case input bounds. Path excess is corrected against vacuum."""
    h, dh, length, dl, path, dp = (float(row[k]) for k in COLUMNS[3:-1])
    if (
        not all(map(math.isfinite, (h, dh, length, dl, path, dp)))
        or min(dh, dl, dp) < 0
        or length <= dl
        or h + dh >= R
    ):
        raise ValueError("Invalid distance or uncertainty")
    ratios = [1.0 + a / b for a in (path - dp, path + dp) for b in (length - dl, length + dl)]
    if not all(map(math.isfinite, ratios)) or min(ratios) <= 0:
        raise ValueError("Invalid phase index")
    return h - dh, h + dh, min(ratios), max(ratios)


def assess(pair):
    if len(pair) != 2 or len({r["pair"] for r in pair}) != 1 or not pair[0]["pair"].strip():
        raise ValueError("Exactly two levels per pair")
    if len({r["channel"] for r in pair}) != 1 or any(r["channel"] not in ("633", "1542") for r in pair):
        raise ValueError("Use one common phase wavelength in nm")
    if not all(r["calibration"].strip() for r in pair):
        raise ValueError("Missing calibration reference")
    dates = [datetime.fromisoformat(r["time_utc"]) for r in pair]
    if dates[0] != dates[1] or any(
        t.utcoffset() is None or t.utcoffset().total_seconds() != 0 for t in dates
    ):
        raise ValueError("Use the same UTC integration interval midpoint")
    lo, hi = sorted(map(interval, pair))
    if lo[1] >= hi[0]:
        raise ValueError("Heights must be resolved")
    observed = [hi[2] / lo[3], hi[3] / lo[2]]
    required = [((R - lo[1]) / (R - hi[0])) ** 2, ((R - lo[0]) / (R - hi[1])) ** 2]
    # Pad the outer ends against rounding in the few floating-point operations.
    pad = 32 * math.ulp(max(*required, *observed))
    if observed[1] + pad < required[0]:
        status = "below"
    elif required[1] + pad < observed[0]:
        status = "above"
    else:
        status = "unresolved"
    return {"observed": observed, "required": required, "classification": status}


def analyze(path):
    groups = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != COLUMNS:
            raise ValueError("Unexpected columns")
        for r in reader:
            if None in r or None in r.values():
                raise ValueError("Incomplete record")
            groups.setdefault(r["pair"], []).append(r)
    if not groups:
        raise ValueError("No measurements")
    return {"source": sha(path.read_bytes()), "pairs": {k: assess(v) for k, v in groups.items()}}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("input", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    save(args.output, analyze(args.input))
