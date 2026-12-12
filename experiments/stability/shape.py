"""Separate profile shape (total variation) from the amount of ozone."""

import numpy as np

from experiments.persistent import save
from experiments.seasonal.mesh import KINDS
from experiments.validation.sondes import layer_columns

from . import ROOT, profiles, year


def decompose(y, pred):
    if (y < 0).any() or (pred < 0).any() or y.sum() <= 0 or (pred.sum(axis=-1) <= 0).any():
        raise ValueError("Nonpositive partial column")
    mass = pred.sum(axis=-1)
    shape = 0.5 * abs(pred / mass[..., None] - y / y.sum()).sum(-1)
    return np.stack((shape, abs(mass / y.sum() - 1)), -1)


def report():
    obs, _ = profiles.read_profiles()
    data = []
    for day in year.TARGETS:
        grids = [profiles.models(day, m) for m in ("deposition", "limited")]
        for p, r in obs.values():
            if r["target"] != day - 730:
                continue
            _, _, _, y, a = layer_columns(p, grids[0])
            _, _, _, _, b = layer_columns(p, grids[1])
            data.append(decompose(y, np.stack([a, b])))
    x = np.stack(data)
    result = {}
    for i, k in enumerate(KINDS):
        result[k] = {}
        for j, label in enumerate(("shape_tv", "amount_loss")):
            before, after = x[:, :, i, j].T
            result[k][label] = {
                "before": before.mean(),
                "after": after.mean(),
                "wins": int((after < before).sum()),
                "n": len(before),
            }
    return result


if __name__ == "__main__":
    result = report()
    print(result)
    save(ROOT / "shape.json", result)
