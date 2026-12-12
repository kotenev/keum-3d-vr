"""Resolve grazing angles by Gaussian integration, regular sector by cell means."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import argparse
import numpy as np
from experiments.ozone.adaptive import backend, bind, coupled, midpoint, mixture, model, radiation
from .acquire import ROOT

LEVELS = (3, 4, 5, 6, 7)
CUT = .2


def nodes(k):
    x, w = np.polynomial.legendre.leggauss(k)
    mu = np.r_[CUT*(1+x)/2, CUT+(np.arange(k)+.5)*(1-CUT)/k]
    weight = np.r_[w*CUT/2, np.full(k, (1-CUT)/k)]
    return np.r_[-mu[::-1], mu], np.r_[weight[::-1], weight]


def simulate(mu, weights):
    params = midpoint.plan()["tasks"]["mid_n4"]

    def quadrature(count):
        if count != len(mu):
            raise ValueError(count)
        return mu, weights

    def transfer(c, z, w, temp, air, *args):
        config = SimpleNamespace(**dict(vars(c), n_streams=len(mu)))
        kernel = bind(backend.batched._solve_wavelength, _redistribution=mixture(config, z, w, air))
        adapter = SimpleNamespace(**dict(vars(radiation), solve_column=bind(
            radiation.solve_column, angular_quadrature=quadrature)))
        solve = bind(backend.solve_column, radiation=adapter, _kernel=kernel)
        state = bind(coupled._radiation_state, radiation=SimpleNamespace(solve_column=solve))
        return state(config, z, w, temp, air, *args)

    local = SimpleNamespace(AlignedExperiment=model.AlignedExperiment, canonical=model.canonical,
                            backend=SimpleNamespace(_radiation_state=transfer))
    fields = bind(midpoint.simulate, model=local)(params)
    fields["parameters"].update(n_streams=len(mu), angular_rule="gauss_midpoint", grazing_width=CUT)
    return fields


def run(task):
    directory, k = task
    code = model.sha(Path(__file__).read_bytes())
    fields = simulate(*nodes(k))
    model.require(code == model.sha(Path(__file__).read_bytes()), "Code changed")
    model.write_new(directory/f"hybrid_{k}.json", dict(fields=fields, sha256=model.canonical(fields), code=code))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT/"angles")
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    with ProcessPoolExecutor(args.workers) as pool:
        list(pool.map(run, [(args.folder, n) for n in reversed(LEVELS)]))
