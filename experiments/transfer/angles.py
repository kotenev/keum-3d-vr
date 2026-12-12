"""Composite midpoint on each hemisphere in a coupled 20-second experiment."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import argparse

import numpy as np
from experiments.ozone.adaptive import backend, bind, coupled, midpoint, mixture, model, radiation
from experiments.profiles.collect import ROOT

LEVELS = (8, 12, 16, 20, 24, 32)


def quadrature(n):
    if n not in LEVELS:
        raise ValueError(n)
    x = (np.arange(n//2)+.5)*2/n
    return np.r_[-x[::-1], x], np.full(n, 2./n)


def run(task):
    directory, n = task
    p = midpoint.plan()["tasks"]["mid_n4"]
    code = model.sha(Path(__file__).read_bytes())
    adapter = SimpleNamespace(**{**vars(radiation),
        "solve_column": bind(radiation.solve_column, angular_quadrature=quadrature)})

    def transfer(c, z, w, temp, air, *args):
        config = SimpleNamespace(**{**vars(c), "n_streams": n})
        kernel = bind(backend.batched._solve_wavelength, _redistribution=mixture(config, z, w, air))
        solve = bind(backend.solve_column, radiation=adapter, _kernel=kernel)
        state = bind(coupled._radiation_state, radiation=SimpleNamespace(solve_column=solve))
        return state(config, z, w, temp, air, *args)

    local = SimpleNamespace(AlignedExperiment=model.AlignedExperiment, canonical=model.canonical,
                            backend=SimpleNamespace(_radiation_state=transfer))
    fields = bind(midpoint.simulate, model=local)(p)
    fields["parameters"] = dict(p, n_streams=n, angular_rule="uniform_midpoint")
    model.require(code == model.sha(Path(__file__).read_bytes()), "Code changed")
    model.write_new(directory/f"angle_{n}.json", dict(fields=fields, sha256=model.canonical(fields), code=code))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT/"transfer")
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    with ProcessPoolExecutor(args.workers) as pool:
        list(pool.map(run, [(args.folder, n) for n in reversed(LEVELS)]))
