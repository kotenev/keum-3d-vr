"""Reconcile a complete year and compare like calendar windows of two trajectories."""

from pathlib import Path

import numpy as np

from experiments.closure.balance import check
from experiments.closure.surface import DU
from experiments.contrast import history, run
from experiments.discrimination.ozone import history as baseline
from experiments.discrimination.solar import as_csv
from experiments.persistent import read, save, sha
from experiments.stability import transport

from . import ROOT, annual

CSV = Path("mkdocs/assets/equilibrium-daily-2026-12-12.csv")
LAYERS = Path("mkdocs/assets/equilibrium-layers-2026-12-12.csv")


def blocks(k):
    for end in run.ENDS:
        yield run.FOLDER / "full" / k, str(end), 1095 + end
    for end in annual.ENDS:
        yield annual.FOLDER / k, str(end), end


def trace(k):
    p = run.initial(k, "full")
    start = 1095
    initial = p.weights @ p.ozone()
    last = initial
    previous = p.bound.copy()
    records = []
    maps = {}
    for folder, name, end in blocks(k):
        annual.restart(p, folder, name, end)
        if end > annual.START:
            s = read(name + ".json", folder)
            if (s["first"], s["last"]) != (start + 1, end):
                raise ValueError("Record range")
        else:
            s = read(name + ".json", folder)
            if (s["state"], s["light"], s["case"], s["start"], s["end"]) != (
                k,
                k,
                "full",
                start - 1095,
                end - 1095,
            ):
                raise ValueError("Earlier trajectory")
        n = end - start
        with np.load(folder / (name + ".npz")) as f:
            h, terms, sink, profiles = [f[q] for q in ("summary", "terms", "loss", "profile")]
        if (
            h.shape != (n, 4, 23)
            or terms.shape != (n, 2, 20)
            or sink.shape != (n,)
            or profiles.shape != (n, 20)
            or (p.bound < previous).any()
            or profiles.min() < 0
            or sink.min() < 0
            or not all(np.isfinite(v).all() for v in (terms, profiles, sink, p.bound))
        ):
            raise ValueError("Incomplete year")
        check(h.reshape(-1, 23))
        np.testing.assert_allclose(p.weights @ (p.bound - previous) / DU, sink.sum(), rtol=1.0e-11)
        np.testing.assert_allclose(p.weights @ p.ozone(), profiles[-1], rtol=1.0e-13)
        np.testing.assert_allclose(profiles.sum(1), h[:, 0, 0], rtol=1.0e-13)
        np.testing.assert_allclose(terms[:, 0].sum(1), 0.0, atol=1.0e-10)
        delta = terms.sum(1)
        delta[:, 0] -= sink
        np.testing.assert_allclose(
            np.diff(np.vstack((last, profiles)), axis=0), delta, rtol=0.0, atol=1.0e-10
        )
        maps[end - 1095] = p.ozone().sum(1)
        previous = p.bound.copy()
        last = profiles[-1]
        records.extend(zip(h, terms, sink, profiles, strict=True))
        start = end
    if len(records) != 365:
        raise ValueError("Length mismatch")
    h, terms, sink, profiles = map(np.array, zip(*records))
    return initial, h, terms, sink, profiles, maps


def previous(k):
    folder = transport.FOLDER / k
    values = []
    for end in transport.ENDS + transport.FINAL:
        meta = read(str(end) + ".json", folder)
        path = folder / (str(end) + ".npz")
        if sha(path.read_bytes()) != meta["sha"]:
            raise ValueError("Third year source")
        with np.load(path) as a:
            values.extend(a["profile"])
    if len(values) != 274:
        raise ValueError("No matching period")
    return np.array(values)


def summarize(k, branch):
    initial, h, terms, sink, profiles, _ = branch
    old = previous(k)
    main = baseline(history.ARCHIVE / k)[1095:1460]
    rows = []
    for i in range(365):
        rows.append(
            {
                "kind": k,
                "day": i + 1096,
                "mean": h[i, 1, 0],
                "end": h[i, 0, 0],
                "chemistry": terms[i, 1].sum(),
                "deposition": sink[i],
                "down20": terms[i, 0, :8].sum(),
                "reference_mean": main[i, 1, 0],
                "previous_end": old[i - 91].sum() if i >= 91 else None,
                "heat": abs(h[i, :, 18]).max(),
                "atoms": abs(h[i, :, 19]).max(),
                "water": abs(h[i, :, 17]).max(),
            }
        )
    layers = []
    for i in range(20):
        layers.append(
            {
                "kind": k,
                "layer": i + 1,
                "start": initial[i],
                "end": profiles[-1, i],
                "transport": terms[:, 0, i].sum(),
                "chemistry": terms[:, 1, i].sum(),
                "deposition": sink.sum() if i == 0 else 0.0,
            }
        )
    diff = profiles[91:] - old
    change = profiles[-1] - initial
    summary = {
        "start": initial.sum(),
        "end": profiles[-1].sum(),
        "annual": h[:, 1, 0].mean(),
        "change": change.sum(),
        "l1": abs(change).sum(),
        "interval_change": diff.sum(1).mean(),
        "interval_mae": abs(diff.sum(1)).mean(),
        "interval_l1": abs(diff).sum(1).mean(),
        "chemistry": terms[:, 1].sum(),
        "deposition": sink.sum(),
        "down20": terms[:, 0, :8].sum(),
        "annual_main": main[:, 1, 0].mean(),
        "day365_main": main[-1, 0, 0],
        "temperature": h[:, 1, 8].mean(),
        "toa": h[:, 1, 9].mean(),
        "upper": h[:, 1, 20].mean(),
        "ratio_above20": profiles[-1, 8:].sum() / profiles[-1].sum(),
        "upper_change": change[8:].sum(),
        "lower_change": change[:8].sum(),
        "max_heat": abs(h[:, :, 18]).max(),
        "max_water": abs(h[:, :, 17]).max(),
        "max_atoms": abs(h[:, :, 19]).max(),
    }
    return summary, rows, layers


def report():
    results, rows, layers = {}, [], []
    for k in run.KINDS:
        summary, daily, profile = summarize(k, trace(k))
        results[k] = summary
        rows.extend(daily)
        layers.extend(profile)
    gap = np.array([v["mean"] for v in rows]).reshape(2, 365)
    v = gap[0] - gap[1]
    results["gap"] = {
        "mean": v.mean(),
        "minimum": v.min(),
        "maximum": v.max(),
        "positive": int((v > 0).sum()),
    }
    return results, as_csv(rows), as_csv(layers)


if __name__ == "__main__":
    result, csv, layers = report()
    save(ROOT / "annual.json", result)
    for path, text in ((CSV, csv), (LAYERS, layers)):
        with path.open("x") as f:
            f.write(text)
    print(result)
