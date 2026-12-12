"""Start the third-year final quarter only after both transport checkpoints exist."""

import time
from concurrent.futures import ProcessPoolExecutor

from .transport import FOLDER, KINDS, extend

if __name__ == "__main__":
    stop = time.monotonic() + 1200
    while not all((FOLDER / k / "986.json").exists() for k in KINDS):
        if time.monotonic() > stop:
            raise TimeoutError("Transport integration not ready")
        time.sleep(2.0)
    with ProcessPoolExecutor(2) as pool:
        list(pool.map(extend, KINDS))
