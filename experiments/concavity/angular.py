"""Simultaneous refinement of the grazing and regular halves of the transport rule."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import argparse

import numpy as np
from experiments.ozone.adaptive import backend, bind, coupled, midpoint, mixture, model, radiation

ROOT = Path("data/concavity_2026-12-12")
LEVELS = (2, 3, 4, 6, 8)
CUT = .12


def nodes(k):
    # Positive half range. Integrate both constant and first moment exactly.
    x, w = np.polynomial.legendre.leggauss(7+k)
    near = CUT*(np.arange(k)+.5)/k
    positive = np.r_[near, CUT+(1-CUT)*(1+x)/2]
    weight = np.r_[np.full(k, CUT/k), (1-CUT)*w/2]
    return np.r_[-positive[::-1], positive], np.r_[weight[::-1], weight]


def run(task):
    directory, k = task
    p = midpoint.plan()["tasks"]["mid_n4"]
    code = model.sha(Path(__file__).read_bytes())
    mu, weights = nodes(k)
    n = len(mu)

    def quadrature(count):
        if count != n:
            raise ValueError(count)
        return mu, weights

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
    fields["parameters"] = dict(p, n_streams=n, angular_rule="split_midpoint_gauss",
                                grazing_width=CUT, near_count=k, far_count=7+k)
    model.require(code == model.sha(Path(__file__).read_bytes()), "Code changed")
    model.write_new(directory/f"split_{k}.json", dict(fields=fields, sha256=model.canonical(fields), code=code))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT/"angles")
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    with ProcessPoolExecutor(args.workers) as pool:
        list(pool.map(run, [(args.folder, n) for n in reversed(LEVELS)]))
