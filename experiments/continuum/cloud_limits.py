"""Refine one spatial scale at a time in the moist box, retaining all budget histories."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import argparse

from . import weather, ROOT, save, sha
from .joint import bind

CASES = [(64, 20), (80, 20), (96, 20), (48, 40), (48, 60)]


def run(task):
    folder, (n, nz) = task
    grid = dict(DZ=8000. / nz, VERTICAL=nz)
    exchange = bind(weather.exchange, **grid)
    simulate = bind(weather.simulate, exchange=exchange, **grid)
    result, _ = simulate(n, 2., 120, True)
    save(folder / f"box_{n}_{nz}.json", dict(
        result, nz=nz, model=sha(Path(weather.__file__).read_bytes()),
        driver=sha(Path(__file__).read_bytes())))
    return n, nz, result["history"][-1]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT / "limits")
    args = parser.parse_args()
    with ProcessPoolExecutor(max_workers=3) as pool:
        for record in pool.map(run, [(args.folder, case) for case in CASES]):
            print(record, flush=True)
