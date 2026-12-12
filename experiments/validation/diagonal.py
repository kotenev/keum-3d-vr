"""Refine all three grid axes, coupling clock and wind substep together."""

from concurrent.futures import ProcessPoolExecutor

from .grid import KINDS, run

CASES = [(4 * r, 900 // r, 20 * r, 75 / r, 10800) for r in (1, 2, 4)]


if __name__ == "__main__":
    with ProcessPoolExecutor(2) as pool:
        list(pool.map(run, [(*case, k) for case in reversed(CASES) for k in KINDS]))
