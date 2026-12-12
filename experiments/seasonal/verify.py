"""Validate the immutable branch snapshots, grid comparisons and offline analysis."""
import argparse
from pathlib import Path
from experiments.persistent import sha, read, save
from experiments.diurnal import SOURCE, ROOT as PREVIOUS
from . import ROOT, audit, geometry, column, view, replay

MANIFEST = ROOT/"manifest.json"


def inventory():
    files = [p for d in (Path("experiments/seasonal"), ROOT) for p in d.rglob("*")
             if p.is_file() and p != MANIFEST and not p.name.startswith(".") and "__pycache__" not in p.parts]
    files.extend([SOURCE, PREVIOUS/"manifest.json", *geometry.INPUTS.values(),
                  Path("experiments/test_seasonal.py"), Path("mkdocs/models/seasonal-2026-12-12.md"),
                  view.OUTPUT, audit.CSV])
    return {str(p): sha(p.read_bytes()) for p in sorted(files)}


def verify(record=False, columns=False, restart=False):
    hashes = inventory()
    if not record and read(MANIFEST.name, ROOT) != hashes:
        raise ValueError("Content or manifest changed")
    summary, csv = audit.report()
    if summary != read("summary.json", ROOT) or csv != audit.CSV.read_text():
        raise ValueError("Saved diagnostics differ")
    if geometry.evaluate() != read("geometry.json", ROOT):
        raise ValueError("Projection scores differ")
    if columns and column.evaluate() != read("column.json", ROOT):
        raise ValueError("Cloud quadrature differs")
    if restart:
        result = {k: replay.repeat(ROOT/"cloud"/k) for k in ("inverse", "outside")}
        if result != read("replay.json", ROOT):
            raise ValueError("Restarted fields or diagnostics differ")
    if view.render() != view.OUTPUT.read_text():
        raise ValueError("Plot differs")
    if record:
        save(MANIFEST, hashes)
    print("Verified", len(hashes), "files, paired budgets, projection controls and figure")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--record", action="store_true")
    cli.add_argument("--columns", action="store_true")
    cli.add_argument("--restart", action="store_true")
    opt = cli.parse_args()
    verify(opt.record, opt.columns, opt.restart)
