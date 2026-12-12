"""Smooth grading of cells near the horizon, exact zeroth and first moments."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import argparse

import numpy as np
from . import angular

LEVELS = (6, 8, 10, 12, 16)


def nodes(k):
    edges = np.linspace(0., 1., k+1)**3
    mu = .5*(edges[1:]+edges[:-1])
    weight = np.diff(edges)
    return np.r_[-mu[::-1], mu], np.r_[weight[::-1], weight]


def run(task):
    directory, k = task
    p = angular.midpoint.plan()["tasks"]["mid_n4"]
    code = angular.model.sha(Path(__file__).read_bytes())
    mu, weights = nodes(k)
    n = len(mu)

    def transfer(c, z, w, temp, air, *args):
        config = angular.SimpleNamespace(**dict(vars(c), n_streams=n))
        kernel = angular.bind(angular.backend.batched._solve_wavelength,
                              _redistribution=angular.mixture(config, z, w, air))
        adapter = angular.SimpleNamespace(**dict(vars(angular.radiation), solve_column=angular.bind(
            angular.radiation.solve_column, angular_quadrature=lambda count: (mu, weights))))
        solve = angular.bind(angular.backend.solve_column, radiation=adapter, _kernel=kernel)
        state = angular.bind(angular.coupled._radiation_state, radiation=angular.SimpleNamespace(solve_column=solve))
        return state(config, z, w, temp, air, *args)

    local = angular.SimpleNamespace(AlignedExperiment=angular.model.AlignedExperiment,
                    canonical=angular.model.canonical, backend=angular.SimpleNamespace(_radiation_state=transfer))
    fields = angular.bind(angular.midpoint.simulate, model=local)(p)
    fields["parameters"] = dict(p, n_streams=n, angular_rule="cubic_cell_midpoint")
    angular.model.require(code == angular.model.sha(Path(__file__).read_bytes()), "Code changed")
    angular.model.write_new(directory/f"cubic_{k}.json", dict(fields=fields,
                            sha256=angular.model.canonical(fields), code=code))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=angular.ROOT/"angles")
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    with ProcessPoolExecutor(args.workers) as pool:
        list(pool.map(run, [(args.folder, n) for n in reversed(LEVELS)]))
