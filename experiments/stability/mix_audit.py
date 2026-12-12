"""Separate changes to the physical model from changes with resolution."""

from itertools import pairwise
from pathlib import Path

import numpy as np

from experiments.discrimination.solar import as_csv
from experiments.persistent import save
from experiments.seasonal.mesh import KINDS

from . import ROOT, mixing
from .cloud_audit import compare, load

CSV = Path("mkdocs/assets/stability-mixing-2026-12-12.csv")


def decompose(a, b):
    (_, p), ((_, _, w), q) = a, b
    error = np.einsum("tscz,c->sz", np.abs(p - q), w) / len(p)
    result = compare(a, b)
    np.testing.assert_allclose(error[:2].sum(), result["phase_l1"], rtol=1e-13)
    return dict(
        **result,
        liquid=error[0].sum(),
        ice=error[1].sum(),
        rain=error[2].sum(),
        low_liquid=error[0, :2].sum(),
        layers=error.tolist(),
    )


def report():
    rows, results = [], {}
    for k in KINDS:
        a = [load(z, dt, k) for z, dt in mixing.CASES]
        b = [load(z, dt, k, mixing.FOLDER) for z, dt in mixing.CASES]
        rows.extend(item[0][0] for item in b)
        results[k] = {
            "without": [decompose(x, y) for x, y in pairwise(a)],
            "mixed": [decompose(x, y) for x, y in pairwise(b)],
            "shift": [decompose(x, y) for x, y in zip(a, b)],
        }
    return {"rows": rows, "metrics": results}, as_csv(rows)


if __name__ == "__main__":
    result, csv = report()
    save(ROOT / "mixing.json", result)
    with CSV.open("x") as f:
        f.write(csv)
