"""Reconcile five 365-day windows and the complete 4th to 5th year return."""

import numpy as np

from experiments.closure.balance import check
from experiments.closure.continuation import load
from experiments.closure.surface import DU
from experiments.discrimination.solar import as_csv
from experiments.equilibrium import ROOT as PRIOR
from experiments.equilibrium import annual, compare, ledger
from experiments.persistent import read, save

from . import ROOT, fifth
from .sun import ASSETS

CSV = ASSETS / "bench-years.csv"
DAILY = ASSETS / "bench-daily.csv"
LAYERS = ASSETS / "bench-layers.csv"
LIMITS = {
    "relative_end": 0.01,
    "relative_daily": 0.01,
    "relative_profile": 0.01,
    "change_K": 0.1,
    "net_W_m2": 0.5,
}


def trace(k, until=1825):
    if until not in fifth.ENDS:
        raise ValueError("Missing checkpoint")
    p = fifth.initial(k)
    folder = fifth.FOLDER / k
    start = fifth.START
    initial = last = p.weights @ p.ozone()
    old = p.bound.copy()
    records = []
    for end in fifth.ENDS:
        if end > until:
            break
        annual.restart(p, folder, str(end), end)
        meta = read(f"{end}.json", folder)
        if (meta["first"], meta["last"]) != (start + 1, end):
            raise ValueError("Clock mismatch")
        with np.load(folder / f"{end}.npz") as f:
            h, terms, sink, profiles = [f[key] for key in ("summary", "terms", "loss", "profile")]
        n = end - start
        if (
            h.shape != (n, 4, 23)
            or terms.shape != (n, 2, 20)
            or sink.shape != (n,)
            or profiles.shape != (n, 20)
            or not all(np.isfinite(v).all() for v in (terms, sink, profiles, p.bound))
            or min(sink.min(), profiles.min()) < 0
            or (p.bound < old).any()
        ):
            raise ValueError("Missing or invalid data")
        check(h.reshape(-1, 23))
        np.testing.assert_allclose(sink.sum(), p.weights @ (p.bound - old) / DU, rtol=1.0e-11)
        np.testing.assert_allclose(profiles[-1], p.weights @ p.ozone(), rtol=1.0e-13)
        np.testing.assert_allclose(profiles.sum(1), h[:, 0, 0], rtol=1.0e-13)
        np.testing.assert_allclose(terms[:, 0].sum(1), 0.0, atol=1.0e-10)
        delta = terms.sum(1)
        delta[:, 0] -= sink
        np.testing.assert_allclose(
            np.diff(np.vstack([last, profiles]), axis=0), delta, rtol=0.0, atol=1.0e-10
        )
        old = p.bound.copy()
        last = profiles[-1]
        records.extend(zip(h, terms, sink, profiles, strict=True))
        start = end
    return initial, *map(np.array, zip(*records))


def annual_stats(h, ref):
    if h.shape != (365, 4, 23):
        raise ValueError("Incomplete year")
    check(h.reshape(-1, 23))
    obs = compare.measure(h[:, 1, 0], ref)
    return {
        "mean_DU": h[:, 1, 0].mean(),
        "end_DU": h[-1, 0, 0],
        "ground_K": h[:, 1, 8].mean(),
        "toa": h[:, 1, 9].mean(),
        "upper": h[:, 1, 20].mean(),
        "net_W_m2": (h[:, 1, 9] - h[:, 1, 20]).mean(),
        "monthly_mae": obs["mae"],
        "monthly_bias": obs["mean_bias"],
        "centered_mae": obs["centered_mae"],
        "heat_max": abs(h[:, :, 18]).max(),
        "water_max": abs(h[:, :, 17]).max(),
        "atoms_max": abs(h[:, :, 19]).max(),
    }


def report():
    rows, daily, layers = [], [], []
    ref = read("comparison.json", PRIOR)["reference"]
    result = {"limits": LIMITS}
    trajectories = {}
    for k in fifth.KINDS:
        _, steps, history = load(ROOT / "unmodified", k)
        if steps != 96 * len(history) or len(history) < 1825:
            raise ValueError("Not five years")
        for i in range(5):
            window = np.array(history[365 * i : 365 * (i + 1)])
            rows.append(dict(kind=k, scheme="original", year=i + 1, **annual_stats(window, ref)))
        _, before, _, _, previous, _ = ledger.trace(k)
        initial, h, terms, sink, profiles = trace(k)
        np.testing.assert_allclose(initial, previous[-1], rtol=1.0e-14)
        trajectories[k] = h[:, 1, 0]
        for year, v in [(4, before), (5, h)]:
            rows.append(dict(kind=k, scheme="limited", year=year, **annual_stats(v, ref)))
        gap = h[:, 1, 0] - before[:, 1, 0]
        layer_error = abs(profiles - previous).sum(1)
        scale = before[:, 1, 0].mean()
        stats = {
            "relative_end": abs(profiles[-1].sum() / initial.sum() - 1.0),
            "relative_daily": abs(gap).mean() / scale,
            "relative_profile": layer_error.mean() / scale,
            "change_K": (h[:, 1, 8] - before[:, 1, 8]).mean(),
            "net_W_m2": rows[-1]["net_W_m2"],
        }
        # Phase correction on common support only. No interpolation of the forward chemistry.
        d = np.arange(1, 365)
        shifted = np.interp(d - 0.2422, np.arange(365), before[:, 1, 0])
        result[k] = {
            "days_archived": len(history),
            "start": initial.sum(),
            "end": profiles[-1].sum(),
            "chemical": terms[:, 1].sum(),
            "deposited": sink.sum(),
            "change": profiles[-1].sum() - initial.sum(),
            "daily_mae": abs(gap).mean(),
            "phase_aligned_mae": abs(h[1:, 1, 0] - shifted).mean(),
            "profile_l1": layer_error.mean(),
            "tests": stats,
            "within": {key: bool(abs(v) < LIMITS[key]) for key, v in stats.items()},
        }
        for i in range(365):
            daily.append(
                {
                    "kind": k,
                    "day": i + 1461,
                    "mean_DU": h[i, 1, 0],
                    "previous_DU": before[i, 1, 0],
                    "original_DU": history[i + 1460][1, 0],
                    "end_DU": h[i, 0, 0],
                    "profile_l1": layer_error[i],
                    "chemistry": terms[i, 1].sum(),
                    "deposition": sink[i],
                    "ground_K": h[i, 1, 8],
                    "toa": h[i, 1, 9],
                    "upper": h[i, 1, 20],
                }
            )
        for j in range(20):
            layers.append(
                {
                    "kind": k,
                    "layer": j + 1,
                    "initial": initial[j],
                    "end": profiles[-1, j],
                    "chemistry": terms[:, 1, j].sum(),
                    "transport": terms[:, 0, j].sum(),
                    "loss": sink.sum() if j == 0 else 0.0,
                    "mae": abs(profiles[:, j] - previous[:, j]).mean(),
                }
            )
    x = trajectories["inverse"] - trajectories["outside"]
    result["gap"] = {
        "mean": x.mean(),
        "minimum": x.min(),
        "maximum": x.max(),
        "positive": int((x > 0).sum()),
    }
    result["annual"] = rows
    return result, as_csv(rows), as_csv(daily), as_csv(layers)


if __name__ == "__main__":
    result, *files = report()
    save(ROOT / "years.json", result)
    for path, content in zip((CSV, DAILY, LAYERS), files, strict=True):
        with path.open("x") as f:
            f.write(content)
