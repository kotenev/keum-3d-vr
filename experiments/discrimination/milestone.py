"""Preserve the same complete day of each continuing integration without touching it."""
import argparse
from pathlib import Path
import time
from experiments.persistent import read
from experiments.seasonal.mesh import KINDS
from experiments.seasonal.snapshot import capture
from . import ROOT


def monitor(source, dest, day):
    pending = set(KINDS)
    while pending:
        for kind in sorted(pending):
            folder = source/kind
            completed = read("latest.json", folder)["days"]
            if completed > day or (folder/"failure.json").exists():
                raise RuntimeError(f"Day {day} unavailable for {kind}, last checkpoint {completed}")
            if completed == day:
                capture(folder, dest/kind)
                if read("latest.json", dest/kind)["days"] != day:
                    raise RuntimeError("Checkpoint changed during copy")
                pending.remove(kind)
        if pending:
            time.sleep(1.)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("day", type=int)
    cli.add_argument("--source", type=Path, default=Path("build/centuries"))
    cli.add_argument("--dest", type=Path)
    opt = cli.parse_args()
    monitor(opt.source, opt.dest or ROOT/f"day{opt.day}", opt.day)
