"""Exploratory refinement after the first thermal sequence gave inconsistent orders."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from experiments.continuum import joint
from . import column, ROOT, sha, save, read


def split(seed, level):
    base = joint.split(seed, level)
    if seed[0] == 0:
        return base
    tables = joint.photodata._read("photochemical_spectra.json")["tables"]
    pivots = np.concatenate([tables[f"O3_{i}"]["wavelengths_nm"] for i in range(1, 5)])
    return np.unique(np.r_[base, pivots[(pivots > seed[0]) & (pivots < seed[-1])]])


def design():
    return dict(column.design(), correction="Keep all ozone absorption knots in every transmission grid",
                primary=[3, 4, 5, 6], levels=[3, 4, 5, 6, 7],
                aligned_sha256=sha(Path(__file__).read_bytes()),
                additional="Confirm on 3..7 without another window selection")


def run(task):
    proxy = SimpleNamespace(**dict(vars(joint), split=split))
    execute = joint.bind(column.run, joint=proxy, design=design, read=lambda _: read("aligned.json"))
    execute(task)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT/"aligned")
    parser.add_argument("--levels", nargs="+", type=int, default=[6, 5, 4, 3])
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    if not (ROOT/"aligned.json").exists():
        save(ROOT/"aligned.json", design())
    if not set(args.levels) <= set(design()["levels"]):
        raise ValueError(args.levels)
    with ProcessPoolExecutor(args.jobs) as pool:
        list(pool.map(run, [(args.folder, i, args.workers) for i in args.levels]))
