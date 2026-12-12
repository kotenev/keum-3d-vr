"""Absolute solar zenith check from independent ground shadows, without a q fit."""

from datetime import UTC, datetime
from math import atan2, cos, degrees, radians, sin, tan
from pathlib import Path

import numpy as np
from scipy.optimize import brentq

from astronomy.ephemeris import horizontal, sun_equatorial
from experiments.continuum.medium import FIT
from experiments.discrimination.solar import as_csv
from experiments.persistent import read, save, sha

from . import ROOT

CSV = Path("mkdocs/assets/equilibrium-shadows-2026-12-12.csv")
SOURCE = "https://people.it.tamu.edu/~kevinkrisciunas/gnomon.html"
DIGEST = "4bcb4e9190ededfecaf24a8d9978dbf69b404cc2a933df5261970ec06adfb427"
LAT = 30 + 37 / 60 + 14.8 / 3600
LON = -(96 + 20 / 60 + 26.3 / 3600)
# HTML line numbers, date, location, lat, declination, height and shadow in
# mm, shadow error (height error = 1 mm), solar semidiameter in arcminutes.
# Use the four pointed-rod minima together. Separately test ball observations.
DATA = (
    ("112-180", "2006-09-03", "South Bend", 41 + 42.05 / 60, 7.4092, 635.0, 431.3, 0.95, 15.9),
    ("233-255", "2006-11-12", "College Station", LAT, -17.7990, 633.0, 704.99, 1.33, 16.2),
    ("309-348", "2007-09-24", "College Station", LAT, -0.5219, 632.0, 379.8, 1.84, 15.9),
    ("522-553", "2006-12-18", "Rapa Nui", -27 - 9.6 / 60, -23.3997, 636.0, 43.1, 1.3, 16.3),
    ("398-415", "2010-06-21", "College Station", LAT, None, 632.0, 83.59, None, 0.0),
    ("407-415,460-463", "2010-12-21", "College Station", LAT, None, 550.0, 754.5, None, 0.0),
)


def zenith(theta, q):
    if not 0 <= theta < 90 or not 0 <= q < 1:
        raise ValueError("Unphysical illumination")
    return degrees(atan2(sin(radians(theta)), cos(radians(theta)) - q))


def sight(theta, q, limb, scale=1.0):
    # Source approximation for high-elevation refraction, solved implicitly.
    true = zenith(theta, q) - limb / 60
    return brentq(lambda z: z + scale * 60.6 / 3600 * tan(radians(z)) - true, 0.0, 89.0)


def center(date, lat, declination):
    if declination is not None:
        return abs(lat - declination)
    if date == "2010-06-21":
        dt = datetime(2010, 6, 21, 18, 27, tzinfo=UTC)
        return abs(lat - sun_equatorial(dt)[1])
    if date != "2010-12-21":
        raise ValueError(date)
    dt = datetime(2010, 12, 21, 18, 15, tzinfo=UTC)
    return 90 - horizontal(*sun_equatorial(dt), dt, lat, LON)[0]


def report():
    q = read(FIT.name, FIT.parent)["kq"][1]
    rows = []
    for lines, date, site, lat, dec, height, length, error, limb in DATA:
        theta = center(date, lat, dec)
        z = degrees(atan2(length, height))
        row = {
            "site": site,
            "date": date,
            "lines": lines,
            "theta": theta,
            "height": height,
            "observed": length,
            "uncertainty_mm": error,
            "limb_arcmin": limb,
            "apparent_z": z,
        }
        for label, p in (("outside", 0.0), ("inverse", q)):
            predicted = sight(theta, p, limb)
            row[label + "_mm"] = height * tan(radians(predicted))
            row[label + "_residual_mm"] = row[label + "_mm"] - length
            row[label + "_residual_arcmin"] = 60 * (predicted - z)
            if error is not None:
                # Interval for the residual, treating quoted errors as scale
                # choices, not as guaranteed bounds or Gaussian variances.
                lo = 60 * (sight(theta, p, limb, 2) - degrees(atan2(length + error, height - 1)))
                hi = 60 * (sight(theta, p, limb, 0) - degrees(atan2(length - error, height + 1)))
                row[label + "_margin_arcmin"] = max(0.0, lo, -hi)
            else:
                row[label + "_margin_arcmin"] = None
        rows.append(row)
    result = {"url": SOURCE, "sha": DIGEST, "q": q}
    for k in ("outside", "inverse"):
        x = rows[:4]
        result[k] = {
            "mae_mm": np.mean([abs(v[k + "_residual_mm"]) for v in x]),
            "mae_arcmin": np.mean([abs(v[k + "_residual_arcmin"]) for v in x]),
            "margins": [r[k + "_margin_arcmin"] for r in x],
            "ball_residual_mm": [r[k + "_residual_mm"] for r in rows[4:]],
        }
    return result, as_csv(rows)


def check_source(path):
    if sha(path.read_bytes()) != DIGEST:
        raise ValueError("Changed source")
    content = path.read_text()
    for _, _, _, _, _, _, length, _, _ in DATA:
        if str(length) not in content:
            raise ValueError("Check transcribed measurement")


if __name__ == "__main__":
    check_source(Path("build/equilibrium-gnomon.html"))
    result, csv = report()
    save(ROOT / "shadows.json", result)
    with CSV.open("x") as f:
        f.write(csv)
    print(result)
