"""Recompute the aligned series with zeroed unused SciPy BDF history slots."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import warnings
import json

import numpy as np
from scipy.integrate import BDF, solve_ivp
from experiments.continuum import joint
from . import aligned, column, kinetics, read, save, ROOT


class InitializedBDF(BDF):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.order != 1 or self.D.shape[0] < 4:
            raise RuntimeError("Unexpected SciPy difference table")
        self.D[2:] = 0.


def run(task):
    path, level = task
    warnings.simplefilter("error", RuntimeWarning)

    def integrate(*args, **kwargs):
        if kwargs["method"] != "BDF":
            raise ValueError("Unexpected solver")
        return solve_ivp(*args, **dict(kwargs, method=InitializedBDF))

    proxy = SimpleNamespace(advance=joint.bind(kinetics.advance, solve_ivp=integrate))
    step = joint.bind(column.step, kinetics=proxy)
    model = SimpleNamespace(run=joint.bind(column.run, step=step))
    joint.bind(aligned.run, column=model)((path, level, 3))
    original = read(f"aligned/level_{level}.json")
    replay = json.loads((path/f"level_{level}.json").read_bytes())
    for key in ("final", "delta_temperature_K", "delta_ground_K"):
        np.testing.assert_allclose(original[key], replay[key], atol=1e-10, rtol=1e-12)
    return dict(level=level, identical=original == replay,
                ozone_max_relative=float(np.max(abs(np.array(original["final"])/replay["final"]-1))))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=Path("build/coupled-recheck"))
    parser.add_argument("--result", type=Path, default=ROOT/"recheck.json")
    args = parser.parse_args()
    with ProcessPoolExecutor(3) as pool:
        save(args.result, list(pool.map(run, [(args.folder, i) for i in [6, 5, 4, 3]])))
