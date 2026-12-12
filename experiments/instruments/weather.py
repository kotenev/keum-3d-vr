"""Indirect 633 nm estimate. Never export inferred values as optical observations."""

import argparse
import csv
import json
from datetime import datetime, timedelta
from math import isfinite, log, log1p
from pathlib import Path

R = 6370998.0
KEYS = [
    "utc",
    "site",
    "h_m",
    "rise_m",
    "height_bound_m",
    "low_id",
    "high_id",
    "low_kPa",
    "low_C",
    "low_RH",
    "high_kPa",
    "high_C",
    "high_RH",
    "p_error_kPa",
    "t_error_C",
    "rh_error",
    "formula_ppm",
]


def index(p, t, rh):
    if not (50 <= p <= 120 and 0 <= t <= 35 and 0 <= rh <= 100):
        raise ValueError("Outside NIST B1 range (kPa, C, %). Check units and error bounds.")
    return 1 + 7.86e-4 * p / (273 + t) - 1.5e-11 * rh * (t * t + 160)


def measure(vals, errors):
    p, t, rh = vals
    dp, dt, dr, dn = errors
    mid = index(p, t, rh)
    low = index(p - dp, t + dt, max(0, rh - dr)) - dn * 1e-6
    high = index(p + dp, t - dt, min(100, rh + dr)) + dn * 1e-6
    if low <= 0 or not low <= mid <= high:
        raise ValueError("Check limits")
    return mid, low, high


def process(path):
    out = []
    last = None
    with path.open(encoding="utf-8-sig", newline="") as stream:
        r = csv.DictReader(stream)
        if r.fieldnames != KEYS:
            raise ValueError("Use weather.csv headers")
        for row in r:
            if None in row or not all(v and v.strip() for v in row.values()):
                raise ValueError("Incomplete record")
            dt = datetime.fromisoformat(row["utc"])
            ids = [row[k].strip() for k in ("low_id", "high_id")]
            if dt.utcoffset() != timedelta(0) or (last and dt <= last) or ids[0] == ids[1]:
                raise ValueError("Use increasing UTC and two different devices")
            last = dt
            vals = [float(row[k]) for k in KEYS[2:5] + KEYS[7:]]
            h, d, e = vals[:3]
            errors = vals[9:]
            if (
                not all(map(isfinite, vals))
                or min(errors) <= 0
                or not (-500 <= h <= 5000 and 0 < 2 * e < d <= 2000)
            ):
                raise ValueError("Invalid baseline or errors")
            a = measure(vals[3:6], errors)
            b = measure(vals[6:9], errors)
            limits = [1e9 * log(y / x) / z for x in a[1:] for y in b[1:] for z in (d - 2 * e, d + 2 * e)]
            out.append(
                {
                    "utc": row["utc"],
                    "site": row["site"],
                    "low_high": ids,
                    "estimate_ppm_km": 1e9 * log(b[0] / a[0]) / d,
                    "scenario_ppm_km": [min(limits), max(limits)],
                    "target_ppm_km": 2e9 * log1p(d / (R - h - d)) / d,
                }
            )
    if not out:
        raise ValueError("Empty weather log")
    return {"method": "INDIRECT NIST B1 at 633 nm. Sensitivity scenario only.", "rows": out}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("log", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    text = json.dumps(process(args.log), ensure_ascii=False, indent=2, allow_nan=False)
    with args.output.open("x", encoding="utf-8") as f:
        f.write(text + "\n")
