"""Cross the two inherited states with the two illumination laws, without retuning."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np
from experiments.seasonal import ROOT as PREVIOUS
from experiments.seasonal.direct import resume, DAY
from experiments.seasonal.mesh import KINDS
from experiments.diurnal.run import LABELS, DU
from experiments.trajectory.run import archive
from experiments.persistent import read, save
from . import ROOT

CASES = dict(base=(900, 7), half=(450, 1), quarter=(225, 1), faces=(900, 1),
             transparent=(900, 1), no_ions=(900, 1), still=(900, 1))
CALENDAR = dict(march=79.5, june=171., september=262., december=354.)
CASES.update({k: (900, 1) for k in CALENDAR})
CASES.update(late=(900, 7), late_half=(450, 1), late_quarter=(225, 1))
CASES.update(annual=(900, 1), annual_half=(450, 1), annual_quarter=(225, 1), annual_matched=(900, 1))


def branch_day(case):
    if case.startswith("annual"):
        return 456
    return 256 if case.startswith("late") else 128


def source(state, case):
    if case.startswith("annual"):
        return ROOT/"day456"/state
    return (ROOT/"day256" if case.startswith("late") else PREVIOUS/"cloud")/state


def initial(state, kind, case):
    folder = source(state, case)
    p, count, _ = resume(folder, read("config.json", folder))
    day = branch_day(case)
    if p.time != day*DAY or count != day*96:
        raise ValueError("Unexpected branch point")
    if case in CALENDAR:
        p.day = CALENDAR[case]-day
    if case == "annual_matched":
        p.day = -365.
    p.kind = kind
    p.face_height = case == "faces"
    p.case = {"transparent": "clear", "still": "still", "no_ions": "no_ions"}.get(case, "full")
    return p


def field(p):
    return p.gas[..., 5]*p.dz/DU


def run(task):
    root, case, state, kind = task
    p = initial(state, kind, case)
    dt, days = CASES[case]
    rows, ozone = [], [field(p)]
    for _ in range(days*int(DAY/dt)):
        row, _ = p.step(dt)
        rows.append(row)
        ozone.append(field(p))
    folder = root/case/state/kind
    folder.mkdir(parents=True, exist_ok=False)
    checksum = archive(folder, "fields", history=np.asarray(rows), ozone=np.asarray(ozone),
                       weights=p.weights, edges=p.z)
    save(folder/"run.json", dict(dt=dt, days=days, state=state, illumination=kind, case=case, labels=LABELS,
        start=read("latest.json", source(state, case))["sha256"], sha256=checksum))
    print(case, state, kind, rows[-1][0], flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, default=ROOT/"switch")
    cli.add_argument("--jobs", type=int, default=4)
    cli.add_argument("--runs", nargs="+", choices=list(CASES), default=list(CASES))
    opt = cli.parse_args()
    with ProcessPoolExecutor(opt.jobs) as pool:
        list(pool.map(run, [(opt.root, c, s, k) for c in opt.runs for s in KINDS for k in KINDS]))
