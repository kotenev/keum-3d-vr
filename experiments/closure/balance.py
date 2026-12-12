"""Conservation checks, field distances and paired ozone counterfactuals."""

import csv
import zipfile
from itertools import pairwise
from pathlib import Path

import numpy as np

from experiments.discrimination.ozone import history
from experiments.discrimination.solar import as_csv
from experiments.diurnal.run import DAY, DU
from experiments.persistent import read, save, sha
from experiments.profiles.features import parse
from experiments.seasonal.mesh import KINDS
from experiments.validation.audit import pool
from experiments.validation.sondes import FOLDER, compare, layer_columns, ozone_summary

from . import ROOT, cloud, deep, refinement, surface

CSV = Path("mkdocs/assets/closure-2026-12-12.csv")
FLUX = Path("mkdocs/assets/closure-flux-2026-12-12.csv")


def check(rows):
    if (
        not np.isfinite(rows).all()
        or rows[:, 11].max() >= 0.9
        or rows[:, 21].min() < 160
        or rows[:, 22].max() > 355
        or (abs(rows[:, 17:20]).max(0) >= [1e-8, 1e-6, 1e-8]).any()
    ):
        raise ArithmeticError("State or budget out of range")


def load(case, kind):
    n, z, dt, hours = case
    with np.load(cloud.FOLDER / (cloud.name(case, kind) + ".npz")) as f:
        h, m, w = (f[k] for k in ("rows", "maps", "weights"))
    if (
        h.shape != (hours * 3600 // dt, 24)
        or m.shape != (hours * 4, 4, 2 * n * n)
        or not np.isfinite(m).all()
        or m[:, :2].min() < 0
    ):
        raise ValueError(case)
    check(h)
    expected = 0.5 * np.diff(np.sin(np.linspace(-np.pi / 2, np.pi / 2, n + 1))) / (2 * n)
    np.testing.assert_allclose(w, np.repeat(expected, 2 * n), rtol=1e-13)
    ticks = h[900 // dt - 1 :: 900 // dt]
    np.testing.assert_allclose(
        m @ w,
        np.stack((ticks[:, 0], ticks[:, 2:4].sum(1), ticks[:, 9], ticks[:, -1]), 1),
        rtol=1e-12,
        atol=1e-11,
    )
    fields, weights = pool(m, w, n)
    row = {
        "kind": kind,
        "n": n,
        "z": z,
        "dt": dt,
        "hours": hours,
        "ozone": h[-1, 0],
        "precip": h[-1, 7],
        "cloud": h[-1, 2:4].sum(),
        "toa": h[:, 9].mean(),
        "lw": h[:, -1].mean(),
        "sw": (h[:, 9] - h[:, -1]).mean(),
        "sink": h[:, 20].mean(),
        "water_error": abs(h[:, 17]).max(),
        "heat_error": abs(h[:, 18]).max(),
        "atom_error": abs(h[:, 19]).max(),
        "cfl": h[:, 11].max(),
    }
    return row, fields, weights


def distance(a, b):
    x, u, w = a
    y, v, l = b
    if x["hours"] != y["hours"] or x["kind"] != y["kind"]:
        raise ValueError("Incompatible windows")
    np.testing.assert_allclose(w, l)
    diff = u - v
    result = {k: abs(x[k] - y[k]) for k in ("ozone", "cloud", "precip", "toa", "lw", "sw")}
    for label, field in zip(
        ("ozone", "cloud", "toa", "lw", "sw"), [*diff.transpose(1, 0, 2), diff[:, 2] - diff[:, 3]]
    ):
        result[label + "_l1"] = (abs(field) @ w).mean()
    return result


def resolution():
    rows, results = [], {}
    paths = {
        "vertical": [(4, z, 900, 24) for z in (20, 40, 80, 160, 320, 640)],
        "joint": [(4, 20, 900, 3), (8, 40, 450, 3), (16, 80, 225, 3)],
        **{f"time{z}": [(4, z, t, 24) for t in (900, 450, 225)] for z in (20, 40)},
    }
    for kind in KINDS:
        runs = {c: load(c, kind) for c in cloud.CASES + [refinement.EXTRA, deep.CASE]}
        rows.extend(v[0] for v in runs.values())
        results[kind] = {
            label: [distance(runs[a], runs[b]) for a, b in pairwise(cases)]
            for label, cases in paths.items()
        }
    return {"rows": rows, "distances": results}, as_csv(rows)


def matched():
    with (FOLDER / "ozone.csv").open() as f:
        flights = [r for r in csv.DictReader(f) if r["target"] == "91"]
    hashes = read("sources.json", FOLDER)
    out = {}
    for case in surface.CASES:
        models = []
        for kind in KINDS:
            with np.load(surface.FOLDER / case / kind / "91.npz") as f:
                models.append(f["gas"][:, 2:10, 5].reshape(4, 8, 8))
        results = []
        with zipfile.ZipFile(FOLDER / "profiles.zip") as arc:
            for r in flights:
                raw = arc.read(r["file"])
                if sha(raw) != hashes[r["file"]]:
                    raise ValueError("Profile checksum")
                p, _ = parse(raw)
                row = compare(p, np.stack(models))
                _, _, _, obs, pred = layer_columns(p, np.stack(models))
                results.append(
                    dict(
                        file=r["file"],
                        station=r["station"],
                        **row,
                        observed=obs.tolist(),
                        predicted=pred.tolist(),
                    )
                )
        out[case] = {"aggregate": ozone_summary(results), "flights": results}
    return out


def series(kind, case, dt, ref):
    folder, days = (surface.FOLDER, 91) if dt == 900 else (refinement.FOLDER, 7)
    d = folder / case / kind
    cfg = read("run.json", d)
    hashes = cfg.pop("files")
    if (
        cfg != {"kind": kind, "case": case, "days": days, "dt": dt, "speeds": list(surface.CASES[case])}
        or len(hashes) != days
    ):
        raise ValueError(d)
    p = surface.initial(kind, case)
    start = p.weights @ p.ozone()
    last = start
    total = 0.0
    records = []
    for day in range(1, days + 1):
        path = d / f"{day}.npz"
        if sha(path.read_bytes()) != hashes[str(day)]:
            raise ValueError(path)
        with np.load(path) as f:
            h, terms, loss, bound, profile = [
                f[k] for k in ("summary", "terms", "loss", "bound", "profile")
            ]
            if (
                h.shape != (4, 23)
                or terms.shape != (2, 20)
                or profile.shape != (20,)
                or bound.shape != (32,)
                or profile.min() < 0
                or bound.min() < 0
                or loss < 0
                or not np.isfinite(terms).all()
            ):
                raise ValueError(path)
            check(h)
            if day in (1, 7, 30, 60, 91):
                np.testing.assert_allclose(
                    p.weights @ (f["gas"][:, :, 5] * p.dz / DU), profile, rtol=1e-13
                )
                if f["clock"][0] != (730 + day) * DAY:
                    raise ValueError("Bad clock")
            if case == "control" and dt == 900:
                np.testing.assert_array_equal(h, ref[729 + day])
                if day == 91:
                    snapshot = ROOT / "day821" / kind
                    with np.load(snapshot / read("latest.json", snapshot)["state"]) as data:
                        for k in data.files:
                            if k != "daily":
                                np.testing.assert_array_equal(f[k], data[k])
        total += float(loss)
        np.testing.assert_allclose(p.weights @ bound / DU, total, rtol=1e-12)
        np.testing.assert_allclose(terms[0].sum(), 0, atol=1e-10)
        diff = terms.sum(0)
        diff[0] -= loss
        np.testing.assert_allclose(diff, profile - last, atol=1e-10, rtol=0.0)
        np.testing.assert_allclose(profile.sum(), h[0, 0], rtol=1e-13)
        last = profile
        row = {
            "kind": kind,
            "case": case,
            "dt": dt,
            "day": day + 730,
            "ozone": h[0, 0],
            "change": h[0, 0] - start.sum(),
            "surface": float(loss),
            "cumulative": total,
            "chemistry": terms[1].sum(),
            "toa": h[1, 9],
            "water_error": abs(h[:, 17]).max(),
            "heat_error": abs(h[:, 18]).max(),
            "atom_error": abs(h[:, 19]).max(),
        }
        for label, x in zip(("transport", "chemistry"), terms):
            for band, v in zip(("low", "middle", "high"), (x[:2], x[2:10], x[10:])):
                row[label + "_" + band] = v.sum()
        records.append(row)
    return records


def budgets():
    records, summary, windows = [], {}, {}
    for kind in KINDS:
        ref = history(ROOT / "day821" / kind)
        if len(ref) != 821:
            raise ValueError("Expected 821 days")
        np.testing.assert_array_equal(ref[:730], history(surface.PREVIOUS / "day730" / kind))
        windows[kind] = [float(ref[offset : offset + 91, 1, 0].mean()) for offset in (0, 365, 730)]
        for dt in (900, 450):
            pair = [series(kind, c, dt, ref) for c in ("control", "uptake")]
            for group in pair:
                records.extend(group)
            a, b = pair
            key = f"{kind}-{dt}"
            summary[key] = {}
            for day in (1, 7, 30, 60, 91):
                if day > len(a):
                    continue
                x, y = a[day - 1], b[day - 1]
                extra = sum(v["chemistry"] - u["chemistry"] for u, v in zip(a[:day], b[:day]))
                gap = y["ozone"] - x["ozone"]
                np.testing.assert_allclose(gap, extra - y["cumulative"], atol=1e-9, rtol=0.0)
                summary[key][str(day)] = {
                    "control": x["change"],
                    "uptake": y["change"],
                    "lost": y["cumulative"],
                    "extra": extra,
                    "compensation": extra / y["cumulative"],
                    "effect": gap,
                }
            if dt == 900:
                for r in pair:
                    summary[key][r[0]["case"]] = {
                        "last61_slope": np.polyfit(np.arange(61), [x["ozone"] for x in r[30:]], 1)[0],
                        "terms": {
                            k: sum(v[k] for v in r)
                            for k in r[0]
                            if k.startswith(("chemistry", "transport"))
                        },
                    }
    return {"summary": summary, "windows": windows, "profiles": matched()}, as_csv(records)


if __name__ == "__main__":
    for name, fn, path in (("resolution", resolution, FLUX), ("budgets", budgets, CSV)):
        report, text = fn()
        save(ROOT / (name + ".json"), report)
        with path.open("x") as f:
            f.write(text)
