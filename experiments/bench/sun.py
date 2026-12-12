"""Plan passive projections and compare two frozen solar models with bounded data."""

import argparse
import csv
from datetime import UTC, date, datetime, timedelta
from math import atan, degrees, isfinite, radians, tan
from pathlib import Path

from astronomy.ephemeris import horizontal, sun_equatorial
from experiments.continuum.medium import FIT
from experiments.discrimination.solar import as_csv
from experiments.equilibrium.shadow import sight
from experiments.persistent import read, save, sha

COLUMNS = [
    "id",
    "time_utc",
    "latitude_deg",
    "longitude_deg",
    "height_mm",
    "near_mm",
    "far_mm",
    "height_bound_mm",
    "radial_bound_mm",
    "level_bound_arcmin",
    "clock_bound_s",
    "sky_bound_arcmin",
    "calibration",
]
ASSETS = Path("mkdocs/assets")
TEMPLATE = ASSETS / "bench-sun.csv"
PLAN = ASSETS / "bench-plan.csv"


def models():
    return {"outside": 0.0, "inverse": read(FIT.name, FIT.parent)["kq"][1]}


def theta(t, lat, lon):
    if t.utcoffset() != timedelta(0) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Check UTC and site coordinates")
    return 90 - horizontal(*sun_equatorial(t), t, lat, lon)[0]


def radius(h, z):
    return h * tan(radians(z))


def plan(day, lat, lon, h=1000.0):
    if not isfinite(h) or h <= 0:
        raise ValueError("Positive height required")
    frozen = models()
    rows = []
    for minute in range(0, 1440, 5):
        t = datetime(day.year, day.month, day.day, tzinfo=UTC) + timedelta(minutes=minute)
        z = theta(t, lat, lon)
        if not 30 <= z <= 60:
            continue
        row = {
            "plan_utc": t.isoformat(),
            "latitude_deg": lat,
            "longitude_deg": lon,
            "height_mm": h,
            "zenith_deg": z,
        }
        for k, q in frozen.items():
            for edge, limb in zip(("near", "center", "far"), (16, 0, -16)):
                row[k + "_" + edge + "_mm"] = radius(h, sight(z, q, limb))
        row["separation_mm"] = row["inverse_center_mm"] - row["outside_center_mm"]
        rows.append(row)
    if not rows:
        raise ValueError("No 30–60 degree zenith window this UTC day. Try another date.")
    return as_csv(rows)


def observation(row):
    t = datetime.fromisoformat(row["time_utc"])
    values = [float(row[k]) for k in COLUMNS[2:-1]]
    lat, lon, h, a, b, dh, dr, level, clock, sky = values
    if (
        not all(map(isfinite, values))
        or not row["calibration"].strip()
        or not row["id"].strip()
        or not (h > dh > 0 and b > a > dr > 0 and b - a > 2 * dr and min(level, clock, sky) > 0)
    ):
        raise ValueError("Check calibration, edges and nonzero bounds")
    z = theta(t, lat, lon)
    if not 30 <= z <= 60:
        raise ValueError("Outside planned zenith range")

    def center(d):
        return (
            30 * degrees(atan((a + d * dr) / (h - d * dh)) + atan((b + d * dr) / (h - d * dh)))
            + d * level
        )

    lo, hi = center(-1), center(1)
    # Check angular diameter against a broad 30–34 arcmin range with edge error.
    # Bound height dependence via separate endpoint intervals.
    diam = [
        60 * degrees(atan((b + d * dr) / (h - d * dh)) - atan((a - d * dr) / (h + d * dh)))
        for d in (-1, 1)
    ]
    if diam[0] > 34 or diam[1] < 30:
        raise ValueError("Check image diameter, alignment and edge calibration")
    # 0.26 arcmin/s allowance for solar motion. sky includes ephemeris,
    # location, local vertical, disk-centering and remaining refraction errors.
    uncertainty = (sky + 0.26 * clock) / 60
    if uncertainty >= 5:
        raise ValueError("Check clock and sky error")
    result = {"time_utc": t.isoformat(), "observed_arcmin": [lo, hi], "diameter_arcmin": diam}
    for k, q in models().items():
        lower = 60 * sight(z - uncertainty, q, 0, 2.0)
        upper = 60 * sight(z + uncertainty, q, 0, 0.0)
        result[k] = {
            "predicted_arcmin": [lower, upper],
            "residual_arcmin": [lo - upper, hi - lower],
            "compatible": bool(max(lo, lower) <= min(hi, upper)),
        }
    return result


def analyze(path):
    results = {}
    seen = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        r = csv.DictReader(stream)
        if r.fieldnames != COLUMNS:
            raise ValueError("Incorrect headers")
        for row in r:
            if None in row or None in row.values():
                raise ValueError("Incomplete observation")
            data = observation(row)
            site = (float(row["latitude_deg"]), float(row["longitude_deg"]), data["time_utc"])
            if row["id"] in results or site in seen:
                raise ValueError("Duplicate observation")
            seen.add(site)
            results[row["id"]] = data
    if not results:
        raise ValueError("Empty observations")
    return {"sha256": sha(path.read_bytes()), "q": models(), "observations": results}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="action", required=True)
    planner = sub.add_parser("plan")
    planner.add_argument("day", type=date.fromisoformat)
    planner.add_argument("lat", type=float)
    planner.add_argument("lon", type=float)
    planner.add_argument("output", type=Path)
    planner.add_argument("--height", type=float, default=1000.0)
    reducer = sub.add_parser("reduce")
    reducer.add_argument("input", type=Path)
    reducer.add_argument("output", type=Path)
    sub.add_parser("templates")
    args = cli.parse_args()
    if args.action == "reduce":
        save(args.output, analyze(args.input))
    elif args.action == "templates":
        with TEMPLATE.open("x") as f:
            f.write(",".join(COLUMNS) + "\n")
        with PLAN.open("x") as f:
            f.write(plan(date(2027, 6, 21), 55.7558, 37.6173))
    else:
        content = plan(args.day, args.lat, args.lon, args.height)
        with args.output.open("x") as f:
            f.write(content)
