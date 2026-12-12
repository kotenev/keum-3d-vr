"""Sensitivity to the conversion from limb transit times to angular radius."""

import math
from datetime import date

import numpy as np

from experiments.persistent import save

from . import ROOT, disk


def theta(z, q):
    return z - math.asin(q * math.sin(z))


def factor(z, q):
    # A radius inferred with the unperturbed angular rate is multiplied
    # by d(theta)/dz. This cancels d(z) to first order in q.
    return 1 / math.sqrt(1 - (q * math.sin(z)) ** 2)


def report():
    radii = disk.load()
    shifts = {30: {}, 60: {}}
    for line in disk.FILE.read_text().splitlines():
        if line.startswith("#Table"):
            angle = 30 if "table3" in line else 60
        if line.startswith("recno"):
            header = line.split()
        if line.lstrip()[:1].isdigit():
            r = dict(zip(header, line.split("\t"), strict=True))
            if r["Y"].strip():
                shifts[angle][date.fromisoformat(r["Date"])] = float(r["Y"])
    days = sorted(shifts[30].keys() & shifts[60].keys())
    if days != sorted(d for d in radii[30].keys() & radii[60].keys() if radii[30][d] and radii[60][d]):
        raise ValueError("Mismatched transits")
    summary, _ = disk.report()
    q = summary["q"]
    a, b = map(math.radians, (30, 60))
    for z in (a, b):
        h = 1.0e-5
        speed = (theta(z + h, q) - theta(z - h, q)) / (2 * h)
        np.testing.assert_allclose(speed / disk.distance(math.degrees(z), q), factor(z, q), rtol=1.0e-10)
    r, s = np.array([[radii[z][d] for d in days] for z in (30, 60)])
    expected = s * (factor(a, q) / factor(b, q) - 1)
    y = np.array([shifts[30][d] - shifts[60][d] for d in days])
    gap = abs(np.diff(summary["angular_shift_arcsec"])[0])
    # No assumption about sign convention of Y or independence of the two channels.
    return {
        "paired": len(days),
        "rate_prediction": expected.mean(),
        "rate_mae": abs(r - s - expected).mean(),
        "y_mean": y.mean(),
        "y_range": [y.min(), y.max()],
        "shift_gap": gap,
        "minimum_compensation": gap - abs(y.mean()),
    }


if __name__ == "__main__":
    result = report()
    save(ROOT / "timing.json", result)
    print(result)
