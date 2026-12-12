"""Recompute archived physical tests and space-time diagnostics without network access."""

import argparse
import subprocess
from pathlib import Path

from experiments.discrimination import ROOT as PREVIOUS
from experiments.persistent import read, save, sha
from experiments.seasonal import ROOT as SEASON

from . import (
    ROOT,
    annual,
    audit,
    budget,
    cloud_clock,
    cloud_limit,
    daylight,
    interferometer,
    laboratory,
    layers,
    overlap,
    replication,
    sondes,
    view,
)

CODE = Path("experiments/validation")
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
            Path("experiments/test_validation.py"),
            Path("mkdocs/models/validation-2026-12-12.md"),
            PREVIOUS / "manifest.json",
            SEASON / "manifest.json",
            view.OUTPUT,
            audit.CSV,
            annual.CSV,
            interferometer.TEMPLATE,
            Path("experiments/concavity/refraction.py"),
            Path("experiments/profiles/features.py"),
            Path("research_tools/atmosphere_ozonesonde.py"),
        ]
    )
    return {str(p): sha(p.read_bytes()) for p in sorted(files)}


def verify(record=False, lean=None):
    hashes = inventory()
    if not record and read(MANIFEST.name, ROOT) != hashes:
        raise ValueError("File inventory changed")
    for module, file in ((audit, "resolution"), (laboratory, "laboratory"), (layers, "layers")):
        result, text = module.report()
        path = audit.CSV if module == audit else ROOT / (file + ".csv")
        if read(file + ".json", ROOT) != result or text != path.read_text():
            raise ValueError(file)
    result, text = annual.report()
    if read("annual.json", ROOT) != result or text != annual.CSV.read_text():
        raise ValueError("Annual diagnostics changed")
    result, files = sondes.report()
    if result != read("sondes.json", ROOT) or any(
        t != (sondes.FOLDER / k).read_text() for k, t in files.items()
    ):
        raise ValueError("Sounding diagnostics changed")
    for module, file in (
        (replication, "replication"),
        (cloud_clock, "clock"),
        (cloud_limit, "cloud_limit"),
        (overlap, "overlap"),
        (daylight, "daylight"),
        (budget, "budget"),
    ):
        if module.report() != read(file + ".json", ROOT):
            raise ValueError(file)
    if view.render() != view.OUTPUT.read_text():
        raise ValueError("Interactive reader changed")
    if lean:
        text = subprocess.check_output([lean, CODE / "Gradient.lean"], text=True)
        if "sorryAx" in text or text != (ROOT / "lean.txt").read_text():
            raise ValueError("Lean output changed")
    if record:
        save(MANIFEST, hashes)
    print("Verified", len(hashes), "files, measured data, numerical contrasts and ozone budgets")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--record", action="store_true")
    cli.add_argument("--lean")
    verify(**vars(cli.parse_args()))
