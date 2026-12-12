"""Check the evidence chain and reconstruct all diagnostics without network access."""

import argparse
import subprocess
from pathlib import Path

from experiments.continuum.medium import FIT
from experiments.contrast import ROOT as PRIOR
from experiments.persistent import read, save, sha
from experiments.stability import ROOT as OLDER

from . import (
    ROOT,
    compare,
    guide,
    ledger,
    maxwell,
    pulse,
    refinement,
    satellite,
    shadow,
    view,
)

MANIFEST = ROOT / "manifest.json"
CODE = Path("experiments/equilibrium")


def inventory():
    files = [
        f
        for d in (CODE, ROOT)
        for f in d.rglob("*")
        if f.is_file() and f != MANIFEST and not f.name.startswith(".") and "__pycache__" not in f.parts
    ]
    files.extend(
        [m.CSV for m in (compare, guide, ledger, maxwell, pulse, refinement, satellite, shadow)]
    )
    files.extend(
        [
            compare.MAPS,
            ledger.LAYERS,
            FIT,
            PRIOR / "manifest.json",
            OLDER / "manifest.json",
            view.OUTPUT,
            Path("experiments/test_equilibrium.py"),
            Path("mkdocs/models/equilibrium-2026-12-12.md"),
            Path("astronomy/ephemeris.py"),
            Path("experiments/seasonal/direct.py"),
            Path("experiments/seasonal/model.py"),
            Path("experiments/diurnal/radiation.py"),
            Path("experiments/closure/fast.py"),
            Path("experiments/validation/vertical.py"),
        ]
    )
    return {str(p): sha(p.read_bytes()) for p in sorted(files)}


def verify(record=False, lean=None, source=None):
    hashes = inventory()
    if not record and read(MANIFEST.name, ROOT) != hashes:
        raise ValueError("File inventory changed")
    for previous in (PRIOR, OLDER):
        for name, digest in read("manifest.json", previous).items():
            if sha(Path(name).read_bytes()) != digest:
                raise ValueError(name)
    if satellite.extract() != satellite.CSV.read_text():
        raise ValueError("Raw maps")
    if source:
        shadow.check_source(source)
    for name, module in (
        ("annual", ledger),
        ("comparison", compare),
        ("resolution", refinement),
        ("guide", guide),
        ("pulse", pulse),
        ("maxwell", maxwell),
        ("shadows", shadow),
    ):
        result, csv, *rest = module.report()
        if result != read(name + ".json", ROOT) or csv != module.CSV.read_text():
            raise ValueError(name)
        if rest and rest != [(compare.MAPS if module is compare else ledger.LAYERS).read_text()]:
            raise ValueError("Spatial data")
    if view.render() != view.OUTPUT.read_text():
        raise ValueError("Interface")
    if lean:
        s = subprocess.check_output([lean, CODE / "Equilibrium.lean"], text=True)
        if "sorryAx" in s or s != (ROOT / "lean.txt").read_text():
            raise ValueError("Lean")
    if record:
        save(MANIFEST, hashes)
    print(
        "Verified",
        len(hashes),
        "files, 2 trajectories of 365 days each, 4 pulses, 36 mesh and radiation trials, 120 monthly maps and 15 Maxwell solves",
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--record", action="store_true")
    cli.add_argument("--lean")
    cli.add_argument("--source", type=Path)
    verify(**vars(cli.parse_args()))
