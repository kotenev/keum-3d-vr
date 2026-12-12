"""Verify content, state history, radiative diagnostics and display without running the solver."""
import argparse
from pathlib import Path
from experiments.persistent import ROOT as PREVIOUS, read, save, sha
from . import ROOT, audit, view

MANIFEST = ROOT/"manifest.json"


def inventory():
    files = [p for d in (Path("experiments/trajectory"), ROOT) for p in d.rglob("*")
             if p.is_file() and p != MANIFEST and not p.name.startswith(".") and "__pycache__" not in p.parts]
    files.extend([view.OUTPUT, audit.CSV, Path("experiments/test_trajectory.py"),
                  Path("mkdocs/models/trajectory-2026-12-12.md"), PREVIOUS/"manifest.json",
                  PREVIOUS/"ir24/annual.npz", PREVIOUS/"ir48/annual.npz"])
    return {str(p): sha(p.read_bytes()) for p in sorted(files)}


def verify():
    hashes = inventory()
    if read(MANIFEST.name, ROOT) != hashes:
        raise ValueError("Archive content changed")
    summary, csv = audit.report()
    if summary != read("summary.json", ROOT) or csv != audit.CSV.read_text() or view.render() != view.OUTPUT.read_text():
        raise ValueError("Saved diagnostics differ")
    print("Verified", len(hashes), "files, 25,200 chemical steps, nine checkpoints and offline chart")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true")
    if parser.parse_args().record:
        save(MANIFEST, inventory())
    verify()
