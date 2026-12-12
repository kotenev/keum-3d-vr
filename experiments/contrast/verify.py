"""Reconstruct the numerical report from restarts, transits and raw soundings."""

import argparse
import subprocess
from pathlib import Path

from experiments.continuum.medium import FIT
from experiments.persistent import read, save, sha
from experiments.stability import ROOT as PREVIOUS

from . import (
    ROOT,
    audit,
    collect,
    disk,
    envelope,
    history,
    score,
    timing,
    transfer,
    view,
)

CODE = Path("experiments/contrast")
MANIFEST = ROOT / "manifest.json"


def inventory():
    files = [
        f
        for d in (CODE, ROOT)
        for f in d.rglob("*")
        if f.is_file() and f != MANIFEST and not f.name.startswith(".") and "__pycache__" not in f.parts
    ]
    files.extend([m.CSV for m in (audit, score, transfer, disk, envelope, history)])
    files.extend(
        [
            FIT,
            PREVIOUS / "manifest.json",
            view.OUTPUT,
            Path("experiments/test_contrast.py"),
            Path("mkdocs/models/contrast-2026-12-12.md"),
            collect.old.FOLDER / "plan.json",
            collect.prior.D / "plan.json",
            Path("experiments/validation/sondes.py"),
            Path("experiments/seasonal/direct.py"),
            Path("experiments/diurnal/radiation.py"),
        ]
    )
    for i in range(len(collect.old.STATIONS)):
        files.append(collect.old.FOLDER / f"{i}.html")
    for kind in ("inverse", "outside"):
        for ext in ("json", "npz"):
            files.append(PREVIOUS / "transport" / kind / ("1095." + ext))
    return {str(p): sha(p.read_bytes()) for p in sorted(files)}


def verify(record=False, lean=None):
    hashes = inventory()
    if not record and read(MANIFEST.name, ROOT) != hashes:
        raise ValueError("File inventory changed")
    balance, text, runs = audit.report()
    for name, module, (data, csv) in (
        ("balance", audit, (balance, text)),
        ("scores", score, score.report(runs)),
        ("transfer", transfer, transfer.report(runs)),
        ("envelope", envelope, envelope.report(runs)),
        ("disk", disk, disk.report()),
        ("history", history, history.report()),
    ):
        if data != read(name + ".json", ROOT) or csv != module.CSV.read_text():
            raise ValueError(name)
    if timing.report() != read("timing.json", ROOT) or view.render() != view.OUTPUT.read_text():
        raise ValueError("Angular conversion or interface")
    if lean:
        result = subprocess.check_output([lean, CODE / "Contrast.lean"], text=True)
        if "sorryAx" in result or (ROOT / "lean.txt").read_text() != result:
            raise ValueError("Lean proof inventory")
    if record:
        save(MANIFEST, hashes)
    print(
        "Verified", len(hashes), "files, 6 x 91 days, 145 launches, 379 solar pairs and 4 annual windows"
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--record", action="store_true")
    cli.add_argument("--lean")
    verify(**vars(cli.parse_args()))
