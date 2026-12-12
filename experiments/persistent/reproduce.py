"""Recompute the complete suite in a new directory without touching the archive."""
import argparse
from pathlib import Path
from . import audit, benchmark, validation, save
from .run import simulate


def reproduce(folder, workers):
    folder.mkdir(parents=True, exist_ok=False)
    for name, options in audit.CASES.items():
        cfg = dict(n=4, steps=24, stride=12, layers=20, workers=workers)
        cfg.update(options)
        simulate(folder/name, **cfg)
    repeat = folder/"restart"
    simulate(repeat, restart=folder/"wet24/100.npz", rain=True, n=4, steps=24, stride=12,
             layers=20, workers=workers)
    audit.replay(folder, repeat)
    repeat = folder/"restart_ir48"
    simulate(repeat, restart=folder/"ir48/100.npz", rain=True, detailed=True, n=4, steps=48, stride=12,
             layers=20, workers=workers)
    audit.replay(folder, repeat, "ir48")
    validation.validate(folder)
    benchmark.run(folder)
    save(folder/"report.json", audit.report(folder))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    reproduce(args.folder, args.workers)
