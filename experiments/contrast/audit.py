"""Reconcile each restart, including oxygen stored on the surface."""

from pathlib import Path

import numpy as np

from experiments.closure.balance import check
from experiments.closure.surface import DU
from experiments.discrimination.solar import as_csv
from experiments.persistent import read, sha
from experiments.seasonal.direct import restore
from experiments.seasonal.mesh import KINDS

from . import run

CSV = Path("mkdocs/assets/contrast-days-2026-12-12.csv")


def trace(state, case):
    p = run.initial(state, case)
    folder = run.FOLDER / case / state
    hourly = [run.level(p)[None]]
    start = 0
    last = p.weights @ p.ozone()
    initial = last.sum()
    previous = p.bound.copy()
    rows = []
    for end in run.ENDS:
        path = folder / f"{end}.npz"
        if read(f"{end}.json", folder) != {
            "sha": sha(path.read_bytes()),
            "start": start,
            "end": end,
            "state": state,
            "light": p.kind,
            "case": case,
        }:
            raise ValueError(path)
        with np.load(path) as a:
            h, terms, loss, profile, bound, fields = [
                a[k] for k in ("summary", "terms", "loss", "profile", "bound", "hourly")
            ]
            n = end - start
            if (
                h.shape != (n, 4, 23)
                or terms.shape != (n, 2, 20)
                or loss.shape != (n,)
                or fields.shape != (n, 24, 32, 8)
                or profile.shape != (n, 20)
                or (bound < previous).any()
                or profile.min() < 0
                or fields.min() < 0
                or loss.min() < 0
                or not all(np.isfinite(v).all() for v in (terms, loss, bound, profile, fields))
            ):
                raise ValueError("Invalid budget")
            check(h.reshape(-1, 23))
            p.bound[:] = bound
            restore(p, a)
            if p.time != (1095 + end) * 86400:
                raise ValueError("Incomplete checkpoint")
        np.testing.assert_array_equal(fields[-1, -1], run.level(p))
        np.testing.assert_allclose(p.weights @ (bound - previous) / DU, loss.sum(), rtol=1e-11)
        np.testing.assert_allclose(
            p.weights @ (fields[:, -1] * p.dz[2:10] / DU), profile[:, 2:10], rtol=1e-13
        )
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
                    "state": state,
                    "case": case,
                    "light": p.kind,
                    "day": 1096 + start + i,
                    "end_DU": h[i, 0, 0],
                    "mean_DU": h[i, 1, 0],
                    "change": h[i, 0, 0] - initial,
                    "chemistry": terms[i, 1].sum(),
                    "deposition": loss[i],
                    "partial_DU": profile[i, 2:10].sum(),
                    "down_20km": terms[i, 0, :8].sum(),
                    "heat": abs(h[i, :, 18]).max(),
                    "atoms": abs(h[i, :, 19]).max(),
                    "water": abs(h[i, :, 17]).max(),
                }
            )
        hourly.append(fields.reshape(-1, 32, 8))
        previous = bound
        last = profile[-1]
        start = end
    return rows, np.concatenate(hourly).reshape(-1, 4, 8, 8)


def split(ii, oo, io, oi):
    """First letter is inherited state, second the new lighting."""
    illumination = 0.5 * ((ii - io) + (oi - oo))
    inherited = 0.5 * ((ii - oi) + (io - oo))
    np.testing.assert_allclose(illumination + inherited, ii - oo, rtol=1e-12, atol=1e-12)
    return {
        "total": ii - oo,
        "light": illumination,
        "state": inherited,
        "interaction": (ii - io) - (oi - oo),
    }


def report():
    runs, summary, series = {}, {}, []
    for case in run.CASES:
        for state in KINDS:
            rows, fields = trace(state, case)
            runs[case, state] = fields
            series.extend(rows)
            key = case + "_" + state
            summary[key] = {
                "end": rows[-1]["end_DU"],
                "change": rows[-1]["change"],
                "mean": np.mean([r["mean_DU"] for r in rows]),
                "last30": np.polyfit(np.arange(30), [r["mean_DU"] for r in rows[-30:]], 1)[0],
                "down": sum(r["down_20km"] for r in rows),
                "chemistry": sum(r["chemistry"] for r in rows),
                "deposition": sum(r["deposition"] for r in rows),
            }
            np.testing.assert_array_equal(fields[0], runs["full", state][0])
    for key in ("end", "change", "mean"):
        summary[key] = split(*(summary[c + "_" + k][key] for c in ("full", "cross") for k in KINDS))
    return summary, as_csv(series), runs
