"""Blocked year transfer, with a station-only negative control."""

from pathlib import Path

import numpy as np

from experiments.discrimination.solar import as_csv
from experiments.persistent import save
from experiments.persistent.run import DU
from experiments.validation.sondes import layer_columns

from . import ROOT, audit, score

CSV = Path("mkdocs/assets/contrast-transfer-2026-12-12.csv")


def interpolate(field, lat, lon):
    """Piecewise bilinear in centre latitude/longitude, zonal mean at a pole."""
    if not -90 <= lat <= 90 or field.shape[1:3] != (4, 8):
        raise ValueError("Invalid coordinates")
    x = ((lon + 1.25) / 45 - 0.5) % 8
    j = int(x)
    fx = x - j
    col = field[:, :, j] * (1 - fx) + field[:, :, (j + 1) % 8] * fx
    y = (lat + 67.5) / 45
    if y <= 0 or y >= 3:
        i = 0 if y <= 0 else 3
        f = 2 * abs(y - i)
        return (1 - f) * col[:, i] + f * field[:, i].mean(1)
    i = int(y)
    return col[:, i] * (1 - y + i) + col[:, i + 1] * (y - i)


def samples(obs, runs, bilinear):
    result = []
    for name, (profile, r, hour) in obs.items():
        fields = np.stack([score.at(runs[pair], hour) for pair in score.PAIRS])
        _, _, width, y, pred = layer_columns(profile, fields)
        if bilinear:
            pred = interpolate(fields, profile["latitude_deg"], profile["longitude_deg"]) * width / DU
        if not (
            np.isfinite(pred).all() and (pred > 0).all() and np.isfinite(y).all() and (y >= 0).all()
        ):
            raise ValueError("Nonphysical layers")
        result.append(
            {
                "file": name,
                "station": r["station"],
                "year": r["year"],
                "width": width,
                "y": y,
                "pred": pred,
            }
        )
    return result


def estimate(train, row):
    if not train or any(v["station"] != row["station"] or v["year"] == row["year"] for v in train):
        raise ValueError("Station or year leakage")
    baseline = np.mean([v["y"] / v["width"] for v in train], axis=0) * row["width"]
    mean = np.mean([v["pred"][:2] / v["width"] for v in train], axis=0)
    corrected = row["pred"][:2] / mean * (baseline / row["width"])
    return baseline, corrected


def optimum(target, delta, weight):
    # L1 is the sum of weighted distances to the knots target/delta.
    active = delta != 0
    if not active.any():
        return 0.0
    knots = target[active] / delta[active]
    order = np.argsort(knots)
    mass = np.cumsum((abs(delta) * weight)[active][order])
    return float(np.clip(knots[order[np.searchsorted(mass, mass[-1] / 2)]], 0, 1))


def groups(train):
    return {s: [v for v in train if v["station"] == s] for s in sorted({v["station"] for v in train})}


def tune(train):
    knots = []
    for site in groups(train).values():
        if len({v["year"] for v in site}) != 2:
            raise ValueError("Expected two training years")
        for r in site:
            base, cal = estimate([v for v in site if v["year"] != r["year"]], r)
            knots.append(
                (
                    np.broadcast_to(r["y"] - base, cal.shape),
                    cal - base,
                    np.full_like(cal, 1 / (len(site) * r["y"].sum())),
                )
            )
    return optimum(*(np.stack(a) for a in zip(*knots)))


def metrics(rows):
    names = [r["station"] for r in rows]

    def data(k):
        return np.array([r[k] for r in rows])

    contrasts = {k: score.paired(data(k), names) for k in ("total", "state", "light", "interaction")}
    for label in ("cal", "blend", "half"):
        contrasts[label] = score.paired(data(label + "_i") - data(label + "_o"), names)
    keys = ["base", "ii", "oo", "cal_i", "cal_o", "blend_i", "blend_o"]
    for k in keys[1:]:
        contrasts[k + "_vs_base"] = score.paired(data(k) - data("base"), names)
    means = {
        k: {
            "flights": data(k).mean(),
            "stations": np.mean([np.mean([r[k] for r in site]) for site in groups(rows).values()]),
        }
        for k in keys
    }
    return {"means": means, "contrasts": contrasts}


def validate(train, test, mode):
    a = tune(train)
    sites = groups(train)
    if sites.keys() != groups(test).keys():
        raise ValueError("Missing validation station")
    rows = []
    for r in test:
        history = sites[r["station"]]
        if max(x["year"] for x in history) >= r["year"]:
            raise ValueError("Temporal leakage")
        baseline, corrected = estimate(history, r)
        pred = np.vstack((r["pred"], baseline, corrected, baseline + a * (corrected - baseline)))
        loss = abs(pred - r["y"]).sum(1) / r["y"].sum()
        keys = score.KEYS + ["base", "cal_i", "cal_o", "blend_i", "blend_o"]
        rows.append(
            dict(
                mode=mode,
                file=r["file"],
                station=r["station"],
                year=r["year"],
                **dict(zip(keys, loss, strict=True)),
                **audit.split(*loss[:4]),
            )
        )
    return dict(alpha=a, **metrics(rows)), rows


def report(runs):
    early, _ = score.observations()
    later, excluded = score.observations(True)
    rows = []
    summary = {"accepted": len(later), "excluded": excluded}
    for mode in ("cell", "bilinear"):
        train, test = [samples(obs, runs, mode == "bilinear") for obs in (early, later)]
        summary[mode], new = validate(train, test, mode)
        rows.extend(new)
        raw = [audit.split(*(abs(r["pred"][:4] - r["y"]).sum(1) / r["y"].sum())) for r in train]
        summary[mode]["earlier"] = {
            k: score.paired([v[k] for v in raw], [r["station"] for r in train])
            for k in ("total", "light")
        }
    return summary, as_csv(rows)


if __name__ == "__main__":
    result, csv = report(audit.report()[2])
    save(ROOT / "transfer.json", result)
    with CSV.open("x") as f:
        f.write(csv)
