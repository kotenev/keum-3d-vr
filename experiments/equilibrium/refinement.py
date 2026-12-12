"""Conservation and resolution tests before and after common-area projection."""

from itertools import pairwise
from math import lcm
from pathlib import Path

import numpy as np

from experiments.closure.balance import check
from experiments.discrimination.solar import as_csv
from experiments.persistent import read, save, sha
from experiments.validation.audit import pool

from . import ROOT, mesh, spectrum

CSV = Path("mkdocs/assets/equilibrium-refinement-2026-12-12.csv")
FIELDS = ("ozone", "cloud", "toa", "lw", "electrons", "ground")
RAD = {
    "spectral": mesh.SPECTRA[:4],
    "angles": [mesh.SPECTRA[i] for i in (0, 4, 5)],
    "combined": [mesh.SPECTRA[i] for i in (0, 6)],
}


def area(n):
    return np.repeat(np.diff(np.sin(np.linspace(-np.pi / 2, np.pi / 2, n + 1))) / (4 * n), 2 * n)


def load(case, k, hours, rad=False):
    if rad:
        name = spectrum.name(case, k)
        folder = spectrum.FOLDER
        n, _z, dt = 4, 20, 900
    else:
        name = mesh.key(case, k, hours)
        folder = mesh.FOLDER
        n, _z, dt = case
    path = folder / (name + ".npz")
    if sha(path.read_bytes()) != read(name + ".json", folder)["sha"]:
        raise ValueError(path)
    with np.load(path) as a:
        h, m, w = [a[q] for q in ("rows", "maps", "weights")]
        if not rad:
            profiles = a["profiles"]
            if profiles.shape != (4 * hours, 20) or profiles.min() < 0:
                raise ValueError("Invalid ozone fields")
            np.testing.assert_allclose(profiles.sum(1), m[:, 0] @ w, rtol=1.0e-12)
            np.testing.assert_allclose(w @ a["bound"] / mesh.DU, h[:, 24].sum(), rtol=1.0e-12)
    if (
        h.shape != (hours * 3600 // dt, 25)
        or m.shape != (hours * 4, 6, 2 * n * n)
        or not np.isfinite(m).all()
        or m[:, [0, 1, 4]].min() < 0
        or h[:, 24].min() < 0
    ):
        raise ValueError("Field integrity")
    check(h)
    np.testing.assert_allclose(w, area(n), rtol=1.0e-12, atol=0.0)
    a = h[900 // dt - 1 :: 900 // dt]
    expected = a[:, [0, 2, 9, 23, 12, 8]].copy()
    expected[:, 1] += a[:, 3]
    np.testing.assert_allclose(m @ w, expected, rtol=1.0e-12, atol=1.0e-11)
    return {"dt": dt, "n": n, "h": h, "m": m, "w": w, "profile": None if rad else profiles}


def overlap(a, b):
    # Piecewise-constant fields evaluated on all intersections, not just
    # differences of averages over the 4 x 8 parent cells.
    n = lcm(a["n"], b["n"])

    def expand(v):
        r = v["n"]
        x = v["m"].reshape(len(v["m"]), len(FIELDS), r, 2 * r)
        return x.repeat(n // r, 2).repeat(n // r, 3).reshape(len(x), len(FIELDS), -1)

    return (abs(expand(a) - expand(b)) @ area(n)).mean(0)


def aligned(v):
    # Solar and IR fluxes are evaluated at a half-step. Interpolate to the
    # centre of each 900 s window after the first; never extrapolate.
    f = (900 - v["dt"]) / 1800
    m = v["m"]
    return {"m": (1 - f) * m[1:] + f * m[:-1], "n": v["n"]}


def distance(a, b):
    fine = overlap(a, b)
    synced = overlap(aligned(a), aligned(b))
    ma, w = pool(a["m"], a["w"], a["n"])
    mb, v = pool(b["m"], b["w"], b["n"])
    np.testing.assert_allclose(w, v)
    coarse = (abs(ma - mb) @ w).mean(0)
    if np.any(coarse > fine * (1 + 1.0e-9) + 1.0e-11):
        raise ArithmeticError("Projection expanded L1")
    h, g = a["h"], b["h"]
    result = {
        "ozone_end": abs(h[-1, 0] - g[-1, 0]),
        "precip": abs(h[-1, 7] - g[-1, 7]),
        "toa_mean": abs(h[:, 9].mean() - g[:, 9].mean()),
        "toa_aligned": synced[2],
        "lw_aligned": synced[3],
        "lw_mean": abs(h[:, 23].mean() - g[:, 23].mean()),
        "ozone_layers": None if a["profile"] is None else abs(a["profile"] - b["profile"]).sum(1).mean(),
    }
    for i, k in enumerate(FIELDS):
        result[k + "_l1"] = fine[i]
        result[k + "_pooled"] = coarse[i]
    return result


def report(fine=True, radiation=True):
    rows = []
    summary = {}
    for k in mesh.KINDS:
        grids = {c: load(c, k, 24) for c in mesh.CASES}
        for hours in mesh.HOURS:
            trials = grids if hours == 24 else {c: load(c, k, hours) for c in mesh.CASES}
            for c, t in trials.items():
                for field in ("m", "h", "profile"):
                    np.testing.assert_array_equal(grids[c][field][: len(t[field])], t[field])
            paths = mesh.PATHS.copy()
            if hours == 3 and fine:
                trials[mesh.FINE] = load(mesh.FINE, k, hours)
                paths["joint"] = paths["joint"] + [mesh.FINE]
            for label, path in paths.items():
                for i, (a, b) in enumerate(pairwise(path)):
                    rows.append(
                        dict(
                            kind=k,
                            hours=hours,
                            path=label,
                            pair=i + 1,
                            start=str(a),
                            end=str(b),
                            **distance(trials[a], trials[b]),
                        )
                    )
        if radiation:
            rad = {c: load(c, k, 24, True) for c in mesh.SPECTRA}
            for field in ("m", "h"):
                np.testing.assert_array_equal(grids[4, 20, 900][field], rad[mesh.SPECTRA[0]][field])
            for label, path in RAD.items():
                for i, (a, b) in enumerate(pairwise(path)):
                    rows.append(
                        dict(
                            kind=k,
                            hours=24,
                            path=label,
                            pair=i + 1,
                            start=str(a),
                            end=str(b),
                            **distance(rad[a], rad[b]),
                        )
                    )
        summary[k] = {
            str(c): {
                "ozone": v["h"][-1, 0],
                "toa": v["h"][:, 9].mean(),
                "precip": v["h"][-1, 7],
                "heat": abs(v["h"][:, 18]).max(),
                "water": abs(v["h"][:, 17]).max(),
                "atoms": abs(v["h"][:, 19]).max(),
            }
            for c, v in grids.items()
        }
    return {"metrics": rows, "daily": summary}, as_csv(rows)


if __name__ == "__main__":
    result, csv = report()
    save(ROOT / "resolution.json", result)
    with CSV.open("x") as f:
        f.write(csv)
