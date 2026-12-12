"""One-day factorial experiment on all 32 combinations of five model inputs."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from math import comb
from pathlib import Path
import numpy as np
from experiments.persistent import save
from experiments.trajectory.run import archive
from . import ROOT
from .switch import initial, field

FACTORS = ("ozone", "other_neutrals", "weather_and_water", "upper", "light")
COUNT = 2**len(FACTORS)


def hybrid(mask, day=129):
    if mask not in range(COUNT) or day not in (129, 257):
        raise ValueError(mask)
    kind = "inverse" if mask & 16 else "outside"
    a, b = [initial(k, kind, "base" if day == 129 else "late") for k in ("inverse", "outside")]
    if mask & 1:
        b.gas[..., 5] = a.gas[..., 5]
    if mask & 2:
        ids = [i for i in range(22) if i not in (5, 12)]
        b.gas[..., ids] = a.gas[..., ids]
    if mask & 4:
        b.gas[..., 12] = a.gas[..., 12]
        for name in ("ground", "t", "store", "water", "u", "v", "albedo"):
            getattr(b, name)[:] = getattr(a, name)
    if mask & 8:
        b.plasma.y[:] = a.plasma.y
    # Mixed columns describe synthetic initial conditions. Check conservation
    # against each intervention's actual inventories, keeping absolute solar time.
    b.start = b.inventory()
    b.start_water = b.total_water()
    b.chemical_water = b.evap = b.precip = 0.
    return b


def simulate(task):
    folder, mask, day = task
    p = hybrid(mask, day)
    samples, errors = [field(p)], []
    for _ in range(96):
        row, _ = p.step(900.)
        samples.append(field(p))
        errors.append(row[17:20])
    archive(folder, str(mask), ozone=np.asarray(samples), weights=p.weights, errors=errors,
            start=p.start, water0=p.start_water)
    print(mask, p.weights @ samples[-1].sum(1), flush=True)


def allocation(values):
    """Average marginal change over all orders of replacing the input groups."""
    if len(values) != COUNT:
        raise ValueError("Incomplete factorial design")
    n = len(FACTORS)
    result = []
    for j in range(n):
        bit = 1 << j
        effect = sum((values[i | bit]-values[i])/(n*comb(n-1, i.bit_count()))
                     for i in range(COUNT) if not i & bit)
        result.append(effect)
    np.testing.assert_allclose(np.sum(result, axis=0), values[-1]-values[0], atol=2.e-12)
    return np.stack(result)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path)
    cli.add_argument("--day", type=int, choices=(129, 257), default=129)
    cli.add_argument("--jobs", type=int, default=4)
    opt = cli.parse_args()
    if opt.root is None:
        opt.root = ROOT/("factors" if opt.day == 129 else "factors257")
    opt.root.mkdir(parents=True, exist_ok=False)
    save(opt.root/"design.json", dict(bits=FACTORS, dt_seconds=900, day=opt.day, interventions=COUNT))
    with ProcessPoolExecutor(opt.jobs) as pool:
        list(pool.map(simulate, [(opt.root, i, opt.day) for i in range(COUNT)]))
