"""Paired second-year diagnostics with unchanged observational masks."""

import csv
from pathlib import Path
from zipfile import ZipFile

import numpy as np

from experiments.discrimination.ozone import describe, history
from experiments.discrimination.solar import as_csv
from experiments.persistent import read, save, sha
from experiments.profiles.features import parse

from . import ROOT
from .sondes import FOLDER, KINDS, compare, ozone_summary

CSV = Path("mkdocs/assets/validation-730-2026-12-12.csv")


def report():
    histories, fields = [], []
    for k in KINDS:
        d = ROOT / "day730" / k
        h = history(d)
        if len(h) != 730:
            raise ValueError(k)
        np.testing.assert_array_equal(h[:621], history(ROOT / "day621" / k))
        histories.append(h)
        with np.load(d / read("latest.json", d)["state"]) as a:
            fields.append(a["gas"][:, 2:10, 5].reshape(4, 8, 8))
    a, b = histories
    end, mean = (a - b)[:, :2, 0].T
    records = [
        {
            "day": i + 1,
            "inverse_DU": x[0, 0],
            "outside_DU": y[0, 0],
            "delta_end_DU": end[i],
            "delta_mean_DU": mean[i],
            "inverse_daily_mean_DU": x[1, 0],
            "outside_daily_mean_DU": y[1, 0],
        }
        for i, (x, y) in enumerate(zip(a, b, strict=True))
    ]
    with (FOLDER / "ozone.csv").open() as f:
        selected = [r for r in csv.DictReader(f) if r["target"] == "365"]
    hashes = read("sources.json", FOLDER)
    repeat = []
    with ZipFile(FOLDER / "profiles.zip") as arc:
        for r in selected:
            raw = arc.read(r["file"])
            if sha(raw) != hashes[r["file"]]:
                raise ValueError(r["file"])
            comp = compare(parse(raw)[0], np.stack(fields))
            if comp["observed_DU"] != float(r["observed_DU"]):
                raise ValueError("Observation mask changed")
            repeat.append(dict(file=r["file"], **comp))
    years = []
    for j in (0, 365):
        pair = np.stack(histories)[:, j : j + 365]
        years.append(
            {
                "inverse": pair[0, :, 1, 0].mean(),
                "outside": pair[1, :, 1, 0].mean(),
                "daily_delta": mean[j : j + 365].mean(),
                "max_errors": abs(pair[:, :, :, 17:20]).max((0, 1, 2)).tolist(),
            }
        )
    return {
        "years": years,
        "end": describe(end),
        "mean": describe(mean),
        "sign_mismatches": int((end[:365] * end[365:] < 0).sum()),
        "repeated": ozone_summary(repeat),
        "flights": repeat,
    }, as_csv(records)


if __name__ == "__main__":
    result, text = report()
    save(ROOT / "annual.json", result)
    with CSV.open("x") as f:
        f.write(text)
