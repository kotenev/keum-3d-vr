"""Sensitivity of the paired loss to changes of the same observations for both models."""

from pathlib import Path

import numpy as np
from scipy.optimize import brentq

from experiments.discrimination.solar import as_csv
from experiments.persistent import save
from experiments.persistent.run import DU
from experiments.validation.sondes import EDGES

from . import ROOT, audit, score, transfer

CSV = Path("mkdocs/assets/contrast-envelope-2026-12-12.csv")


def box(profile):
    rows = [
        r
        for r in profile["rows"]
        if r["O3_number_density_m3"] is not None and EDGES[0] - 50 < r["altitude_m"] < EDGES[-1] + 50
    ]
    z, n, u = np.array(
        [
            [r[k] for r in rows]
            for k in ("altitude_m", "O3_number_density_m3", "O3_reported_uncertainty_percent")
        ],
        float,
    )
    if not np.isfinite(u).all() or u.min() < 0:
        raise ValueError("No replacement for missing uncertainty")
    width = np.maximum(0.0, np.minimum(EDGES[1:, None], z + 50) - np.maximum(EDGES[:-1, None], z - 50))
    return np.array(
        [width @ (n * v) / DU for v in (np.maximum(0, 1 - u / 100), np.ones_like(n), 1 + u / 100)]
    )


def bounds(pred, lo, hi):
    if (lo < 0).any() or (lo > hi).any() or lo.sum() <= 0:
        raise ValueError("Invalid denominator")
    a, b = pred
    # For any candidate ratio t, optimize numerator - t * denominator.
    # Per layer, only endpoints and the two absolute-value kinks matter.
    points = np.vstack([lo, hi, np.clip(a, lo, hi), np.clip(b, lo, hi)])
    numer = abs(points - a) - abs(points - b)
    radius = 1 + abs(a - b).sum() / lo.sum()

    def root(extreme):
        return brentq(lambda t: extreme(numer - t * points, axis=0).sum(), -radius, radius, xtol=1.0e-14)

    return root(np.min), root(np.max)


def report(runs):
    rows = []
    result = {}
    for confirmation in (False, True):
        split = "later" if confirmation else "earlier"
        obs, _ = score.observations(confirmation)
        flagged = []
        for r in transfer.samples(obs, runs, False):
            a, b = r["pred"][:2]
            lo, y, hi = box(obs[r["file"]][0])
            np.testing.assert_allclose(y, r["y"], atol=1.0e-12)
            profile = obs[r["file"]][0]
            if all(
                x["O3_reported_uncertainty_percent"] == 99.999
                for x in profile["rows"]
                if x["O3_number_density_m3"] is not None
                and EDGES[0] - 50 < x["altitude_m"] < EDGES[-1] + 50
            ):
                flagged.append(r["file"])
            row = {"split": split, "station": r["station"], "file": r["file"]}
            for name, v in (("low", lo), ("center", y), ("high", hi)):
                row[name] = (abs(a - v).sum() - abs(b - v).sum()) / v.sum()
            for key, l, h in (
                ("reported", lo, hi),
                ("one", 0.99 * y, 1.01 * y),
                ("five", 0.95 * y, 1.05 * y),
            ):
                lower, upper = bounds((a, b), l, h)
                if not lower - 1.0e-12 <= row["center"] <= upper + 1.0e-12:
                    raise ValueError("Unenclosed value")
                row[key + "_min"] = lower
                row[key + "_max"] = upper
            rows.append(row)
        current = [r for r in rows if r["split"] == split]
        sites = transfer.groups(current)
        means = {
            k: np.mean([np.mean([r[k] for r in subset]) for subset in sites.values()])
            for k in list(current[0])[3:]
        }
        stable = {
            k: [sum(r[k + "_max"] < 0 for r in current), sum(r[k + "_min"] > 0 for r in current)]
            for k in ("one", "five", "reported")
        }
        retained = [r for r in current if r["file"] not in flagged]
        clean = transfer.groups(retained)
        if clean.keys() != sites.keys():
            raise ValueError("Station lost")
        result[split] = {
            "mean": means,
            "stable": stable,
            "constant_99_999": flagged,
            "sensitivity": {
                k: np.mean([np.mean([r[k] for r in subset]) for subset in clean.values()]) for k in means
            },
            "sensitivity_wins": sum(bool(r["center"] < 0) for r in retained),
        }
    return result, as_csv(rows)


if __name__ == "__main__":
    result, csv = report(audit.report()[2])
    save(ROOT / "envelope.json", result)
    with CSV.open("x") as f:
        f.write(csv)
    print(result)
