"""Station-level contrasts on a frozen set of unseen launches."""

import zipfile
from datetime import datetime
from itertools import product
from pathlib import Path

import numpy as np

from experiments.discrimination.solar import as_csv
from experiments.persistent import read, save, sha
from experiments.profiles.features import parse
from experiments.stability.shape import decompose
from experiments.validation.sondes import layer_columns

from . import ROOT, audit, collect, run

CSV = Path("mkdocs/assets/contrast-flights-2026-12-12.csv")
PAIRS = [(case, k) for case in run.CASES for k in run.KINDS]
KEYS = ["ii", "oo", "io", "oi", "half_i", "half_o"]


def observations(confirmation=False):
    directory = collect.folder(confirmation)
    plan = collect.selection(confirmation)
    hashes = read("hashes.json", directory)
    obs, excluded = {}, {}
    with zipfile.ZipFile(directory / "observations.zip") as arc:
        if (
            sorted(arc.namelist()) != sorted(name for name, v in hashes.items() if v)
            or hashes.keys() != plan.keys()
        ):
            raise ValueError("Archive content")
        for name, r in plan.items():
            if hashes[name] is None:
                excluded[name] = "Unavailable"
                continue
            raw = arc.read(name)
            if sha(raw) != hashes[name]:
                raise ValueError("Raw profile")
            p, _ = parse(raw)
            stamp = datetime.fromisoformat(p["launch_time_utc"])
            if not p["metadata"]["Station"].startswith(r["station"].split(",")[0]):
                excluded[name] = "Station mismatch"
            elif stamp.strftime("%Y_%m_%d") != name[-18:-8] or stamp.timetuple().tm_yday != r["day"]:
                excluded[name] = "Launch date mismatch"
            elif layer_columns(p, np.ones((2, 4, 8, 8))) is None:
                excluded[name] = "Incomplete profile"
            else:
                hour = 24 * r["day"] - 12 + stamp.hour + stamp.minute / 60 + stamp.second / 3600
                obs[name] = p, r, hour
    return obs, excluded


def at(field, h):
    if not 0 <= h <= len(field) - 1:
        raise ValueError("No extrapolation")
    i = int(h)
    if i == h:
        return field[i]
    return (i + 1 - h) * field[i] + (h - i) * field[i + 1]


def paired(difference, stations):
    diff = np.asarray(difference)
    names = np.array(stations)
    sites = sorted(set(stations))
    if len(sites) < 2 or diff.shape != names.shape or not np.isfinite(diff).all():
        raise ValueError("Invalid pairing")
    means = np.array([diff[names == s].mean() for s in sites])
    draws = np.array(list(product(range(len(sites)), repeat=len(sites))))
    signs = np.array(list(product((-1.0, 1.0), repeat=len(sites))))
    null = (means * signs).mean(1)
    return {
        "n": len(diff),
        "wins": int((diff < 0).sum()),
        "ties": int((diff == 0).sum()),
        "flights": diff.mean(),
        "stations": means.mean(),
        "by_site": dict(zip(sites, means)),
        "omission": {s: np.delete(means, i).mean() for i, s in enumerate(sites)},
        "interval": np.quantile(means[draws].mean(1), [0.025, 0.975]).tolist(),
        "sign_p": float((abs(null) >= abs(means.mean())).mean()),
    }


def evaluate(obs, runs):
    rows = []
    for name, (profile, r, hour) in obs.items():
        row = {"file": name, "station": r["station"], "day": r["day"], "year": r["year"], "hour": hour}
        for label, t in (("loss", hour), ("noon", 24 * r["day"]), ("shift", hour + 12)):
            fields = np.stack([at(runs[pair], t) for pair in PAIRS])
            i, j, _, y, pred = layer_columns(profile, fields)
            loss = abs(pred - y).sum(1) / y.sum()
            for k, value in zip(KEYS, loss):
                row[label + "_" + k] = value
            if label != "loss":
                continue
            row.update(
                latitude=i,
                longitude=j,
                measured=y.sum(),
                separation=abs(pred[0] - pred[1]).sum() / y.sum(),
            )
            for key, vals, (tv, mass) in zip(KEYS, pred, decompose(y, pred)):
                row["column_" + key] = vals.sum()
                row["shape_" + key] = tv
                row["mass_" + key] = mass
            split = audit.split(*loss[:4])
            row.update(split)
            if abs(split["total"]) > row["separation"] + 1e-12:
                raise ArithmeticError("Triangle bound")
        rows.append(row)
    return rows


def report(runs):
    obs, excluded = observations()
    rows = evaluate(obs, runs)
    sites = [r["station"] for r in rows]

    def data(key):
        return np.array([r[key] for r in rows])

    contrasts = {key: paired(data(key), sites) for key in ("total", "state", "light", "interaction")}
    for label in ("noon", "shift", "shape", "mass"):
        contrasts[label] = paired(data(label + "_ii") - data(label + "_oo"), sites)
    for label, a, b in (
        ("light_i", "ii", "io"),
        ("light_o", "oi", "oo"),
        ("half_geometry", "half_i", "half_o"),
        ("half_vs_full_i", "half_i", "ii"),
        ("half_vs_full_o", "half_o", "oo"),
    ):
        contrasts[label] = paired(data("loss_" + a) - data("loss_" + b), sites)
    by_year = {
        str(y): [
            float(np.mean([r["total"] for r in rows if r["year"] == y])),
            int(sum(r["year"] == y for r in rows)),
        ]
        for y in sorted(set(data("year")))
    }
    means = {
        label: {k: data(label + "_" + k).mean() for k in KEYS} for label in ("loss", "mass", "shape")
    }
    return {
        "accepted": len(rows),
        "excluded": excluded,
        "means": means,
        "contrasts": contrasts,
        "by_year": by_year,
        "bound": data("separation").mean(),
        "absolute_gap": abs(data("total")).mean(),
    }, as_csv(rows)


if __name__ == "__main__":
    result, text, runs = audit.report()
    scores, flights = report(runs)
    if (ROOT / "balance.json").exists():
        if read("balance.json", ROOT) != result:
            raise ValueError("Balance mismatch")
    else:
        save(ROOT / "balance.json", result)
    save(ROOT / "scores.json", scores)
    for path, s in ((audit.CSV, text), (CSV, flights)):
        with path.open("x") as f:
            f.write(s)
