"""Compare the coupled maps, independently solve the cell enthalpy equation."""

from itertools import pairwise
from unittest.mock import patch

import numpy as np
from scipy.optimize import brentq

from experiments.discrimination.solar import as_csv
from experiments.diurnal.moist import LF, LV, capacity
from experiments.equilibrium import mesh, refinement
from experiments.persistent import save
from experiments.seasonal.cloud import distribution

from . import ROOT, clouds
from .sun import ASSETS

CSV = ASSETS / "bench-cloud.csv"
HORIZONTAL = ASSETS / "bench-horizontal.csv"


def scalar():
    rng = np.random.default_rng(20261212)
    t = rng.uniform(207, 299, (40, 6))
    dz = np.full(6, 2500.0)
    heat = 2.4e6 * np.exp(-np.arange(6) / 3)
    sat, _ = capacity(t, dz)
    gas = np.minimum(sat * rng.uniform(0.25, 1.75, t.shape), 5.0)
    liquid = rng.uniform(0.0, 0.05, t.shape)
    ice = rng.uniform(0.0, 0.03, t.shape)
    gas[0] = liquid[0] = ice[0] = 0
    total = gas + liquid + ice
    energy = heat * t + LV * gas - LF * ice
    trial = [clouds.partition(t, gas, liquid, ice, dz, heat, 0.2, fine=v) for v in (120, 240, 480, 960)]
    result = trial[1]
    a, b, c, d, e = result
    np.testing.assert_allclose(b + c + d, total, atol=1.0e-14, rtol=1.0e-14)
    np.testing.assert_allclose(heat * a + LV * b - LF * d, energy, atol=1.0e-6, rtol=0.0)
    if min(b.min(), c.min(), d.min(), e.min()) < 0 or e.max() > 1:
        raise ArithmeticError("Negative phase")
    mass, offset, depth = clouds.samples(20, 240)
    ref = np.zeros_like(result)
    for i, j in np.ndindex(t.shape):

        def evaluate(v, i=i, j=j):
            temp = v + offset[j]
            s, f = capacity(temp, depth[j])
            cond, frac = distribution(mass[j] * total[i, j], s, 0.2)
            return v, total[i, j] - cond.sum(), cond @ (1 - f), cond @ f, mass[j] @ frac

        def residual(v, i=i, j=j, evaluate=evaluate):
            _, vap, _, frozen, _ = evaluate(v)
            return heat[j] * v + LV * vap - LF * frozen - energy[i, j]

        ref[:, i, j] = evaluate(brentq(residual, 167.0, 322.0))
    err = abs(ref - np.array(result)).max((1, 2))
    if err.max() > 2.0e-5:
        raise ArithmeticError(err)
    return {
        "cells": t.size,
        "max_abs": err.tolist(),
        "change_K": [abs(x[0] - y[0]).mean() for x, y in pairwise(trial)],
        "max_water": abs(b + c + d - total).max(),
        "max_heat": abs(heat * a + LV * b - LF * d - energy).max(),
    }


def report():
    baseline = refinement.report(radiation=False)[0]
    with patch.object(mesh, "FOLDER", clouds.FOLDER):
        new = refinement.report(radiation=False)[0]
    rows = []
    for a, b in zip(baseline["metrics"], new["metrics"], strict=True):
        if any(a[k] != b[k] for k in ("kind", "hours", "path", "pair", "start", "end")):
            raise ValueError("Grid mismatch")
        row = b.copy()
        for key in ("cloud_l1", "cloud_pooled", "ozone_l1", "toa_aligned", "precip"):
            row["previous_" + key] = a[key]
        rows.append(row)
    result = {"solver": scalar(), "daily": new["daily"]}
    for kind in mesh.KINDS:
        result[kind] = {}
        for path in mesh.PATHS:
            items = [v for v in rows if v["kind"] == kind and v["path"] == path and v["hours"] == 24]
            x = [r["cloud_l1"] for r in items]
            result[kind][path] = {
                "current": x,
                "previous": [r["previous_cloud_l1"] for r in items],
                "decreasing": all(a > b for a, b in pairwise(x)),
            }
    return result, as_csv(rows)


def horizontal():
    rows = []
    with patch.object(mesh, "FOLDER", clouds.FOLDER):
        for kind in mesh.KINDS:
            for h in mesh.HOURS:
                cells = {n: refinement.load((n, 40, 450), kind, h) for n in range(4, 25, 4)}
                for start, end in [*pairwise(cells), *((n, 24) for n in range(4, 20, 4)), (8, 16)]:
                    rows.append(
                        dict(
                            kind=kind,
                            hours=h,
                            start=start,
                            end=end,
                            **refinement.distance(cells[start], cells[end]),
                        )
                    )
    return as_csv(rows)


if __name__ == "__main__":
    result, csv = report()
    save(ROOT / "resolution.json", result)
    with CSV.open("x") as f:
        f.write(csv)
    with HORIZONTAL.open("x") as f:
        f.write(horizontal())
