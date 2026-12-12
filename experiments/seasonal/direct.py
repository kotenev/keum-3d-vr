"""Continue the full diurnal equations without resetting any prognostic fields."""
import argparse
import os
import time
from pathlib import Path
import numpy as np
from experiments.diurnal.run import Model, LABELS, DAY, SOURCE
from experiments.persistent import sha, read, save
from .model import Staggered, CloudModel, Exchange

YEAR = 365.2422 * DAY
STATE = ("gas", "t", "ground", "store", "water", "u", "v", "albedo")
CLOCK = ("time", "evap", "precip", "chemical_water")
FIELDS = LABELS + ["low_K", "high_K"]
BLOCK = 128


def pack(p):
    return dict(**{key: getattr(p, key) for key in STATE}, plasma=p.plasma.y,
                clock=np.array([getattr(p, k) for k in CLOCK]))


def restore(p, state):
    for k, expected in pack(p).items():
        if state[k].shape != expected.shape or not np.isfinite(state[k]).all():
            raise ValueError(f"Invalid restart field {k}")
    if (any(state[k].min() < 0 for k in ("gas", "water", "store", "plasma"))
            or not 160 <= state["t"].min() <= state["t"].max() <= 355):
        raise ValueError("Invalid checkpoint inventory or temperature")
    np.testing.assert_allclose(state["plasma"][..., 7:11].sum(-1), state["plasma"][..., 11], rtol=1.e-12)
    for k in STATE:
        getattr(p, k)[:] = state[k]
    p.plasma.y[:] = state["plasma"]
    for k, x in zip(CLOCK, state["clock"], strict=True):
        setattr(p, k, float(x))
    np.testing.assert_allclose(p.inventory(), p.start, rtol=1.e-8)
    np.testing.assert_allclose(p.total_water()-p.chemical_water, p.start_water, atol=1.e-8, rtol=0.)


def configuration(kind, dt, workers, variant="cloud"):
    return dict(kind=kind, dt=dt, workers=workers, source=sha(SOURCE.read_bytes()), fields=FIELDS,
                year_seconds=YEAR, model=variant)


def resume(folder, config):
    model = {"diurnal.static.v1": Model, "staggered": Staggered, "cloud": CloudModel,
             "exchange": Exchange}[config["model"]]
    p = model(config["kind"], workers=config["workers"])
    if not folder.exists():
        folder.mkdir(parents=True)
        save(folder/"config.json", config)
    if read("config.json", folder) != config:
        raise ValueError("Incompatible checkpoint settings")
    path = folder/"latest.json"
    if not path.exists():
        return p, 0, []
    info = read(path.name, folder)
    if info["state"] not in ("a.npz", "b.npz"):
        raise ValueError("Invalid checkpoint slot")
    file = folder/info["state"]
    if sha(file.read_bytes()) != info["sha256"]:
        raise ValueError("Corrupt checkpoint")
    history = []
    chain = ""
    for i in range(info.get("blocks", 0)):
        block = folder/f"daily-{i:04d}.npy"
        chain = sha(chain.encode()+block.read_bytes())
        rows = np.load(block)
        if rows.shape != (BLOCK, 4, len(FIELDS)):
            raise ValueError("Invalid history block")
        history.extend(rows)
    if chain != info.get("chain", ""):
        raise ValueError("Corrupt daily records")
    with np.load(file) as s:
        restore(p, s)
        history.extend(s["daily"])
        if (p.time != info["seconds"] or len(history) != info["days"]
                or int(np.ceil(p.time/config["dt"])) != info["steps"]):
            raise ValueError("Inconsistent clock")
        return p, info["steps"], history


def commit(folder, p, count, history, duration):
    # Alternating slots keep the last complete generation across an interruption.
    pointer = folder/"latest.json"
    latest = read(pointer.name, folder) if pointer.exists() else {}
    previous = latest.get("state")
    blocks, chain = latest.get("blocks", 0), latest.get("chain", "")
    # Seal old rows once instead of recompressing centuries of data every day.
    while (blocks+1)*BLOCK <= len(history):
        block = folder/f"daily-{blocks:04d}.npy"
        with block.open("wb") as stream:
            np.save(stream, history[blocks*BLOCK:(blocks+1)*BLOCK])
            stream.flush()
            os.fsync(stream.fileno())
        chain = sha(chain.encode()+block.read_bytes())
        blocks += 1
    name = "b.npz" if previous == "a.npz" else "a.npz"
    file = folder/name
    with file.open("wb") as stream:
        np.savez_compressed(stream, **pack(p), daily=history[blocks*BLOCK:])
        stream.flush()
        os.fsync(stream.fileno())
    meta = dict(state=name, seconds=p.time, days=len(history), steps=count, blocks=blocks, chain=chain,
                sha256=sha(file.read_bytes()), last_block_seconds=duration)
    tmp = folder/("latest-%d-%d.json" % (os.getpid(), time.time_ns()))
    save(tmp, meta)
    tmp.replace(pointer)


def integrate(folder, kind, target, dt=900, workers=3, variant="cloud"):
    if not (0 < target <= 300*YEAR and 1 <= dt <= 900 and DAY % dt == 0):
        raise ValueError("Invalid clock")
    p, count, history = resume(folder, configuration(kind, dt, workers, variant))
    if target < p.time or (p.time % DAY and target != p.time):
        raise ValueError("Continuation requires a full day boundary")
    while p.time < target:
        start = time.monotonic()
        end = min(p.time+DAY, target)
        rows, durations = [], []
        while p.time < end:
            delta = min(dt, end-p.time)
            try:
                vals, _ = p.step(delta)
            except (ArithmeticError, ValueError) as err:
                failure = dict(error=str(err), completed=count, next_dt=delta,
                               range_K=[float(p.t.min()), float(p.t.max())],
                               cold_cell=list(map(int, np.unravel_index(p.t.argmin(), p.t.shape))))
                if not (folder/"failure.json").exists():
                    save(folder/"failure.json", failure)
                raise
            rows.append(vals+[p.t.min(), p.t.max()])
            durations.append(delta)
            count += 1
        data = np.asarray(rows)
        history.append(np.stack((data[-1], np.average(data, axis=0, weights=durations),
                                 data.min(0), data.max(0))))
        elapsed = time.monotonic()-start
        commit(folder, p, count, history, elapsed)
        print(kind, len(history), count, round(elapsed, 2), data[-1, [0, 8, 10, -2, -1]], flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument("kind", choices=("inverse", "outside"))
    cli.add_argument("--dt", type=int, default=900)
    cli.add_argument("--workers", type=int, default=3)
    cli.add_argument("--variant", choices=("cloud", "staggered", "diurnal.static.v1", "exchange"), default="cloud")
    cli.add_argument("--days", type=int)
    args = cli.parse_args()
    integrate(args.folder, args.kind, 300*YEAR if args.days is None else args.days*DAY, args.dt, args.workers, args.variant)
