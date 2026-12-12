"""Global monthly and exploratory spatial comparisons to independent MSR-2 data."""

from pathlib import Path

import numpy as np

from experiments.contrast import history
from experiments.discrimination.ozone import history as direct
from experiments.discrimination.solar import as_csv
from experiments.persistent import save
from experiments.seasonal.mesh import KINDS

from . import ROOT, ledger, satellite
from .refinement import area

MONTHS = np.array([31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31])
EDGES = np.r_[0, MONTHS.cumsum()]
CSV = Path("mkdocs/assets/equilibrium-months-2026-12-12.csv")
MAPS = Path("mkdocs/assets/equilibrium-regions-2026-12-12.csv")


def remap(v):
    """Split latitude cells at parent edges, counting each pole cap once."""
    if v.shape != (361, 720):
        raise ValueError("Invalid spatial shape")
    edges = np.r_[-90.0, np.arange(-89.75, 90.0, 0.5), 90.0]
    bands = np.linspace(-90.0, 90.0, 5)
    y = np.sin(np.deg2rad(edges))
    z = np.sin(np.deg2rad(bands))
    overlap = np.maximum(0.0, np.minimum(z[1:, None], y[1:]) - np.maximum(z[:-1, None], y[:-1]))
    lon = -179.5 + np.arange(720) * 0.5
    index = ((lon + 1.25) % 360 // 45).astype(int)
    out = overlap @ v / np.diff(z)[:, None]
    means = np.stack([out[:, index == j].mean(1) for j in range(8)], 1).ravel()
    np.testing.assert_allclose(
        means @ area(4), satellite.weights() @ v.mean(1), rtol=1.0e-13, atol=1.0e-13
    )
    return means


def climatology():
    missing, low, maps = [], [], []
    for key in satellite.KEYS:
        v = satellite.field(key)
        missing.append(satellite.weights() @ (v == 0).mean(1))
        low.append(satellite.weights() @ v.mean(1))
        maps.append(remap(v))
    lo = np.array(low).reshape(-1, 12)
    coverage = np.array(missing).reshape(-1, 12)
    good = (coverage == 0).all(1)
    if not good.any():
        raise ValueError("No complete calendar years")
    mean = lo[good].mean(0)
    spatial = np.array(maps).reshape(-1, 12, 32)[good].mean(0)
    np.testing.assert_allclose(spatial @ area(4), mean)
    all_complete = np.nanmean(np.where(coverage > 0, np.nan, lo), 0)
    data = {
        "years": (np.arange(2015, 2025)[good]).tolist(),
        "incomplete": int((coverage > 0).sum()),
        "max_missing": coverage.max(),
        "all_complete": all_complete.tolist(),
        "minimum": lo.mean(0).tolist(),
        "maximum": (lo + 1000 * coverage).mean(0).tolist(),
        "annual": mean @ MONTHS / 365.0,
        "mean": mean.tolist(),
    }
    return data, spatial


def monthly(v):
    if v.shape != (365,) or not np.isfinite(v).all():
        raise ValueError("Expected 365 daily values")
    return np.add.reduceat(v, EDGES[:-1]) / MONTHS


def measure(series, data):
    model = monthly(series)
    ref = np.array(data["mean"])
    delta = model - ref
    lo, hi = np.array(data["minimum"]), np.array(data["maximum"])
    return {
        "mae": abs(delta).mean(),
        "mean_bias": delta.mean(),
        "centered_mae": abs(delta - delta.mean()).mean(),
        "rmse": np.sqrt(np.mean(delta**2)),
        "first91_mae": abs(series[:91] - np.repeat(ref, MONTHS)[:91]).mean(),
        "full_months_mae": abs(model - np.array(data["all_complete"])).mean(),
        "minimum_mae": np.maximum(0.0, np.maximum(lo - model, model - hi)).mean(),
        "maximum_mae": np.maximum(abs(model - lo), abs(model - hi)).mean(),
        "monthly": model.tolist(),
        "rest_mae": abs(delta[3:]).mean(),
    }


def report():
    data, spatial = climatology()
    rows = [
        {"month": i + 1, "MSR2": v, "low": data["minimum"][i], "high": data["maximum"][i]}
        for i, v in enumerate(data["mean"])
    ]
    regions = []
    result = {"reference": data}
    for k in KINDS:
        _, h, _, _, _, maps = ledger.trace(k)
        main = direct(history.ARCHIVE / k)
        models = {"limited": h[:, 1, 0], "original": main[1095:1460, 1, 0]}
        for label, series in models.items():
            name = k + "_" + label
            result[name] = measure(series, data)
            for i, v in enumerate(result[name]["monthly"]):
                rows[i][name] = v
        # Diagnostic only. Nearest stored endpoint to the middle of the
        # calendar month is one daily snapshot, not a time-averaged map.
        for i, v in enumerate(spatial):
            day = min(maps, key=lambda d: abs(d - 0.5 * (EDGES[i] + EDGES[i + 1])))
            for j, (obs, model, w) in enumerate(zip(v, maps[day], area(4), strict=True)):
                regions.append(
                    {
                        "kind": k,
                        "month": i + 1,
                        "day": day + 1095,
                        "lat": -67.5 + j // 8 * 45,
                        "lon": (21.25 + j % 8 * 45 + 180) % 360 - 180,
                        "weight": w,
                        "MSR2": obs,
                        "model": model,
                    }
                )
        result[k + "_limited"]["map_mae"] = (
            sum(r["weight"] * abs(r["model"] - r["MSR2"]) for r in regions if r["kind"] == k) / 12
        )
        result[k + "_years"] = [
            measure(main[365 * y : 365 * (y + 1), 1, 0], data)["mae"] for y in range(4)
        ]
    for label in ("limited", "original"):
        a, b = [np.array(result[k + "_" + label]["monthly"]) for k in KINDS]
        ref = np.array(data["mean"])
        gap = abs(a - ref) - abs(b - ref)
        result[label + "_contrast"] = {
            "mean": gap.mean(),
            "wins": int((gap < 0).sum()),
            "gap": gap.tolist(),
        }
    return result, as_csv(rows), as_csv(regions)


if __name__ == "__main__":
    result, csv, regions = report()
    save(ROOT / "comparison.json", result)
    for path, text in ((CSV, csv), (MAPS, regions)):
        with path.open("x") as f:
            f.write(text)
