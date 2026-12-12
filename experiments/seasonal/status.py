"""Read either live checkpoint pair or an archived copy without advancing time."""
import argparse
from pathlib import Path
import numpy as np
from experiments.persistent import read
from .direct import resume, YEAR, DAY


def status(folder):
    histories = []
    for kind in ("inverse", "outside"):
        d = folder/kind
        cfg = read("config.json", d)
        p, count, h = resume(d, cfg)
        histories.append(np.asarray(h))
        print(f"{kind:8} {cfg['model']}  {count:,} steps  {p.time/DAY:.3f} days  "
              f"{p.time/(3*YEAR):.5f}%  {p.t.min():.3f} to {p.t.max():.3f} K")
        if (d/"failure.json").is_file():
            print("  Rejected step", read("failure.json", d))
    n = min(map(len, histories))
    if n:
        x, y = [a[n-1, 0, 0] for a in histories]
        print(f"Common day {n}  O3 {x:.6f} / {y:.6f} DU  difference {x-y:+.6f} DU")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path, nargs="?", default=Path("build/centuries"))
    status(cli.parse_args().folder)
