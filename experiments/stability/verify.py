"""Audit raw sources, extract optional PDF again and reconstruct the tables."""

import argparse
import subprocess
from pathlib import Path

from experiments.closure import ROOT as PREVIOUS
from experiments.persistent import read, save, sha

from . import (
    ROOT,
    budget,
    cloud_audit,
    collect,
    joint,
    mix_audit,
    optical,
    profiles,
    shape,
    swap,
    view,
)

CODE = Path("experiments/stability")
MANIFEST = ROOT / "manifest.json"


def inventory():
    files = [
        p
        for d in (CODE, ROOT)
        for p in d.rglob("*")
        if p.is_file() and p != MANIFEST and not p.name.startswith(".") and "__pycache__" not in p.parts
    ]
    files.extend(
        [
            budget.CSV,
            cloud_audit.CSV,
            mix_audit.CSV,
            optical.CSV,
            profiles.CSV,
            view.OUTPUT,
            swap.TEMPLATE,
            Path("experiments/test_stability.py"),
            Path("mkdocs/models/stability-2026-12-12.md"),
            PREVIOUS / "manifest.json",
            collect.old.FOLDER / "plan.json",
            Path("experiments/seasonal/wind.py"),
            Path("experiments/validation/sondes.py"),
            Path("experiments/validation/interferometer.py"),
            Path("experiments/validation/vertical.py"),
        ]
    )
    return {str(p): sha(p.read_bytes()) for p in sorted(files)}


def verify(record=False, lean=None, pdf=None):
    hashes = inventory()
    if not record and hashes != read(MANIFEST.name, ROOT):
        raise ValueError("File inventory changed")
    for title, mod in (
        ("budget", budget),
        ("cloud", cloud_audit),
        ("mixing", mix_audit),
        ("profiles", profiles),
    ):
        result, csv = mod.report()
        if result != read(title + ".json", ROOT) or csv != mod.CSV.read_text():
            raise ValueError(title)
    if shape.report() != read("shape.json", ROOT):
        raise ValueError("Profile shape")
    if joint.report() != read("joint.json", ROOT):
        raise ValueError("Joint resolution")
    if pdf and optical.table(pdf) != optical.CSV.read_text():
        raise ValueError("PDF extraction")
    if (
        optical.report() != read("optical.json", ROOT)
        or swap.TEMPLATE.read_text() != ",".join(swap.COLUMNS) + "\n"
    ):
        raise ValueError("Optical observations")
    if view.render() != view.OUTPUT.read_text():
        raise ValueError("Viewer")
    if lean:
        out = subprocess.check_output([lean, CODE / "Stability.lean"], text=True)
        if "sorryAx" in out or out != (ROOT / "lean.txt").read_text():
            raise ValueError("Lean")
    if record:
        save(MANIFEST, hashes)
    print(
        "Verified", len(hashes), "files, 1095-day checkpoints, 38 cloud simulations and 37 sonde files"
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--record", action="store_true")
    cli.add_argument("--lean")
    cli.add_argument("--pdf", type=Path)
    verify(**vars(cli.parse_args()))
