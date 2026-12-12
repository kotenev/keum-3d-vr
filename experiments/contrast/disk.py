"""Same-date comparison of Santiago's two reduced solar semidiameters."""

import math
from datetime import date
from pathlib import Path

import numpy as np
from scipy.optimize import brentq

from experiments.concavity.trajectory import bent
from experiments.continuum.medium import FIT
from experiments.discrimination.solar import as_csv
from experiments.persistent import read, save, sha

from . import ROOT

FILE = ROOT / "santiago.tsv"
CSV = Path("mkdocs/assets/contrast-sun-2026-12-12.csv")
ARC = 180 * 3600 / math.pi
DOI = "10.26093/cds/vizier.33750614"


def load():
    tables = {30: {}, 60: {}}
    ids = {30: set(), 60: set()}
    angle = None
    for line in FILE.read_text().splitlines():
        if line.startswith("#Table"):
            angle = {"J_A_A_375_614_table3:": 30, "J_A_A_375_614_table4:": 60}[line.split()[1]]
        if line.startswith("recno"):
            header = line.split()
        if not line.strip() or not line.lstrip()[0].isdigit():
            continue
        r = dict(zip(header, line.split("\t"), strict=True))
        d = date.fromisoformat(r["Date"])
        if (d - date(1858, 11, 17)).days != int(float(r["MJD"])):
            raise ValueError("Inconsistent observation dates")
        t = tables[angle]
        if d in t or int(r["recno"]) in ids[angle]:
            raise ValueError("Nonunique or missing row")
        ids[angle].add(int(r["recno"]))
        radius = r["DSun"].strip()
        if radius and not 900 < float(radius) < 1000:
            raise ValueError("Radius outside table range")
        t[d] = float(radius) if radius else None
    if list(map(len, tables.values())) != [568, 1106] or DOI not in FILE.read_text():
        raise ValueError("Incomplete catalogue")
    return tables


def distance(z, q):
    """Observer to virtual center, in units of its distance from the origin."""
    if not 0 <= q < 1 or not 0 <= z <= 90:
        raise ValueError("Invalid ray")
    a = math.radians(z)
    return math.sqrt(1 - (q * math.sin(a)) ** 2) - q * math.cos(a)


def predict(radius60, q):
    # The tabulated radii are already reduced to one AU. Treat the
    # reduction as common to a date, using the small-angle ratio.
    return radius60 * (distance(60, q) / distance(30, q) - 1.0)


def report():
    t = load()
    q = read(FIT.name, FIT.parent)["kq"][1]
    shifts = []
    for z in (30, 60):
        angle = math.radians(z)
        delta = math.asin(q * math.sin(angle))
        np.testing.assert_allclose(
            bent(math.cos(angle - delta), 1.0, q), math.cos(angle), atol=2e-15, rtol=0.0
        )
        shifts.append(ARC * delta)
    days = sorted(d for d in t[30].keys() & t[60].keys() if t[30][d] and t[60][d])
    if len(days) != 379:
        raise ValueError("Matched dates")
    a, b = np.array([[t[z][d] for d in days] for z in (30, 60)])
    diff = a - b
    expected = predict(b, q)
    groups = sorted({d.year for d in days})
    years = {str(y): float(np.mean([x for d, x in zip(days, diff) if d.year == y])) for y in groups}
    # Resample entire observing years to keep within-year correlations.
    indices = np.random.default_rng(20261212).integers(len(groups), size=(20000, len(groups)))
    counts = np.array([sum(d.year == y for d in days) for y in groups])
    sums = counts * np.array(list(years.values()))
    boot = sums[indices].sum(1) / counts[indices].sum(1)
    bounds = {}
    for offset in (1.0, 2.0, 5.0, 10.0):
        target = diff.mean() + offset
        bounds[str(offset)] = (
            brentq(lambda p, target=target: predict(b.mean(), p) - target, 0.0, 0.5)
            if target >= 0
            else None
        )
    rows = [
        {"date": d.isoformat(), "radius30": u, "radius60": v, "observed": x, "expected": y}
        for d, u, v, x, y in zip(days, a, b, diff, expected)
    ]
    return {
        "doi": DOI,
        "source": sha(FILE.read_bytes()),
        "q": q,
        "rows": [len(t[z]) for z in t],
        "valid": [sum(x is not None for x in t[z].values()) for z in t],
        "paired": len(days),
        "observed": diff.mean(),
        "observed_range": [diff.min(), diff.max()],
        "positive": int((diff > 0).sum()),
        "mean_by_year": years,
        "interval": np.quantile(boot, [0.025, 0.975]).tolist(),
        "angular_shift_arcsec": shifts,
        "expected": expected.mean(),
        "bias_required": (expected - diff).mean(),
        "max_q_by_bias": bounds,
        "projected_mae": abs(diff - expected).mean(),
        "equal_mae": abs(diff).mean(),
    }, as_csv(rows)


if __name__ == "__main__":
    result, csv = report()
    save(ROOT / "disk.json", result)
    with CSV.open("x") as f:
        f.write(csv)
    print(result)
