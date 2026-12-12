"""Reproduce the paired temporal ladder and single-factor process comparisons."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import argparse
from .run import simulate, CASES

KINDS = ("inverse", "outside")
LEVELS = (96, 192, 384, 768)
RUNS = {f"t{n}": dict(dt=86400/n) for n in LEVELS}
RUNS.update({k: dict(case=k) for k in CASES[1:]})
for case in ("humid", "humid_clear"):
    for steps in LEVELS[1:]:
        RUNS[f"{case}_{steps}"] = dict(case=case, dt=86400/steps)
    RUNS[f"{case}_h8"] = dict(case=case, dt=450., n=8)
RUNS.update(ion30=dict(ion_steps=30), ion_fine=dict(dt=112.5, ion_steps=4))
RUNS.update(week=dict(dt=450., days=7), h10=dict(n=10, dt=450.), h12=dict(n=12, dt=450.))
RUNS.update(joint=dict(n=6, layers=40, dt=225., stride=4, order=6))
RUNS.update(h6=dict(n=6, dt=450.), h8=dict(n=8, dt=450.), z40=dict(layers=40, dt=450.))
RUNS.update(spectrum=dict(stride=4), thermal=dict(order=6), equinox=dict(day=79.5),
            summer=dict(day=171.), three_days=dict(dt=450., days=3))


def config(name, kind, workers):
    args = dict(dt=900., days=1, stride=12, order=3, day=0., workers=workers, kind=kind, case="full")
    args.update(RUNS[name])
    return args


def run(task):
    root, name, kind, workers, scheme = task
    simulate(root/name/kind, scheme=scheme, **config(name, kind, workers))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--runs", nargs="+", choices=list(RUNS), default=list(RUNS))
    parser.add_argument("--scheme", choices=("static", "sensible"), default="static")
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--workers", type=int, default=3)
    opt = parser.parse_args()
    with ProcessPoolExecutor(max_workers=opt.jobs) as pool:
        list(pool.map(run, [(opt.root, name, kind, opt.workers, opt.scheme) for name in opt.runs for kind in KINDS]))
