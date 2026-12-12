"""Last nested vertical refinement at the same horizontal and temporal resolution."""

from concurrent.futures import ProcessPoolExecutor

from . import cloud

CASE = (4, 640, 900, 24)

if __name__ == "__main__":
    with ProcessPoolExecutor(2) as pool:
        list(pool.map(cloud.run, [(CASE, k) for k in cloud.KINDS]))
