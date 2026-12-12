"""Cloud water inventory, resolved phase profiles, mean and map increments."""

from itertools import pairwise
from pathlib import Path

import numpy as np

from experiments.closure.balance import check, distance
from experiments.closure.balance import load as reference
from experiments.discrimination.solar import as_csv
from experiments.persistent import save
from experiments.seasonal.mesh import KINDS

from . import ROOT, fall

CSV = Path("mkdocs/assets/stability-cloud-2026-12-12.csv")


def manufactured():
    # Smooth compact pulse centered at 0.6. It translates 0.5 towards the
    # floor so the lower tail has left the domain at the final time.
    def primitive(x):
        z = np.clip(x - 0.6, -0.2, 0.2)
        return np.where(
            x <= 0.4,
            0.0,
            np.where(x >= 0.8, 0.2, 0.5 * (z + 0.2) + np.sin(5 * np.pi * z) / (10 * np.pi)),
        )

    rows = []
    for n in (40, 80, 160, 320, 640):
        edges = np.linspace(0, 1, n + 1)
        initial = np.diff(primitive(edges))[None, :]
        expected = np.diff(primitive(edges + 0.5))
        row = {"cells": n}
        for label in ("donor", "limited"):
            x = initial.copy()
            lost = 0.0
            for _ in range(n):
                if label == "donor":
                    escaped = 0.5 * x[:, 0]
                    x = 0.5 * (x + np.pad(x[:, 1:], ((0, 0), (0, 1))))
                else:
                    x, escaped = fall.translate(x, 0.5)
                lost += escaped[0]
            np.testing.assert_allclose(x.sum() + lost, initial.sum(), rtol=1e-13)
            row[label] = np.abs(x[0] - expected).sum() / initial.sum()
            row[label + "_fallout"] = abs(lost - primitive(0.5)) / initial.sum()
        rows.append(row)
    return rows


def load(z, dt, k, folder=fall.FOLDER):
    with np.load(folder / f"{z}-{dt}-{k}.npz") as f:
        h, m, p, w = [f[n] for n in ("rows", "maps", "profiles", "weights")]
    if (
        h.shape != (86400 // dt, 24)
        or m.shape != (96, 4, 32)
        or p.shape != (96, 3, 32, 20)
        or w.shape != (32,)
        or p.min() < 0
        or not np.isfinite(p).all()
        or not np.isfinite(m).all()
    ):
        raise ValueError("Invalid maps")
    check(h)
    np.testing.assert_allclose(
        w, np.repeat(np.diff(np.sin(np.linspace(-np.pi / 2, np.pi / 2, 5))) / 16, 8)
    )
    ticks = h[900 // dt - 1 :: 900 // dt]
    np.testing.assert_allclose(p[:, :2].sum((1, 3)), m[:, 1], rtol=1e-12, atol=1e-14)
    np.testing.assert_allclose(p.sum(3) @ w, ticks[:, 2:5], atol=1e-13)
    np.testing.assert_allclose(
        m @ w,
        np.stack((ticks[:, 0], ticks[:, 2:4].sum(1), ticks[:, 9], ticks[:, -1]), 1),
        rtol=1e-12,
        atol=1e-11,
    )
    row = {
        "kind": k,
        "n": 4,
        "z": z,
        "dt": dt,
        "hours": 24,
        "ozone": h[-1, 0],
        "precip": h[-1, 7],
        "cloud": h[-1, 2:4].sum(),
        "toa": h[:, 9].mean(),
        "lw": h[:, -1].mean(),
        "sw": (h[:, 9] - h[:, -1]).mean(),
        "heat": abs(h[:, 18]).max(),
        "water": abs(h[:, 17]).max(),
        "atoms": abs(h[:, 19]).max(),
    }
    return (row, m, w), p


def compare(first, second):
    (a, p), (b, q) = first, second
    gap = distance(a, b)
    gap["phase_l1"] = (abs(p[:, :2] - q[:, :2]).sum((1, 3)) @ a[2]).mean()
    return gap


def report():
    rows = []
    metrics = {}
    for k in KINDS:
        runs = {c: load(*c, k) for c in fall.CASES}
        for a, _ in runs.values():
            rows.append(a[0])
        levels = [80, 160, 320, 640]
        original = [reference((4, z, 900, 24), k) for z in levels]
        metrics[k] = {
            "donor": [distance(a, b) for a, b in pairwise(original)],
            "limited": [compare(runs[a, 900], runs[b, 900]) for a, b in pairwise(levels)],
            "time": [compare(runs[z, 900], runs[z, 450]) for z in (80, 160)],
            "both": compare(runs[80, 450], runs[160, 450]),
            "effect": [distance(o, runs[z, 900][0]) for z, o in zip(levels, original)],
        }
    return {"rows": rows, "metrics": metrics, "manufactured": manufactured()}, as_csv(rows)


if __name__ == "__main__":
    result, csv = report()
    save(ROOT / "cloud.json", result)
    with CSV.open("x") as f:
        f.write(csv)
