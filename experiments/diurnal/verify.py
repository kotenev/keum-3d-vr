"""Recompute the paired budgets, maps and station predictions from offline inputs."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from experiments.persistent import read, save, sha
from . import ROOT, SOURCE, PREVIOUS, audit, observations, view

MANIFEST = ROOT/"manifest.json"


def inventory():
    files = [p for d in (Path("experiments/diurnal"), ROOT) for p in d.rglob("*")
             if p.is_file() and p != MANIFEST and not p.name.startswith(".") and "__pycache__" not in p.parts]
    files.extend([view.OUTPUT, audit.CSV, Path("experiments/test_diurnal.py"),
                  Path("mkdocs/models/diurnal-2026-12-12.md"), PREVIOUS/"manifest.json", SOURCE,
                  PREVIOUS/"m48/run.json", observations.holdout.FOLDER/"fit.json"])
    files.extend(Path("experiments/persistent")/s for s in ("neutral.cpp", "thermal.hpp", "model.py"))
    return {str(p): sha(p.read_bytes()) for p in sorted(files)}


def verify(record=False):
    hashes = inventory()
    if not record and read(MANIFEST.name, ROOT) != hashes:
        raise ValueError("Archive content changed")
    summary, csv = audit.report()
    if summary != read("summary.json", ROOT) or csv != audit.CSV.read_text() or view.render() != view.OUTPUT.read_text():
        raise ValueError("Saved diagnostics differ")
    folder = ROOT/"observations"
    rows = observations.predict(folder)
    with TemporaryDirectory() as tmp:
        path = Path(tmp)/"blocks.csv"
        observations.geometry.write_csv(path, rows)
        if path.read_bytes() != (folder/path.name).read_bytes():
            raise ValueError("Raw station archive differs from scored blocks")
    if record:
        save(MANIFEST, hashes)
    print("Verified", len(hashes), "files,", len(summary["pairs"]), "pairs,",
          len(audit.DIAGNOSTIC), "diagnostic pairs and", len(rows), "observed blocks")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true")
    verify(parser.parse_args().record)
