"""Analyze simultaneous paired measurements of absolute refractive index at 633 nm."""

import argparse
import csv
from datetime import datetime, timedelta
from math import isfinite, log, log1p
from pathlib import Path

from . import ASSETS
from .iofiles import save, sha

TEMPLATE = ASSETS / "returnmap-field.csv"
HEADER = [
    "utc",
    "site",
    "lower_meter",
    "upper_meter",
    "h_m",
    "rise_m",
    "height_bound_m",
    "n_low",
    "n_high",
    "index_bound_ppm",
    "drift_bound_ppm",
]
R = 6370998.0


def analyze(path):
    records = []
    used = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != HEADER:
            raise ValueError("Expected paired index template")
        for r in reader:
            if None in r or any(not v or not v.strip() for v in r.values()):
                raise ValueError("Missing data")
            stamp = datetime.fromisoformat(r["utc"])
            site, a, b = [r[k].strip() for k in HEADER[1:4]]
            if stamp.utcoffset() != timedelta(0) or stamp in used or a == b:
                raise ValueError("Check UTC and meters")
            used.add(stamp)
            vals = [float(r[k]) for k in HEADER[4:]]
            h, d, e, x, y, u, v = vals
            if (
                not all(map(isfinite, vals))
                or not -500 <= h <= 5000
                or not 0 < 2 * e < d <= 2000
                or not (1 < x < 1.01 and 1 < y < 1.01 and 0 < u < 1000 and v >= 0)
            ):
                raise ValueError("Invalid absolute indices or bounds")
            err = u * 1.0e-6
            center = log(y / x)
            lo = log((y - err) / (x + err)) - v * 1.0e-6
            hi = log((y + err) / (x - err)) + v * 1.0e-6
            records.append((stamp, site, a, b, h, d, e, center, lo, hi))
    if len(records) < 6 or len(records) % 2:
        raise ValueError("Need three or more complete swaps")
    results = []
    for first, second in zip(records[::2], records[1::2], strict=True):
        t, site, a, b, h, d, e, *_ = first
        if (
            first[1:7] != records[0][1:7]
            or second[1:7] != (site, b, a, h, d, e)
            or not timedelta(0) < second[0] - t <= timedelta(minutes=30)
            or (results and t <= results[-1][0])
        ):
            raise ValueError("Check order, timing, site, baseline and swap")
        mean, low, high = [(x + y) * 0.5 for x, y in zip(first[7:], second[7:], strict=True)]
        interval = [q * 1.0e9 / z for q in (low, high) for z in (d - 2 * e, d + 2 * e)]
        # Enclose the average inverse-square gradient using the endpoint derivatives.
        floor, ceiling = 2.0e9 / (R - h + e), 2.0e9 / (R - h - d - e)
        results.append(
            (
                second[0],
                {
                    "begin": t.isoformat(),
                    "end": second[0].isoformat(),
                    "gradient_ppm_km": mean * 1.0e9 / d,
                    "bounds": [min(interval), max(interval)],
                    "required": 2.0e9 * log1p(d / (R - h - d)) / d,
                    "required_enclosure": [floor, ceiling],
                    "disjoint": max(interval) < floor or min(interval) > ceiling,
                    "swap_half_difference_ppm": abs(first[7] - second[7]) * 5.0e5,
                },
            )
        )
    return {
        "sha256": sha(path.read_bytes()),
        "site": site,
        "meters": [a, b],
        "height_m": h,
        "rise_m": d,
        "swaps": [r for _, r in results],
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("observations", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    save(args.output, analyze(args.observations))
