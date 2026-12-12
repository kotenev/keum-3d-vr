"""Daily replication of the fixed cloud length sensitivity at constant grid and time step."""

from concurrent.futures import ProcessPoolExecutor

from experiments.persistent import save

from . import ROOT, overlap
from .grid import KINDS

CASES = [(8, 900, z, 75.0, 86400) for z in (20, 40, 80)]


def report():
    return overlap.report(CASES)


if __name__ == "__main__":
    with ProcessPoolExecutor(4) as pool:
        list(pool.map(overlap.run, [(*c, k) for c in reversed(CASES) for k in KINDS]))
    save(ROOT / "daylight.json", report())
