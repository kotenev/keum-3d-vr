"""Finite-amplitude return tests using an energy-neutral meridional temperature mode."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from time import monotonic

import numpy as np

from experiments.bench import fifth
from experiments.equilibrium import annual
from experiments.persistent import save
from experiments.seasonal.direct import pack
from experiments.stability import year
from experiments.trajectory.run import archive

from . import ROOT

FOLDER = ROOT / "thermal"
LEVELS = (0.1, 0.01)
DAYS = (10, 25, 40)


def initial(kind, amplitude):
    p = fifth.initial(kind)
    before = p.energy()
    mode = np.broadcast_to(np.sin(p.grid.lat), (4, 8)).flatten().copy()
    mode -= (p.weights * p.heat) @ mode / (p.weights @ p.heat)
    mode /= np.sqrt(p.weights @ mode**2)
    p.ground += amplitude * mode
    np.testing.assert_allclose(p.energy(), before, rtol=5.0e-15)
    return p


def folder(kind, amp):
    return FOLDER / kind / f"{amp:+.2f}"


def run(task):
    kind, amp = task
    p = initial(kind, amp)
    out = folder(kind, amp)
    out.mkdir(exist_ok=True, parents=True)
    lo = 0
    now = monotonic()
    for day in DAYS:
        name = str(day)
        if (out / (name + ".json")).exists():
            annual.restart(p, out, name, fifth.START + day)
        else:
            rows, ground, weather = [], [], []
            calls = p.grid.calls
            for _ in range(day - lo):
                rows.append(year.day(p))
                ground.append(p.ground.copy())
                weather.append(np.stack((p.ozone().sum(1), p.vapor(), p.water[:2].sum((0, 2)))))
            h, terms, sink, profiles = map(np.array, zip(*rows))
            if p.grid.calls - calls != 96 * 12 * (day - lo):
                raise ValueError("Incomplete transport")
            digest = archive(
                out,
                name,
                summary=h,
                profile=profiles,
                terms=terms,
                loss=sink,
                surface=np.array(ground),
                maps=np.array(weather),
                bound=p.bound,
                **pack(p),
            )
            save(out / (name + ".json"), {"first": lo + 1, "last": day, "sha": digest})
            print(kind, amp, day, round(monotonic() - now, 1), flush=True)
        lo = day


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--jobs", type=int, default=4)
    args = cli.parse_args()
    with ProcessPoolExecutor(args.jobs) as pool:
        list(pool.map(run, [(k, a * s) for a in LEVELS for k in fifth.KINDS for s in (-1, 1)]))
