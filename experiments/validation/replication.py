"""Station weighting and seasonally matched repeat measurements of model error."""

import csv
import zipfile
from itertools import product

import numpy as np

from experiments.discrimination.ozone import describe, history
from experiments.persistent import read, save, sha
from experiments.profiles.features import parse

from . import ROOT
from .sondes import FOLDER, KINDS, PREVIOUS, compare, ozone_summary


def resample(rows):
    sites = sorted({r["station"] for r in rows})
    groups = [np.array([float(r["difference"]) for r in rows if r["station"] == s]) for s in sites]
    sums = np.array([g.sum() for g in groups])
    counts = np.array([g.size for g in groups])
    draws = np.array(list(product(range(len(sites)), repeat=len(sites))))
    means = sums[draws].sum(1) / counts[draws].sum(1)
    return {
        "site_balanced": np.mean(sums / counts),
        "flight_balanced": sums.sum() / counts.sum(),
        "deletion": {s: (sums.sum() - a) / (counts.sum() - b) for s, a, b in zip(sites, sums, counts)},
        "samples": len(draws),
        "interval": np.quantile(means, [0.025, 0.975]).tolist(),
    }


def report():
    with (FOLDER / "ozone.csv").open() as f:
        rows = list(csv.DictReader(f))
    fields, daily = [], []
    for kind in KINDS:
        d = ROOT / "day621" / kind
        h = history(d)
        if len(h) != 621:
            raise ValueError("Wrong season")
        np.testing.assert_array_equal(h[:456], history(PREVIOUS / "day456" / kind))
        daily.append(h)
        with np.load(d / read("latest.json", d)["state"]) as a:
            fields.append(a["gas"][:, 2:10, 5].reshape(4, 8, 8))
    difference = daily[0] - daily[1]
    hashes = read("sources.json", FOLDER)
    repeat = []
    with zipfile.ZipFile(FOLDER / "profiles.zip") as arc:
        for row in rows:
            if row["target"] != "256":
                continue
            raw = arc.read(row["file"])
            if sha(raw) != hashes[row["file"]]:
                raise ValueError(row)
            result = compare(parse(raw)[0], np.stack(fields))
            repeat.append(dict(file=row["file"], **result))
    return {
        "sensitivity": resample(rows),
        "repeat621": ozone_summary(repeat),
        "flights": repeat,
        "end": describe(difference[:, 0, 0]),
        "daily_mean": describe(difference[:, 1, 0]),
    }


if __name__ == "__main__":
    save(ROOT / "replication.json", report())
