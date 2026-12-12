"""Station-balanced, paired errors with identical observation masks and no fit."""

import zipfile
from itertools import product
from pathlib import Path

import numpy as np

from experiments.discrimination.solar import as_csv
from experiments.persistent import read, save, sha
from experiments.profiles.features import parse
from experiments.seasonal.mesh import KINDS
from experiments.validation.sondes import layer_columns

from . import ROOT, collect, transport, year

CSV = Path("mkdocs/assets/stability-flights-2026-12-12.csv")


def models(day, method):
    fields = []
    for kind in KINDS:
        if method == "original":
            if day != 1095:
                raise ValueError("No matching baseline")
            d = ROOT / "day1095" / kind
            info = read("latest.json", d)
            path = d / info["state"]
            digest = info["sha256"]
        else:
            d = {"deposition": year.FOLDER, "limited": transport.FOLDER}[method] / kind
            path = d / f"{day}.npz"
            digest = read(f"{day}.json", d)["sha"]
        if sha(path.read_bytes()) != digest:
            raise ValueError("Snapshot changed")
        with np.load(path) as a:
            if a["clock"][0] != 86400 * day:
                raise ValueError("Clock mismatch")
            fields.append(a["gas"][:, 2:10, 5].reshape(4, 8, 8))
    return np.stack(fields)


def read_profiles():
    design = collect.selection()
    hashes = read("hashes.json", collect.D)
    obs, excluded = {}, {}
    with zipfile.ZipFile(collect.D / "observations.zip") as arc:
        if (
            sorted(arc.namelist()) != sorted(name for name, v in hashes.items() if v)
            or hashes.keys() != design.keys()
        ):
            raise ValueError("Archive content")
        for name, r in design.items():
            if hashes[name] is None:
                excluded[name] = "Unavailable"
                continue
            raw = arc.read(name)
            if sha(raw) != hashes[name]:
                raise ValueError("Raw profile")
            p, _ = parse(raw)
            if not p["metadata"]["Station"].startswith(r["station"].split(",")[0]):
                excluded[name] = "Station mismatch"
            elif p["launch_time_utc"][:10].replace("-", "_") != name[-18:-8]:
                excluded[name] = "Launch date mismatch"
            elif layer_columns(p, np.ones((2, 4, 8, 8))) is None:
                excluded[name] = "Incomplete profile"
            else:
                obs[name] = p, r
    return obs, excluded


def scores(rows, method, baseline, kind):
    pairs = {}
    for r in rows:
        if r["kind"] == kind:
            pairs.setdefault((r["station"], r["file"]), {})[r["method"]] = r
    sites = sorted({k[0] for k in pairs})
    if len(sites) < 2:
        raise ValueError("Cannot assess station sensitivity")
    diffs = np.array([v[method]["loss"] - v[baseline]["loss"] for v in pairs.values()])
    stations = np.array([k[0] for k in pairs])
    return {
        "n": len(pairs),
        "sites": len(sites),
        "wins": int((diffs < 0).sum()),
        "baseline": np.mean([v[baseline]["loss"] for v in pairs.values()]),
        "result": np.mean([v[method]["loss"] for v in pairs.values()]),
        "delta": diffs.mean(),
        "station_mean": np.mean([diffs[stations == s].mean() for s in sites]),
        "omission": {s: diffs[stations != s].mean() for s in sites},
        "error_layers": np.mean(
            [[v[method][f"loss_{i}"] for i in range(8)] for v in pairs.values()], axis=0
        ).tolist(),
    }


def evaluate(obs, day, methods):
    grids = {m: models(day, m) for m in methods}
    rows = []
    for name, (profile, r) in obs.items():
        if r["target"] != day - 730:
            continue
        for method, grid in grids.items():
            _, _, _, y, pred = layer_columns(profile, grid)
            for k, values in zip(KINDS, pred):
                err = abs(values - y) / y.sum()
                rows.append(
                    dict(
                        file=name,
                        station=r["station"],
                        day=day,
                        offset=r["offset"],
                        kind=k,
                        method=method,
                        measured=y.sum(),
                        predicted=values.sum(),
                        loss=err.sum(),
                        bias=(values - y).sum() / y.sum(),
                        **{f"loss_{i}": e for i, e in enumerate(err)},
                    )
                )
    return rows


def contrast(rows, method):
    """Paired geometry contrast. Resample whole sites, preserving all flights."""
    pairs = {}
    for row in rows:
        if row["method"] == method:
            pairs.setdefault((row["station"], row["file"]), {})[row["kind"]] = row["loss"]
    sites = sorted({station for station, _ in pairs})
    x = np.array([p["inverse"] - p["outside"] for p in pairs.values()])
    label = np.array([key[0] for key in pairs])
    freq = np.array([(label == s).sum() for s in sites])
    sums = np.array([x[label == s].sum() for s in sites])
    draws = np.array(list(product(range(len(sites)), repeat=len(sites))))
    pooled = sums[draws].sum(1) / freq[draws].sum(1)
    return {
        "n": len(x),
        "wins": int((x < 0).sum()),
        "difference": x.mean(),
        "site_mean": np.mean(sums / freq),
        "replicates": len(draws),
        "site_resample": np.quantile(pooled, [0.025, 0.975]).tolist(),
    }


def report():
    obs, excluded = read_profiles()
    all_rows = []
    result = {}
    for day in year.TARGETS:
        methods = ["deposition", "limited"]
        if day == 1095:
            methods.append("original")
        rows = evaluate(obs, day, methods)
        all_rows.extend(rows)
        result[str(day)] = {k: scores(rows, "limited", "deposition", k) for k in KINDS}
        if day == 1095:
            result["deposition_vs_original"] = {
                k: scores(rows, "deposition", "original", k) for k in KINDS
            }
    result["pooled"] = {k: scores(all_rows, "limited", "deposition", k) for k in KINDS}
    paired = {m: contrast(all_rows, m) for m in ("deposition", "limited")}
    return {"excluded": excluded, "accepted": len(obs), "scores": result, "geometry": paired}, as_csv(
        all_rows
    )


if __name__ == "__main__":
    result, csv_text = report()
    save(ROOT / "profiles.json", result)
    with CSV.open("x") as f:
        f.write(csv_text)
