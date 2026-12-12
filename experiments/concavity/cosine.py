"""Cosine-spaced cell edges near both the horizon and the pole."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import argparse
import numpy as np
from experiments.ozone.adaptive import backend, bind, coupled, midpoint, mixture, model, radiation
from .acquire import ROOT

LEVELS = (5, 7, 9, 12, 15)


def nodes(k):
    edges = np.sin(np.linspace(0., np.pi/2, k+1))**2
    mu = .5*(edges[1:]+edges[:-1])
    weight = np.diff(edges)
    return np.r_[-mu[::-1], mu], np.r_[weight[::-1], weight]


def run(task):
    directory, k = task
    p = midpoint.plan()["tasks"]["mid_n4"]
    code = model.sha(Path(__file__).read_bytes())
    mu, weights = nodes(k)

    def transfer(c, z, w, temp, air, *args):
        config = SimpleNamespace(**dict(vars(c), n_streams=len(mu)))
        kernel = bind(backend.batched._solve_wavelength, _redistribution=mixture(config, z, w, air))
        adapter = SimpleNamespace(**dict(vars(radiation), solve_column=bind(
            radiation.solve_column, angular_quadrature=lambda count: (mu, weights))))
        solve = bind(backend.solve_column, radiation=adapter, _kernel=kernel)
        state = bind(coupled._radiation_state, radiation=SimpleNamespace(solve_column=solve))
        return state(config, z, w, temp, air, *args)

    local = SimpleNamespace(AlignedExperiment=model.AlignedExperiment, canonical=model.canonical,
                            backend=SimpleNamespace(_radiation_state=transfer))
    fields = bind(midpoint.simulate, model=local)(p)
    fields["parameters"] = dict(p, n_streams=len(mu), angular_rule="cosine_cell_midpoint")
    model.require(code == model.sha(Path(__file__).read_bytes()), "Code changed")
    model.write_new(directory/f"cosine_{k}.json", dict(fields=fields, sha256=model.canonical(fields), code=code))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT/"angles")
    parser.add_argument("--workers", type=int, default=3)
    args = parser.parse_args()
    with ProcessPoolExecutor(args.workers) as pool:
        list(pool.map(run, [(args.folder, n) for n in reversed(LEVELS)]))
