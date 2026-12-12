"""Probe the next mesh and record invalid states independently of accepted runs."""
from .model import CloudModel
from . import ROOT
from experiments.persistent import save


def probe(kind, n=24, case="humid"):
    p = CloudModel(kind, n=n, case=case, workers=2)
    for i in range(96):
        try:
            p.step(900)
        except (ValueError, ArithmeticError) as err:
            return dict(completed=i, message=str(err), low_K=p.t.min(), high_K=p.t.max(),
                        layer=int(p.t.argmin() % p.t.shape[1]))
    return dict(completed=96)


def task(args):
    return probe(*args)


if __name__ == "__main__":
    from concurrent.futures import ProcessPoolExecutor
    tasks = [(k, n, c) for n in (20, 24) for c in ("full", "humid") for k in ("inverse", "outside")]
    with ProcessPoolExecutor(4) as pool:
        save(ROOT/"limits.json", {f"{c}{n}/{k}": r for (k, n, c), r in zip(tasks, pool.map(task, tasks))})
