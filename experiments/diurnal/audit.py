"""Recompute paired contrasts and budget residuals from stored fields."""
import argparse
import csv
import io
from pathlib import Path
import numpy as np
from experiments.persistent import sha, read, save
from experiments.persistent.model import atmosphere
from experiments.persistent.run import DU
from experiments.continuum.globe import DAY
from experiments.coupled.tiles import WATER
from . import ROOT, SOURCE, ions, observations
from .run import LABELS
from .suite import RUNS, LEVELS, KINDS, config

CSV = Path("mkdocs/assets/diurnal-2026-12-12.csv")
DIAGNOSTIC = ("t96", "t192", "t384", "t768", "three_days", "z40", "still", "no_ions",
              "clear", "daily", "marine", "humid", "humid_clear", "thermal", "spectrum", "equinox", "summer")


def check(root, name, kind, scheme):
    folder = root/name/kind
    meta = read("run.json", folder)
    cfg = config(name, kind, meta["workers"])
    if (meta["labels"] != LABELS or any(meta[k] != v for k, v in cfg.items())
            or meta.get("scheme", "sensible") != scheme or meta["source"] != sha(SOURCE.read_bytes())
            or sha((folder/"result.npz").read_bytes()) != meta["file"]):
        raise ValueError(f"Run metadata or hash mismatch {folder}")
    with np.load(folder/"result.npz") as data:
        a = dict(data)
    if not all(np.isfinite(v).all() for v in a.values()):
        raise ArithmeticError(folder)
    hist, maps, weights = a["history"], a["maps"], a["weights"]
    count = int(DAY/meta["dt"])*meta["days"]
    if hist.shape != (count, len(LABELS)) or maps.shape != (count, 9, 2*meta.get("n", 4)**2):
        raise ValueError("Incomplete trajectory")
    if min(a[k].min() for k in ("store", "water", "gas", "plasma")) < 0:
        raise ArithmeticError("Negative inventory")
    averages = maps @ weights
    np.testing.assert_allclose(averages[:, 2], .25, rtol=2.e-12)
    np.testing.assert_allclose(averages[:, [0,1,3,4,5,6,7,8]], hist[:, [0,12,16,1,2,3,4,9]],
                               rtol=2.e-12, atol=1.e-11)
    dz = np.diff(atmosphere(meta.get("layers", 20))[0])
    np.testing.assert_allclose(a["gas"][:, :, 5] @ dz/DU, maps[-1, 0])
    np.testing.assert_allclose(a["gas"][:, :, 12] @ dz*WATER, maps[-1, 4])
    np.testing.assert_allclose(a["water"].sum(2), maps[-1, 5:8])
    np.testing.assert_allclose(a["store"] @ weights, hist[-1, 5])
    np.testing.assert_allclose(a["ground"] @ weights, hist[-1, 8])
    np.testing.assert_allclose(a["plasma"][:, :, 11] @ ions.u.DZ, maps[-1, 1])
    np.testing.assert_allclose(a["plasma"][:, :, 7:11].sum(-1), a["plasma"][:, :, 11], rtol=1.e-12)
    np.testing.assert_allclose(a["water"].sum(2) @ weights, hist[-1, 2:5])
    np.testing.assert_allclose(hist[-1, 1:6].sum(), meta["initial_water"]+meta["chemical_water"], atol=1.e-9, rtol=0.)
    if (np.max(abs(hist[:, 17:20]), axis=0) > [1.e-8, 1.e-6, 1.e-8]).any() or hist[:, 11].max() >= .9:
        raise ArithmeticError("Budget or transport gate")
    return hist


def moist_contrasts(results):
    """Compare clouds on/off at fixed initial water, enthalpy, resolution and solar geometry."""
    contrasts = {}
    for suffix in ("", "_192", "_384", "_768", "_h8"):
        wet = results["humid"+suffix]
        clear = results["humid_clear"+suffix]
        contrasts["humid"+suffix] = dict(
            cloud_DU=(np.array(wet["final_DU"])-clear["final_DU"]).tolist(),
            change_in_geometry_DU=wet["difference_DU"]-clear["difference_DU"],
            inverse_toa_W_m2=wet["mean_toa_W_m2"]-clear["mean_toa_W_m2"])
    return contrasts


def report(root=ROOT):
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["case", "kind", "end_s", *LABELS])
    results = {}
    worst = np.zeros(len(LABELS))
    for key in RUNS:
        group = [check(root, key, kind, "static") for kind in KINDS]
        dt = RUNS[key].get("dt", 900.)
        for kind, h in zip(KINDS, group):
            worst = np.maximum(worst, abs(h).max(0))
            for i, row in enumerate(h):
                writer.writerow([key, kind, (i+1)*dt, *row])
        x, y = group
        d = x[:, 0]-y[:, 0]
        results[key] = dict(dt=dt, steps=len(x), final_DU=[x[-1, 0], y[-1, 0]], difference_DU=d[-1],
                            mean_difference_DU=d.mean(), final_electrons_m2=[x[-1, 12], y[-1, 12]],
                            mean_toa_W_m2=x[:, 9].mean(), max_cloud_kg_m2=x[:, 2:5].max(0).tolist(),
                            final_water_kg_m2=x[-1, 1:8].tolist(), max_speed_m_s=x[:, 10].max())
    for name in DIAGNOSTIC:
        for kind in KINDS:
            check(root/"diagnostic", name, kind, "sensible")
    prior = check(root/"diagnostic", "three_days", "inverse", "sensible")
    ladder = [results[f"t{n}"] for n in LEVELS]
    changes = {key: np.diff([a[key] for a in ladder]).tolist() for key in ("difference_DU", "mean_difference_DU")}
    observations.check(root/"observations")
    return dict(pairs=results, changes=changes, clouds=moist_contrasts(results), diagnostic_terminal_wind=prior[-1, 10],
                worst_absolute=dict(zip(LABELS, worst.tolist()))), output.getvalue()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--csv", type=Path, default=CSV)
    opt = parser.parse_args()
    summary, text = report(opt.root)
    save(opt.root/"summary.json", summary)
    with opt.csv.open("x") as f:
        f.write(text)
