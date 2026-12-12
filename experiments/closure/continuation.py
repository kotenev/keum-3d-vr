"""Run an isolated accelerated continuation, or audit the unmodified live run."""

import argparse
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from experiments.persistent import read, save
from experiments.seasonal import direct, snapshot
from experiments.seasonal.mesh import KINDS

from . import ROOT, fast, surface
from .balance import check

END = 300 * direct.YEAR
LIVE = Path("build/centuries")


def load(folder, kind):
    d = folder / kind
    if (d / "failure.json").exists():
        raise ValueError(f"Rejected step in {d}")
    config = direct.configuration(kind, 900, 2)
    p, count, h = direct.resume(d, config)
    if (
        p.time > END
        or (p.time != END and p.time % direct.DAY)
        or len(h) != int(np.ceil(p.time / direct.DAY))
    ):
        raise ValueError("Unexpected time")
    check(np.asarray(h).reshape(-1, len(direct.FIELDS)))
    return p, count, h


def report(folder):
    states = {}
    for kind in KINDS:
        p, count, _h = load(folder, kind)
        cfg = read("latest.json", folder / kind)
        complete = p.time == END
        states[kind] = {
            "days": p.time / direct.DAY,
            "steps": count,
            "completed": complete,
            "percent": 100 * p.time / END,
            "remaining_steps": int(np.ceil(END / 900)) - count,
            "last_day_seconds": cfg["last_block_seconds"],
        }
    return states


def advance(task):
    dest, kind, target = task
    p, count, h = load(dest, kind)
    if not (p.time <= target <= END and (target == END or target % direct.DAY == 0)):
        raise ValueError("Invalid stop time")
    p.transfer = fast.transfer.__get__(p)
    while p.time < target:
        start = time.monotonic()
        stop = min(target, p.time + direct.DAY)
        rows, durations = [], []
        while p.time < stop:
            dt = min(stop - p.time, 900)
            row, _ = p.step(dt)
            rows.append(row + [p.t.min(), p.t.max()])
            durations.append(dt)
            count += 1
        a = np.array(rows)
        check(a)
        h.append(np.stack((a[-1], np.average(a, axis=0, weights=durations), a.min(0), a.max(0))))
        direct.commit(dest / kind, p, count, h, time.monotonic() - start)
        print(kind, len(h), count, rows[-1][0], flush=True)


def branch(source, dest, target):
    # A branch always owns a new directory. No writer shares a checkpoint slot.
    if not (0 < target <= END and (target == END or target % direct.DAY == 0)):
        raise ValueError("Invalid stop time")
    if dest.exists() or dest.resolve().is_relative_to(source.resolve()):
        raise ValueError("Need a new independent output directory")
    for kind in KINDS:
        p, _, _ = load(source, kind)
        if p.time > target:
            raise ValueError("Source past target")
    dest.mkdir(parents=True)
    for kind in KINDS:
        snapshot.capture(source / kind, dest / kind)
    save(
        dest / "branch.json",
        {
            "origin": str(source),
            "target_seconds": target,
            "compiler": "c++ -std=c++17 -O3 -ffp-contract=off -shared -fPIC",
            "kernel": "closure",
        },
    )
    with ProcessPoolExecutor(2) as pool:
        list(pool.map(advance, [(dest, k, target) for k in KINDS]))


def verify_replay(folder):
    summary = {}
    for kind in KINDS:
        p, count, h = load(folder, kind)
        _base, _steps, reference = load(ROOT / "day821", kind)
        if not (730 < len(h) <= len(reference)):
            raise ValueError("Outside validation interval")
        np.testing.assert_array_equal(h, reference[: len(h)])
        day = len(h) - 730
        with np.load(surface.FOLDER / "control" / kind / f"{day}.npz") as f:
            for k, v in direct.pack(p).items():
                np.testing.assert_array_equal(v, f[k])
        summary[kind] = {
            "days": day,
            "extra_steps": count - 730 * 96,
            "verified_fields": list(direct.pack(p)),
        }
    return summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--source", type=Path, default=LIVE)
    cli.add_argument("--branch", type=Path)
    cli.add_argument("--days", type=int)
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    if args.replay:
        if not args.branch or args.days != 737:
            cli.error("Use --branch NEW --days 737 --replay")
        branch(surface.PREVIOUS / "day730", args.branch, 737 * direct.DAY)
        save(args.branch / "replay.json", verify_replay(args.branch))
    elif args.branch:
        branch(args.source, args.branch, END if args.days is None else args.days * direct.DAY)
    elif args.days is not None:
        cli.error("--days requires --branch")
    print(report(args.branch or args.source))
