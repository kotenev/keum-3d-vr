"""Use geometric face heights in the energy flux on coarse and polar-refined grids."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np
from experiments.persistent import save
from .mesh import KINDS
from .model import CloudModel


def run(item):
    root, n, kind = item
    p = CloudModel(kind, n=n, face_height=True, workers=2, case="humid")
    rows = []
    error = None
    for i in range(96):
        try:
            row, _ = p.step(900)
        except (ValueError, ArithmeticError) as err:
            error = dict(message=str(err), low_K=p.t.min(), high_K=p.t.max(),
                         layer=int(p.t.argmin() % p.t.shape[1]))
            break
        rows.append(row+[p.t.min(), p.t.max(), p.splits])
    save(root/f"{n}-{kind}.json", dict(n=n, kind=kind, completed=len(rows), failure=error, rows=rows))
    print(n, kind, len(rows), error, np.asarray(rows)[-1, 0] if rows else None, flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument("--grids", nargs="+", type=int, default=[24, 20, 16, 12, 8, 4])
    args = cli.parse_args()
    with ProcessPoolExecutor(4) as pool:
        list(pool.map(run, [(args.folder, n, k) for n in args.grids for k in KINDS]))
