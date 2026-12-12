"""Matched global experiment with limited three-dimensional transport."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import argparse
from experiments.continuum.joint import bind
from experiments.coupled import replay_pairs
from . import ROOT, atmosphere
from .convergence import Limited


class Dynamics(atmosphere.Dynamo):
    def dynamics(self, grid, *args):
        if not hasattr(self, "limited"):
            self.limited = Limited(grid.n)
        return super().dynamics(self.limited, *args)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT/"limited")
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--levels", type=int, nargs="+", default=[4, 6])
    args = parser.parse_args()
    with ProcessPoolExecutor(args.jobs, initializer=replay_pairs.initialize) as pool:
        for n in args.levels:
            bind(atmosphere.run, Dynamo=Dynamics)(args.folder, pool, "inverse", n, 3, 0, scaled=n != 4)
