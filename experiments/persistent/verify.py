"""Read-only integrity and budget checks of the published experiment."""
import argparse
from pathlib import Path
from experiments.dynamo import ROOT as PREVIOUS
from experiments.horizons import seasons
from experiments.continuum.tables import TABLE
from . import ROOT, sha, save, read, audit, view

MANIFEST = ROOT/"manifest.json"


def inventory():
    files = [p for d in (Path("experiments/persistent"), ROOT) for p in d.rglob("*")
             if p.is_file() and p != MANIFEST and not p.name.startswith(".") and "__pycache__" not in p.parts]
    files.extend([view.OUTPUT, view.CSV, Path("experiments/test_persistent.py"),
                  Path("mkdocs/models/persistent-2026-12-12.md"), PREVIOUS/"manifest.json",
                  seasons.LAND, seasons.AIR, TABLE/"gas.npz", TABLE/"sources.json",
                  Path("labs/concave/advanced/dynamics.py"), Path("labs/concave/advanced/chemistry.py"),
                  Path("labs/concave/advanced/photodata.py"), Path("experiments/coupled/kinetics.py"),
                  Path("experiments/continuum/infrared.py"), Path("experiments/horizons/seasons.py"),
                  Path("experiments/horizons/climate.py"), Path("experiments/dynamo/multiscale.py")])
    return {str(p): sha(p.read_bytes()) for p in sorted(files)}


def verify():
    hashes = inventory()
    if hashes != read(MANIFEST.name):
        raise ValueError("Archive content changed")
    if audit.report() != read("report.json"):
        raise ValueError("Diagnostics differ")
    if view.render() != (view.OUTPUT.read_text(), view.CSV.read_text()):
        raise ValueError("Stale display")
    print("Verified", len(hashes), "files, 12 paired trajectories, budgets, snapshots and dashboard")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true")
    if parser.parse_args().record:
        save(MANIFEST, inventory())
    verify()
