"""Branch at the last accepted staggered day, keeping both originals."""
import argparse
from pathlib import Path
from experiments.persistent import save, read
from . import ROOT
from .direct import configuration, resume, integrate, DAY, commit


def branch(folder, kind, days):
    source = ROOT/"staggered"/kind
    cfg = read("config.json", source)
    p, count, history = resume(source, cfg)
    if folder.exists():
        raise FileExistsError(folder)
    folder.mkdir(parents=True)
    save(folder/"config.json", configuration(kind, cfg["dt"], cfg["workers"], "exchange"))
    save(folder/"branch.json", read("latest.json", source))
    commit(folder, p, count, history, 0.)
    integrate(folder, kind, days*DAY, cfg["dt"], cfg["workers"], "exchange")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument("kind", choices=("inverse", "outside"))
    cli.add_argument("--days", type=int, default=135)
    opt = cli.parse_args()
    branch(opt.folder, opt.kind, opt.days)
