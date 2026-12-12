"""Resolve all eight combinations of horizontal, height and clock refinement."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from itertools import permutations, product

import numpy as np

from experiments.discrimination.solar import as_csv
from experiments.equilibrium import mesh
from experiments.persistent import save

from . import ASSETS, ROOT, mature, spatial

LEVELS = ((16, 24), (80, 120), (225, 150))
FACTORS = ("horizontal", "vertical", "time")
CASES = tuple(product(*LEVELS))
CSV = ASSETS / "returnmap-factor.csv"


def contributions(errors):
    """Mean reduction of L1 to the joint fine run over six refinement orders."""
    out = np.zeros(3)
    for order in permutations(range(3)):
        bits = [0] * 3
        last = errors[(0, 0, 0)]
        for idx in order:
            bits[idx] = 1
            now = errors[tuple(bits)]
            out[idx] += (last - now) / 6
            last = now
    np.testing.assert_allclose(out.sum(), errors[(0, 0, 0)] - errors[(1, 1, 1)], atol=1.0e-13)
    return dict(zip(FACTORS, out, strict=True))


def report():
    result = {}
    rows = []
    for kind in mesh.KINDS:
        ref = mature.load(CASES[-1], kind)[0]
        errors = {}
        for bits, case in zip(product((0, 1), repeat=3), CASES, strict=True):
            v, h, _m = mature.load(case, kind)
            values = np.array(
                [spatial.intersect(a, b, case[0], 24) for a, b in zip(v, ref, strict=True)]
            )
            mean = values.mean(0)
            errors[bits] = mean[4]
            rows.append(
                {
                    "kind": kind,
                    "n": case[0],
                    "z": case[1],
                    "dt": case[2],
                    "cloud": mean[4],
                    "cover": mean[3],
                    "column": mean[5],
                    "relative": mean[4] / mean[8],
                    "end_DU": h[-1, 0],
                    "mean_toa": h[:, 9].mean(),
                }
            )
        result[kind] = contributions(errors)
    return result, as_csv(rows)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--jobs", type=int, default=4)
    args = cli.parse_args()
    mature.FOLDER.mkdir(exist_ok=True, parents=True)
    order = sorted(CASES, key=lambda c: -(c[0] ** 2) * c[1] / c[2])
    with ProcessPoolExecutor(args.jobs) as pool:
        list(pool.map(mature.run, [(c, k) for c in order for k in mesh.KINDS]))
    data, csv = report()
    with CSV.open("x") as f:
        f.write(csv)
    save(ROOT / "contributions.json", data)
    print(data)
