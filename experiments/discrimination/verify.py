"""Audit preserved files, recompute contrasts and optionally parse raw observations."""
import argparse
from pathlib import Path
import subprocess
from experiments.persistent import read, save, sha
from experiments.concavity import holdout
from experiments.seasonal import geometry, ROOT as PREVIOUS
from experiments.diurnal import observations
from . import ROOT, common, flip, ozone, solar, twilight, joint, window, view
from .collect import FOLDER, frozen

MANIFEST = ROOT/"manifest.json"
CODE = Path("experiments/discrimination")


def inventory():
    files = [p for d in (CODE, ROOT) for p in d.rglob("*")
             if p.is_file() and p != MANIFEST and not p.name.startswith(".") and "__pycache__" not in p.parts]
    files.extend([PREVIOUS/"manifest.json", PREVIOUS/"geometry.json", *geometry.INPUTS.values(),
                  Path("experiments/test_discrimination.py"), Path("mkdocs/models/discrimination-2026-12-12.md"),
                  view.OUTPUT, ozone.CSV])
    for folder in (observations.FOLDER, holdout.ROOT, holdout.FOLDER):
        files.extend([folder/"surfrad.zip", folder/"sources.json",
                      folder/("plan.json" if folder == observations.FOLDER else "design.json")])
    return {str(p): sha(p.read_bytes()) for p in sorted(files)}


def check_raw():
    scores, files = solar.results()
    if scores != read("scores.json", FOLDER) or any(t != (FOLDER/n).read_text() for n,t in files.items()):
        raise ValueError("Raw flux scores differ")
    counts, rows = twilight.results()
    if counts != read("twilight.json", ROOT) or rows != (ROOT/"twilight.csv").read_text():
        raise ValueError("Twilight selection differs")
    if common.evaluate() != read("common.json", ROOT):
        raise ValueError("Shared calibration differs")
    if joint.evaluate() != read("joint.json", ROOT):
        raise ValueError("Constrained projection differs")


def verify(record=False, raw=False, lean=None):
    hashes = inventory()
    if not record and read(MANIFEST.name, ROOT) != hashes:
        raise ValueError("Content or manifest changed")
    frozen()
    summary, csv = ozone.report()
    if summary != read("ozone.json", ROOT) or csv != ozone.CSV.read_text():
        raise ValueError("Paired diagnostics differ")
    for module in (flip, window):
        if module.report() != read(module.__name__.split(".")[-1]+".json", ROOT):
            raise ValueError("Reversal diagnostics differ")
    for kind in flip.KINDS:
        for day in flip.DAYS:
            flip.load_state(kind, kind, day)
    if view.render() != view.OUTPUT.read_text():
        raise ValueError("Offline chart differs")
    if raw:
        check_raw()
    if lean:
        log = subprocess.check_output([lean, CODE/"Projection.lean"], text=True)
        if "sorryAx" in log or log != (ROOT/"lean.txt").read_text():
            raise ValueError("Lean result differs")
    if record:
        save(MANIFEST, hashes)
    print("Verified", len(hashes), "files, ozone partition, reversal windows and chart")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--record", action="store_true")
    cli.add_argument("--raw", action="store_true")
    cli.add_argument("--lean")
    verify(**vars(cli.parse_args()))
