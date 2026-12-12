"""Frozen IGRA profiles. Temperature, pressure and humidity are observed, n is inferred."""

import argparse
import math
import zipfile
from datetime import date
from pathlib import Path

import numpy as np

from experiments.concavity.refraction import index
from experiments.continuum.medium import R
from experiments.discrimination.solar import as_csv
from experiments.persistent import read, save, sha

from . import ASSETS, ROOT

FOLDER = ROOT / "igra"
CSV = ASSETS / "returnmap-air.csv"
DETAIL = ASSETS / "returnmap-pairs.csv"
TARGETS = (300, 1000)


def freeze(source):
    plan = read("plan.json", ROOT)
    FOLDER.mkdir(exist_ok=False)
    stations = {
        v[:11]: v
        for v in (source.parent / "returnmap-stations.txt").read_text().splitlines()
        if v[:11] in plan["sites"]
    }
    meta = {}
    for site in plan["sites"]:
        raw = (source / (site + ".zip")).read_bytes()
        (FOLDER / (site + ".zip")).write_bytes(raw)
        line = stations[site]
        meta[site] = {
            "station": line[41:71].strip(),
            "height_m": float(line[31:37]),
            "sha": sha(raw),
            "url": plan["base"] + site + plan["archive"],
        }
    save(FOLDER / "sources.json", meta)


def soundings(site, meta, dates):
    path = FOLDER / (site + ".zip")
    if sha(path.read_bytes()) != meta["sha"]:
        raise ValueError(path)
    with zipfile.ZipFile(path) as z:
        if z.namelist() != [site + "-data.txt"]:
            raise ValueError("Unexpected archive")
        with z.open(z.namelist()[0]) as stream:
            for header in stream:
                if header[:12] != ("#" + site).encode():
                    raise ValueError("Station mismatch")
                d = date(int(header[13:17]), int(header[18:20]), int(header[21:23])).isoformat()
                count = int(header[32:36])
                raw = [next(stream) for i in range(count)]
                if dates[0] <= d < dates[1]:
                    yield d, int(header[24:26]), raw


def levels(raw, station, strict):
    def decode(line):
        p, z, t, rh = (
            int(line[9:15]) / 1000,
            int(line[16:21]),
            int(line[22:27]) / 10,
            int(line[28:33]) / 10,
        )
        surface = line[1:2] == b"1"
        inferred = False
        if not strict and surface and z <= -8888 and station > -500:
            z = station
            inferred = True
        if z <= -8888 or not (50 <= p <= 120 and 0 <= t <= 35):
            return None
        if not 0 <= rh <= 100:
            if strict:
                return None
            rh = None
        return z, p, t, rh, inferred

    return [(line[1:2] == b"1", decode(line)) for line in raw]


def pair(decoded, target):
    surface = [v for flag, v in decoded if flag and v is not None]
    if len(surface) != 1:
        return None
    a = surface[0]
    valid = [
        v
        for flag, v in decoded
        if not flag and v is not None and abs(v[0] - a[0] - target) <= target * 0.2 and v[1] < a[1]
    ]
    if not valid:
        return None
    return a, min(valid, key=lambda v: abs(v[0] - a[0] - target))


def bounds(sample):
    _, p, t, _, _ = sample
    # Deliberately allow every humidity, +/- 1 K and 2 hPa, with an
    # additional 1 ppm absolute index allowance. Never clip extrapolations.
    low = index(p - 0.2, t + 1, 100)
    high = index(p + 0.2, t - 1, 0)
    if low is None or high is None:
        return None
    return low - 1.0e-6, high + 1.0e-6


def measure(a, b):
    h = a[0]
    top = b[0]
    dh = top - h
    if dh <= 20:
        raise ValueError("Unresolved heights")
    target = 2.0e9 * math.log1p(dh / (R - top)) / dh
    gradient = None
    if a[3] is not None and b[3] is not None:
        gradient = 1.0e9 * math.log(index(*b[1:4]) / index(*a[1:4])) / dh
    lo = hi = required = None
    if bounds(a) and bounds(b):
        u, v = bounds(a), bounds(b)
        options = [1.0e9 * math.log(y / x) / z for x in u for y in v for z in (dh - 20, dh + 20)]
        lo, hi = min(options), max(options)
        required = 2.0e9 / (R - h + 10)
    return {
        "low_m": h,
        "upper_m": top,
        "height_substituted": a[4],
        "p0_kPa": a[1],
        "p1_kPa": b[1],
        "t0_C": a[2],
        "t1_C": b[2],
        "rh0": a[3],
        "rh1": b[3],
        "gradient": gradient,
        "target": target,
        "scenario_low": lo,
        "scenario_high": hi,
        "required_min": required,
    }


def summarize(rows):
    v = [r["gradient"] for r in rows if r["gradient"] is not None]
    bounded = [r for r in rows if r["scenario_high"] is not None]
    return {
        "pairs": len(rows),
        "with_rh": len(v),
        "median": float(np.median(v)) if v else None,
        "max_gradient": max(v, default=None),
        "negative": sum(x < 0 for x in v),
        "stress_pairs": len(bounded),
        "max_high": max((r["scenario_high"] for r in bounded), default=None),
        "min_target": min((r["required_min"] for r in bounded), default=None),
        "below": sum(r["scenario_high"] < r["required_min"] for r in bounded),
    }


def report():
    plan = read("plan.json", ROOT)
    meta = read("sources.json", FOLDER)
    if set(meta) != set(plan["sites"]):
        raise ValueError("Incomplete campaign")
    details, stations = [], []
    total = 0
    for site, m in meta.items():
        local = {(mode, h): [] for mode in ("strict", "extended") for h in TARGETS}
        count = 0
        for d, hour, raw in soundings(site, m, plan["window_utc"]):
            count += 1
            for mode in ("strict", "extended"):
                decoded = levels(raw, m["height_m"], mode == "strict")
                for target in TARGETS:
                    endpoints = pair(decoded, target)
                    if endpoints:
                        row = dict(
                            site=site,
                            mode=mode,
                            target_m=target,
                            date=d,
                            nominal_hour=hour,
                            **measure(*endpoints),
                        )
                        local[mode, target].append(row)
                        details.append(row)
        total += count
        for (mode, h), lst in local.items():
            stations.append(
                dict(
                    site=site, name=m["station"], mode=mode, target_m=h, profiles=count, **summarize(lst)
                )
            )
    result = {"profiles": total, "sites": len(meta)}
    for mode in ("strict", "extended"):
        for target in TARGETS:
            rows = [r for r in details if r["mode"] == mode and r["target_m"] == target]
            result[f"{mode}_{target}"] = dict(sites=len({r["site"] for r in rows}), **summarize(rows))
    return result, as_csv(stations), as_csv(details)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--freeze", type=Path)
    opt = cli.parse_args()
    if opt.freeze:
        freeze(opt.freeze)
    data, stations, pairs = report()
    print(data)
    save(ROOT / "air.json", data)
    for path, content in ((CSV, stations), (DETAIL, pairs)):
        with path.open("x") as f:
            f.write(content)
