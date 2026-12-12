"""Estimate a log-index difference with calibrated, synchronized sensor swaps."""

import argparse
import csv
import math
from datetime import datetime
from pathlib import Path

from experiments.persistent import save, sha
from experiments.validation.interferometer import COLUMNS as ORIGINAL
from experiments.validation.interferometer import assess, interval

COLUMNS = ["sequence", "instrument", *ORIGINAL]
TEMPLATE = Path("mkdocs/assets/stability-swap.csv")


def reduce_cycle(rows):
    if len(rows) != 8 or len({r["sequence"] for r in rows}) != 1 or not rows[0]["sequence"].strip():
        raise ValueError("Four pairs required")
    if len({r["channel"] for r in rows}) != 1:
        raise ValueError("Different wavelengths")
    pairs = {}
    for row in rows:
        pairs.setdefault(row["pair"], []).append(row)
    if len(pairs) != 4:
        raise ValueError("Four pair IDs required")
    pairs = sorted(pairs.values(), key=lambda pair: datetime.fromisoformat(pair[0]["time_utc"]))
    dates = []
    sequence = []
    levels = set()
    results = []
    for pair in pairs:
        info = assess(pair)
        dates.append(datetime.fromisoformat(pair[0]["time_utc"]))
        low, high = sorted(pair, key=lambda r: float(r["height_m"]))
        levels.add(tuple(interval(r)[:2] for r in (low, high)))
        sequence.append((low["instrument"], high["instrument"]))
        results.append(info)
    a, b = sequence[0]
    if (
        not a.strip()
        or not b.strip()
        or a == b
        or sequence != [(a, b), (b, a), (b, a), (a, b)]
        or len(levels) != 1
    ):
        raise ValueError("Require ABBA at fixed heights")
    if len(set(dates)) != 4 or dates[1] - dates[0] != dates[3] - dates[2]:
        raise ValueError("Require symmetric observation times")
    lo, hi = levels.pop()

    def mean_log(key):
        ratios = [r[key] for r in results]
        pad = 32 * math.ulp(max(max(row) for row in ratios))
        return [
            math.fsum(math.log(r[i] + sign * pad) for r in ratios) / 4 for i, sign in enumerate((-1, 1))
        ]

    actual = mean_log("observed")
    expected = mean_log("required")
    heights = (hi[0] - lo[1], hi[1] - lo[0])

    def envelope(values):
        bounds = [1e9 * x / d for x in values for d in heights]
        if not all(map(math.isfinite, bounds)):
            raise ValueError("Numerical overflow")
        return [min(bounds), max(bounds)]

    return {
        "observed_ppm_km": envelope(actual),
        "required_ppm_km": envelope(expected),
        "classification": "below"
        if actual[1] < expected[0]
        else "above"
        if actual[0] > expected[1]
        else "unresolved",
        "start": dates[0].isoformat(),
        "end": dates[3].isoformat(),
        "channel": rows[0]["channel"],
    }


def analyze(path):
    groups = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        r = csv.DictReader(stream)
        if r.fieldnames != COLUMNS:
            raise ValueError("Invalid columns")
        for row in r:
            if None in row or None in row.values():
                raise ValueError("Incomplete record")
            groups.setdefault(row["sequence"], []).append(row)
    if not groups:
        raise ValueError("No direct observations")
    return {"source": sha(path.read_bytes()), "cycles": {k: reduce_cycle(v) for k, v in groups.items()}}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("input", type=Path)
    cli.add_argument("output", type=Path)
    opt = cli.parse_args()
    save(opt.output, analyze(opt.input))
