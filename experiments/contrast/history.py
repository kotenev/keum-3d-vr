"""Audit four consecutive 365-day windows of the unmodified long integration."""

from pathlib import Path

import numpy as np

from experiments.closure.continuation import LIVE, load
from experiments.discrimination.solar import as_csv
from experiments.persistent import save
from experiments.seasonal.mesh import KINDS
from experiments.seasonal.snapshot import capture

from . import ROOT

ARCHIVE = ROOT / "unmodified"
CSV = Path("mkdocs/assets/contrast-years-2026-12-12.csv")
DAYS = 4 * 365


def report():
    series = {}
    stamps = {}
    for kind in KINDS:
        _p, count, h = load(ARCHIVE, kind)
        if len(h) < DAYS or count != len(h) * 96:
            raise ValueError("Missing daily records")
        stamps[kind] = len(h)
        series[kind] = np.array(h[:DAYS])
    rows = []
    diff = series["inverse"][:, 1, 0] - series["outside"][:, 1, 0]
    for year in range(4):
        window = slice(365 * year, 365 * (year + 1))
        x = diff[window]
        row = {
            "year": year + 1,
            "mean_gap": x.mean(),
            "min_gap": x.min(),
            "max_gap": x.max(),
            "positive": int((x > 0).sum()),
        }
        for k, a in series.items():
            w = a[window]
            row[k + "_annual"] = w[:, 1, 0].mean()
            row[k + "_end"] = w[-1, 0, 0]
            row[k + "_surface_K"] = w[:, 1, 8].mean()
            row[k + "_toa"] = w[:, 1, 9].mean()
            row[k + "_upper_sink"] = w[:, 1, 20].mean()
        rows.append(row)
    return {"days": stamps, "windows": rows}, as_csv(rows)


if __name__ == "__main__":
    for kind in KINDS:
        if len(load(LIVE, kind)[2]) < DAYS:
            raise ValueError("Fourth window incomplete")
    for kind in KINDS:
        capture(LIVE / kind, ARCHIVE / kind)
    summary, text = report()
    save(ROOT / "history.json", summary)
    with CSV.open("x") as f:
        f.write(text)
