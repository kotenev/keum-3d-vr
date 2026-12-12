"""Integrity checks and independent reductions of the saved atmospheric fields."""
import argparse
import json
from pathlib import Path
import numpy as np
from experiments.coupled import ROOT as OLD
from . import ROOT, sha, save, read, audit, bounds, climate, seasons, optics, quadrature, view

MANIFEST = ROOT/"manifest.json"


def files():
    paths = [p for d in (ROOT, Path("experiments/horizons")) for p in d.rglob("*")
             if p.is_file() and p != MANIFEST and "__pycache__" not in p.parts and not p.name.startswith(".")]
    paths.extend([OLD/"manifest.json", climate.FIT, optics.holdout.FOLDER/"surfrad.zip",
                  Path("experiments/test_horizons.py"), view.OUTPUT, Path("mkdocs/models/horizons-2026-12-12.md")])
    return {str(p): sha(p.read_bytes()) for p in sorted(paths)}


def zonal(folder):
    record = read(folder+"climate.json")
    with np.load(ROOT/folder/"climate.npz") as data:
        lat = data["lat"]
        obs = data["observed"]
        weights = np.diff(np.sin(np.deg2rad(np.r_[-90., (lat[1:]+lat[:-1])/2, 90.])))
        for key, row in record["rows"].items():
            years = data[key+"_years"]
            cycle = data[key+"_cycle"]
            if years.shape != (record["years"], 5, 3) or cycle.shape != (row["steps"], row["n"], 3):
                raise ValueError("Climate field shape")
            n = row["n"]
            x = (2*np.arange(n)+1)/n-1
            if row["worst_closure_W_m2"] > 1e-8 or not np.isfinite(years).all():
                raise ArithmeticError("Climate budget")
            for j, kind in enumerate(record["kinds"]):
                r = row["results"][kind]
                pred = climate.monthly(cycle[:, :, j], x, lat)
                rmse = np.sqrt(np.average(((pred-obs)**2).mean(0), weights=weights))
                np.testing.assert_allclose(rmse, r["rmse_K"], rtol=1e-12)
                np.testing.assert_allclose(cycle[:, :, j].mean(), r["surface_C"], rtol=1.e-12)
                np.testing.assert_allclose(years[-1, :, j], [r[k] for k in record["fields"]])
                if r["periodic"] != (r["max_drift_K_year"] < 1e-4 and abs(r["net_W_m2"]) < .001):
                    raise ArithmeticError("Periodic test")


def maps(folder, n):
    record = read(folder+f"season_{n}.json")
    area, _ = seasons.operator(n)
    with np.load(ROOT/folder/f"season_{n}.npz") as data:
        series, monthly = data["series"], data["monthly"]
        if (series.shape != (300, 2, 3) or record["drift"] >= 1e-8 or
                record["worst_W_m2"] >= 1e-8 or not np.isfinite(series).all()):
            raise ArithmeticError("Invalid response")
        delta = monthly-data["observed"][..., None]
        rmse = np.sqrt(np.average((delta**2).mean(0).reshape(-1, 3), weights=area, axis=0))
        np.testing.assert_allclose(rmse, record["rmse_K"], rtol=1e-12)
        np.testing.assert_allclose(record["warming100_K"], series[99, 0])
        np.testing.assert_allclose(record["remaining_K"], series[-1, 0])


def verify():
    hashes = files()
    if read(MANIFEST.name) != hashes:
        raise ValueError("Different archive contents")
    if json.loads(json.dumps(audit.report(), allow_nan=False)) != read("report.json"):
        raise ValueError("Stale atmospheric diagnostics")
    if json.loads(json.dumps(quadrature.report(), allow_nan=False)) != read("quadrature.json"):
        raise ValueError("Stale quadrature control")
    if bounds.report() != read("bounds.json"):
        raise ValueError("Stale optical bounds")
    if optics.report() != read("optics.json"):
        raise ValueError("Stale optical calculation")
    for folder in ("pilot/", ""):
        zonal(folder)
    for folder, levels in (("pilot/", [12, 24]), ("half/", [36, 72]), ("", [12, 24, 36, 48, 72])):
        for n in levels:
            maps(folder, n)
    if view.render() != view.OUTPUT.read_text():
        raise ValueError("Stale maps")
    print("Verified", len(hashes), "files, integrated fields, optics, seasonal maps and response curves")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true")
    if parser.parse_args().record:
        save(MANIFEST, files())
    verify()
