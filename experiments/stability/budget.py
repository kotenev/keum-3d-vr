"""Reconcile atom, deposition and layer ledgers against live-run checkpoints."""

from pathlib import Path

import numpy as np

from experiments.closure import ROOT as PREVIOUS
from experiments.closure import surface
from experiments.closure.balance import check
from experiments.discrimination.ozone import history
from experiments.discrimination.solar import as_csv
from experiments.persistent import read, save, sha
from experiments.seasonal.direct import restore
from experiments.seasonal.mesh import KINDS

from . import ROOT, transport, year

CSV = Path("mkdocs/assets/stability-year-2026-12-12.csv")


def branch(kind, method):
    if method == "limited":
        d, ends = transport.FOLDER / kind, transport.ENDS + transport.FINAL
    elif method == "deposition":
        d, ends = year.FOLDER / kind, year.ENDS
    else:
        raise ValueError(method)
    p = year.source(kind)
    initial = p.weights @ p.ozone()
    last = initial
    previous = p.bound.copy()
    start = 822
    rows = []
    for end in ends:
        path = d / f"{end}.npz"
        if read(f"{end}.json", d) != {"first": start, "last": end, "sha": sha(path.read_bytes())}:
            raise ValueError(path)
        with np.load(path) as a:
            h, terms, loss, profile, bound = [
                a[k] for k in ("summary", "terms", "loss", "profile", "bound")
            ]
            n = end - start + 1
            if (
                h.shape != (n, 4, 23)
                or terms.shape != (n, 2, 20)
                or loss.shape != (n,)
                or profile.shape != (n, 20)
                or (bound < previous).any()
                or profile.min() < 0
                or loss.min() < 0
                or not all(np.isfinite(v).all() for v in (terms, loss, bound, profile))
            ):
                raise ValueError("Invalid budget")
            check(h.reshape(-1, 23))
            p.bound[:] = bound
            restore(p, a)
            if p.time != 86400 * end:
                raise ValueError("Incomplete checkpoint")
        np.testing.assert_allclose(p.weights @ (bound - previous) / surface.DU, loss.sum(), rtol=1e-11)
        np.testing.assert_allclose(profile[-1], p.weights @ p.ozone(), rtol=1e-13)
        np.testing.assert_allclose(profile.sum(1), h[:, 0, 0], rtol=1e-13)
        np.testing.assert_allclose(terms[:, 0].sum(1), 0, atol=1e-10)
        delta = terms.sum(1)
        delta[:, 0] -= loss
        np.testing.assert_allclose(
            np.diff(np.vstack((last, profile)), axis=0), delta, rtol=0.0, atol=1e-10
        )
        for i in range(n):
            rows.append(
                {
                    "kind": kind,
                    "method": method,
                    "day": i + start,
                    "end_DU": h[i, 0, 0],
                    "mean_DU": h[i, 1, 0],
                    "chemistry": terms[i, 1].sum(),
                    "deposition": loss[i],
                    "middle_DU": profile[i, 5:8].sum(),
                    "middle_chem": terms[i, 1, 5:8].sum(),
                    "middle_transport": terms[i, 0, 5:8].sum(),
                    "down_20km": terms[i, 0, :8].sum(),
                    "heat": abs(h[i, :, 18]).max(),
                    "atoms": abs(h[i, :, 19]).max(),
                    "water": abs(h[i, :, 17]).max(),
                }
            )
        last = profile[-1]
        previous = bound
        start = end + 1
    if len(rows) != 274:
        raise ValueError("Wrong length")
    stats = {
        key: sum(r[key] for r in rows)
        for key in ("deposition", "chemistry", "middle_chem", "middle_transport", "down_20km")
    }
    stats.update(
        middle_change=last[5:8].sum() - initial[5:8].sum(), column_change=last.sum() - initial.sum()
    )
    np.testing.assert_allclose(
        stats["chemistry"] - stats["deposition"], stats["column_change"], rtol=0.0, atol=1e-9
    )
    return rows, stats


def annual(kind):
    h = history(ROOT / "day1095" / kind)
    if len(h) != 1095:
        raise ValueError("Wrong checkpoint")
    np.testing.assert_array_equal(history(PREVIOUS / "day821" / kind), h[:821])
    check(h.reshape(-1, 23))
    d = surface.FOLDER / "uptake" / kind
    warm = []
    hashes = read("run.json", d)["files"]
    for i in range(1, 92):
        path = d / f"{i}.npz"
        if sha(path.read_bytes()) != hashes[str(i)]:
            raise ValueError(path)
        with np.load(path) as f:
            warm.append(f["summary"][:2, 0])
    warm = np.array(warm)
    info = {}
    data = {"original": h[730:, :2, 0]}
    for method in ("deposition", "limited"):
        rows, stats = branch(kind, method)
        data[method] = np.vstack([warm, [[r["end_DU"], r["mean_DU"]] for r in rows]])
        info[method] = stats
    initial = h[729, 0, 0]
    result = {}
    for method, a in data.items():
        end, mean = a.T
        result[method] = {
            "start": initial,
            "end": end[-1],
            "change": end[-1] - initial,
            "mean": mean.mean(),
            "last90_slope": np.polyfit(np.arange(90), mean[-90:], 1)[0],
            "min": end.min(),
            "max": end.max(),
            "day_min": int(np.argmin(end)) + 731,
            "previous_year_bias": (mean - h[365:730, 1, 0]).mean(),
            "previous_year_mae": abs(mean - h[365:730, 1, 0]).mean(),
        }
    result["budgets"] = info
    result["years"] = [h[j : j + 365, 1, 0].mean() for j in (0, 365, 730)]
    records = [
        dict(
            kind=kind,
            day=731 + i,
            previous_year=h[365 + i, 1, 0],
            **{k + "_end": v[i, 0] for k, v in data.items()},
            **{k + "_mean": v[i, 1] for k, v in data.items()},
        )
        for i in range(365)
    ]
    return result, records


def report():
    result, records = {}, []
    for k in KINDS:
        result[k], rows = annual(k)
        records.extend(rows)
    return result, as_csv(records)


if __name__ == "__main__":
    result, csv = report()
    save(ROOT / "budget.json", result)
    with CSV.open("x") as f:
        f.write(csv)
