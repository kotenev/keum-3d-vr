"""Recompute the evidence package without network access or live checkpoint writes."""

import argparse
import subprocess
from pathlib import Path

from experiments.persistent import read, save, sha
from experiments.validation.interferometer import TEMPLATE

from . import ROOT, balance, field, surface, view

MANIFEST = ROOT / "manifest.json"
CODE = Path("experiments/closure")


def inventory():
    files = [
        p
        for folder in (ROOT, CODE)
        for p in folder.rglob("*")
        if p.is_file() and p != MANIFEST and not p.name.startswith(".") and "__pycache__" not in p.parts
    ]
    files.extend(
        [
            balance.CSV,
            balance.FLUX,
            view.OUTPUT,
            field.TEMPLATE,
            TEMPLATE,
            Path("experiments/test_closure.py"),
            Path("mkdocs/models/closure-2026-12-12.md"),
            surface.PREVIOUS / "manifest.json",
            balance.FOLDER / "profiles.zip",
            balance.FOLDER / "ozone.csv",
            balance.FOLDER / "sources.json",
            Path("experiments/continuum/infrared.py"),
            Path("experiments/seasonal/cloud.py"),
            Path("experiments/seasonal/direct.py"),
            Path("experiments/seasonal/model.py"),
        ]
    )
    return {str(p): sha(p.read_bytes()) for p in sorted(files)}


def verify(record=False, lean=None, replay=None):
    hashes = inventory()
    if not record and hashes != read(MANIFEST.name, ROOT):
        raise ValueError("Changed evidence inventory")
    for title, fn, path in (
        ("budgets", balance.budgets, balance.CSV),
        ("resolution", balance.resolution, balance.FLUX),
    ):
        result, csv = fn()
        if result != read(title + ".json", ROOT) or csv != path.read_text():
            raise ValueError(title)
    if (
        field.report() != read("field.json", ROOT)
        or field.TEMPLATE.read_text() != ",".join(field.COLUMNS) + "\n"
    ):
        raise ValueError("Field data")
    if view.render() != view.OUTPUT.read_text():
        raise ValueError("Reader")
    if lean:
        out = subprocess.check_output([lean, CODE / "Closure.lean"], text=True)
        if "sorryAx" in out or out != (ROOT / "lean.txt").read_text():
            raise ValueError("Lean")
    if replay:
        from .continuation import verify_replay

        if verify_replay(replay) != read("replay.json", ROOT):
            raise ValueError("Accelerated replay")
    if record:
        save(MANIFEST, hashes)
    print(
        "Verified",
        len(hashes),
        "files, 392 daily budgets, both trajectories, 26 grid experiments and optical diagnostics",
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--record", action="store_true")
    cli.add_argument("--lean")
    cli.add_argument("--replay", type=Path)
    verify(**vars(cli.parse_args()))
