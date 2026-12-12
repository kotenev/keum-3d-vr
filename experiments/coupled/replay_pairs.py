"""Numerical replay with separate worker processes and initialized BDF histories."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import argparse
import warnings
import numpy as np
from scipy.integrate import solve_ivp
from labs.concave.advanced import chemistry
from . import pairs, planet, kinetics, recheck, ROOT, save, read


def initialize():
    # Dedicated spawned workers only. Do not patch the parent or SciPy on disk.
    warnings.simplefilter("error", RuntimeWarning)

    def integrate(*args, **kwargs):
        if kwargs.get("method") == "BDF":
            kwargs["method"] = recheck.InitializedBDF
        return solve_ivp(*args, **kwargs)

    kinetics.solve_ivp = integrate
    chemistry.solve_ivp = integrate


def check(key, pool):
    record, fields = planet.simulate(*pairs.EXTRA[key], pool)
    original = read("planet/"+key+".json")
    if record["history"] != original["history"]:
        raise ArithmeticError(f"Different budget {key}")
    with np.load(ROOT/"planet"/(key+".npz")) as stored:
        if set(stored.files) != set(fields):
            raise ValueError(key)
        for k, v in fields.items():
            if not np.isfinite(v).all() or not np.array_equal(v, stored[k]):
                raise ArithmeticError((key, k))
    return dict(case=key, identical_fields=len(fields), identical_history=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT/"replay")
    parser.add_argument("--jobs", type=int, default=5)
    parser.add_argument("--cases", nargs="+", choices=pairs.EXTRA, default=list(pairs.EXTRA))
    args = parser.parse_args()
    with ProcessPoolExecutor(args.jobs, initializer=initialize) as pool:
        for name in args.cases:
            save(args.folder/(name+".json"), check(name, pool))
