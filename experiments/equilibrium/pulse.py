"""Measure memory of opposite, oxygen-conserving ozone perturbations."""

from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from experiments.closure.balance import check
from experiments.closure.surface import DU
from experiments.discrimination.solar import as_csv
from experiments.persistent import read, save, sha
from experiments.seasonal.direct import pack, restore
from experiments.seasonal.mesh import KINDS
from experiments.stability import year
from experiments.trajectory.run import archive

from . import ROOT, annual

FOLDER = ROOT / "pulse"
CSV = Path("mkdocs/assets/equilibrium-pulse-2026-12-12.csv")
DAYS = 45
FRACTION = 0.05


def perturb(p, sign):
    if sign not in (-1, 1):
        raise ValueError("Invalid pulse")
    delta = p.gas[:, :, 5] * sign * FRACTION
    if np.any(1.5 * delta > p.gas[:, :, 3]):
        raise ValueError("Insufficient molecular oxygen")
    old = p.inventory()
    p.gas[:, :, 5] += delta
    p.gas[:, :, 3] -= 1.5 * delta
    np.testing.assert_allclose(p.inventory(), old, rtol=1.0e-13)


def run(task):
    kind, sign = task
    label = f"{kind}{sign:+d}"
    if (FOLDER / (label + ".json")).exists():
        return
    p = annual.initial(kind)
    perturb(p, sign)
    rows = []
    for i in range(DAYS):
        rows.append(year.day(p))
        if (i + 1) % 15 == 0:
            print(label, i + 1, rows[-1][0][0, 0], flush=True)
    h, terms, loss, profile = map(np.array, zip(*rows))
    digest = archive(
        FOLDER, label, summary=h, terms=terms, loss=loss, profile=profile, bound=p.bound, **pack(p)
    )
    save(FOLDER / (label + ".json"), {"sha": digest})


def branch(kind, sign):
    label = f"{kind}{sign:+d}"
    path = FOLDER / (label + ".npz")
    if sha(path.read_bytes()) != read(label + ".json", FOLDER)["sha"]:
        raise ValueError(path)
    p = annual.initial(kind)
    perturb(p, sign)
    first = p.weights @ p.ozone()
    with np.load(path) as a:
        h, terms, loss, profile = [a[k] for k in ("summary", "terms", "loss", "profile")]
        check(h.reshape(-1, 23))
        np.testing.assert_allclose(p.weights @ (a["bound"] - p.bound) / DU, loss.sum(), rtol=1.0e-11)
        p.bound[:] = a["bound"]
        restore(p, a)
    if p.time != (annual.START + DAYS) * 86400:
        raise ValueError("Epoch mismatch")
    np.testing.assert_allclose(profile.sum(1), h[:, 0, 0])
    np.testing.assert_allclose(profile[-1], p.weights @ p.ozone())
    values = np.vstack((first, profile))
    delta = terms.sum(1)
    delta[:, 0] -= loss
    np.testing.assert_allclose(np.diff(values, axis=0), delta, rtol=0.0, atol=1.0e-10)
    return values


def report():
    rows = []
    summary = {}
    for k in KINDS:
        a, b = [branch(k, s) for s in (-1, 1)]
        diff = b - a
        p = annual.initial(k)
        profiles = [p.weights @ p.ozone()]
        for end in annual.ENDS:
            if len(profiles) > DAYS:
                break
            with np.load(annual.FOLDER / k / f"{end}.npz") as f:
                profiles.extend(f["profile"])
        mid = np.asarray(profiles[: DAYS + 1])
        np.testing.assert_allclose(0.5 * (a[0] + b[0]), mid[0], rtol=1.0e-12)
        scale = diff[0].sum()
        for i in range(DAYS + 1):
            rows.append(
                {
                    "kind": k,
                    "day": i,
                    "minus": a[i].sum(),
                    "base": mid[i].sum(),
                    "plus": b[i].sum(),
                    "signed": diff[i].sum() / scale,
                    "l1": abs(diff[i]).sum() / scale,
                    "nonlinear": abs(0.5 * (a[i] + b[i]) - mid[i]).sum() / scale,
                }
            )
        summary[k] = [r for r in rows if r["kind"] == k and r["day"] in (0, 1, 7, 15, 30, 45)]
    return summary, as_csv(rows)


if __name__ == "__main__":
    FOLDER.mkdir(exist_ok=True, parents=True)
    with ProcessPoolExecutor(4) as pool:
        list(pool.map(run, [(k, s) for k in KINDS for s in (-1, 1)]))
    result, csv = report()
    save(ROOT / "pulse.json", result)
    with CSV.open("x") as f:
        f.write(csv)
