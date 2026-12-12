"""Out-of-site ozone comparison and near-surface optical gradient envelopes."""

import zipfile
from itertools import product

import numpy as np

from experiments.concavity.refraction import index
from experiments.continuum.medium import R
from experiments.discrimination import ROOT as PREVIOUS
from experiments.discrimination.solar import as_csv
from experiments.persistent import read, save, sha
from experiments.persistent.run import DU
from experiments.profiles.features import parse
from experiments.seasonal import ROOT as SEASON
from experiments.seasonal.mesh import KINDS

from . import ROOT
from .collect import FOLDER, TARGETS, frozen

EDGES = np.arange(5000, 25001, 2500)


def snapshot(day, kind):
    if day == 91:
        folder = PREVIOUS / "reversal" / kind
        path = folder / "91.npz"
        digest = read("run.json", folder)["files"]["91"]
    else:
        folder = (SEASON / "cloud" if day == 128 else PREVIOUS / f"day{day}") / kind
        info = read("latest.json", folder)
        path, digest = folder / info["state"], info["sha256"]
    if sha(path.read_bytes()) != digest:
        raise ValueError(path)
    with np.load(path) as a:
        if a["clock"][0] != day * 86400:
            raise ValueError(day)
        return a["gas"][:, 2:10, 5].reshape(4, 8, 8)


def layer_columns(profile, models):
    valid = [
        r
        for r in profile["rows"]
        if r["O3_number_density_m3"] is not None and EDGES[0] - 50 < r["altitude_m"] < EDGES[-1] + 50
    ]
    heights = np.array([r["altitude_m"] for r in valid])
    n = np.array([r["O3_number_density_m3"] for r in valid])
    if (np.diff(heights) < 99.999).any():
        raise ValueError("Overlapping bins")
    # Integrate only observed parts of each layer, including boundary halves.
    overlap = np.maximum(
        0.0, np.minimum(EDGES[1:, None], heights + 50) - np.maximum(EDGES[:-1, None], heights - 50)
    )
    width = overlap.sum(1)
    if np.min(width) < 2250:
        return None
    measured = overlap @ n / DU
    if measured.sum() <= 0:
        return None
    i = min(3, int((profile["latitude_deg"] + 90) // 45))
    j = int(((profile["longitude_deg"] + 1.25) % 360) // 45)
    # A unique longitude at the geographic pole is undefined.
    if abs(profile["latitude_deg"]) == 90:
        values = models[:, i].mean(1)
        j = -1
    else:
        values = models[:, i, j]
    predicted = values * width / DU
    return i, j, width, measured, predicted


def compare(profile, models):
    values = layer_columns(profile, models)
    if values is None:
        return None
    i, j, width, measured, predicted = values
    loss = abs(predicted - measured).sum(1) / measured.sum()
    return {
        "lat_index": i,
        "lon_index": j,
        "covered_m": width.sum(),
        "observed_DU": measured.sum(),
        "inverse_DU": predicted[0].sum(),
        "outside_DU": predicted[1].sum(),
        "inverse_loss": loss[0],
        "outside_loss": loss[1],
        "difference": loss[0] - loss[1],
        "gap_DU": abs(predicted[0] - predicted[1]).sum(),
    }


def envelope(p, t, rh):
    # Within this domain n increases with p, decreases with t and RH.
    center = index(p, t, rh)
    if center is None:
        return None
    limits = [
        (max(50.0, p - 1.0), min(120.0, p + 1.0)),
        (max(0.0, t - 1.0), min(35.0, t + 1.0)),
        (max(0.0, rh - 10.0), min(100.0, rh + 10.0)),
    ]
    corners = [index(*args) for args in product(*limits)]
    return center, min(corners) - 1.5e-7, max(corners) + 1.5e-7


def gradient(profile, raw):
    lines = raw.decode("utf-8-sig").splitlines()
    rows = {r["altitude_m"]: r for r in profile["rows"]}
    lo = min(z for z in rows if z - 50 >= profile["station_height_m"])
    hi = lo + 1000
    data = []
    for z in (lo, hi):
        r = rows.get(z)
        if r is None or r["pressure_Pa"] is None or r["temperature_K"] is None:
            return None
        rh = float(lines[r["source_line"] - 1].split()[6])
        val = envelope(r["pressure_Pa"] / 1000, r["temperature_K"] - 273.15, rh)
        if val is None:
            return None
        data.append(val)
    a, b = data
    smallest = (R - lo - 100) / (R - hi + 100)
    return {
        "lower_m": lo,
        "upper_m": hi,
        "n_low": a[0],
        "n_high": b[0],
        "pressure_change_kPa": (rows[hi]["pressure_Pa"] - rows[lo]["pressure_Pa"]) / 1000,
        "air_ppm": 1e6 * (b[0] / a[0] - 1),
        "air_max_ppm": 1e6 * (b[2] / a[1] - 1),
        "required_ppm": 1e6 * (((R - lo) / (R - hi)) ** 2 - 1),
        "minimum_ppm": 1e6 * (smallest**1.25 - 1),
        "power": np.log(b[0] / a[0]) / np.log((R - lo) / (R - hi)),
    }


def ozone_summary(rows):
    if not rows:
        return {"flights": 0}
    return dict(
        flights=len(rows),
        wins=sum(int(r["difference"] < 0) for r in rows),
        **{
            k: float(np.mean([r[k] for r in rows]))
            for k in ("inverse_loss", "outside_loss", "difference", "gap_DU", "observed_DU")
        },
    )


def report():
    models = {d: np.stack([snapshot(d, k) for k in KINDS]) for d in (*TARGETS, 456)}
    hashes = read("sources.json", FOLDER)
    selection = frozen()
    ozone, optics, repeat, audit = [], [], [], []
    with zipfile.ZipFile(FOLDER / "profiles.zip") as arc:
        if sorted(arc.namelist()) != sorted(selection) or hashes.keys() != selection.keys():
            raise ValueError("Incomplete station data")
        for file, r in selection.items():
            raw = arc.read(file)
            if sha(raw) != hashes[file]:
                raise ValueError(file)
            profile, _ = parse(raw)
            if profile["launch_time_utc"][:10].replace("-", "_") != file[-18:-8] or not profile[
                "metadata"
            ]["Station"].startswith(r["station"].split(",")[0]):
                raise ValueError(file)
            meta = {
                "file": file,
                "station": r["station"],
                "day": r["day"],
                "target": r["nearest"],
                "offset": r["offset"],
            }
            g = gradient(profile, raw)
            if g:
                optics.append(dict(**meta, **g))
            matched = abs(r["offset"]) <= 10
            result = compare(profile, models[r["nearest"]]) if matched else None
            if result:
                ozone.append(dict(**meta, **result))
                if r["nearest"] == 91:
                    repeat.append(dict(**meta, **compare(profile, models[456])))
            audit.append(
                dict(
                    **meta,
                    optical=bool(g),
                    ozone="included" if result else ("coverage" if matched else "date"),
                )
            )
    stations = sorted({r["station"] for r in audit})
    summary = {
        "total": len(audit),
        "matched": sum(r["ozone"] != "date" for r in audit),
        "ozone": ozone_summary(ozone),
        "repeat456": ozone_summary(repeat),
        "original91": ozone_summary([r for r in ozone if r["target"] == 91]),
        "by_site": {s: ozone_summary([r for r in ozone if r["station"] == s]) for s in stations},
        "by_day": {str(d): ozone_summary([r for r in ozone if r["target"] == d]) for d in TARGETS},
        "optical_sites": {s: sum(r["station"] == s for r in optics) for s in stations},
        "optics": len(optics),
        "decreasing": sum(r["air_ppm"] < 0 for r in optics),
        "disjoint": sum(r["air_max_ppm"] < r["minimum_ppm"] for r in optics),
    }
    for k in ("pressure_change_kPa", "air_ppm", "air_max_ppm", "required_ppm", "minimum_ppm", "power"):
        summary[k] = np.percentile([r[k] for r in optics], [0, 50, 100]).tolist()
    return summary, {
        k + ".csv": as_csv(v)
        for k, v in {"ozone": ozone, "air": optics, "repeat": repeat, "selection": audit}.items()
    }


if __name__ == "__main__":
    summary, files = report()
    for name, text in files.items():
        with (FOLDER / name).open("x") as f:
            f.write(text)
    save(ROOT / "sondes.json", summary)
