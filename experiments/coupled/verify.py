"""Read-only verification of the coupled atmosphere archive and derived results."""
import argparse
from pathlib import Path
import numpy as np
from . import ROOT, audit, confirmation, pairs, view, read, save, sha

MANIFEST = ROOT / "manifest.json"


def inventory():
    files = [p for folder in (ROOT, Path("experiments/coupled")) for p in folder.rglob("*")
             if p.is_file() and p != MANIFEST and "__pycache__" not in p.parts
             and not p.name.startswith(".")]
    files.extend([Path("experiments/test_coupled.py"), view.OUTPUT,
                  Path("mkdocs/models/coupled-2026-12-12.md"),
                  Path("data/continuum_2026-12-12/manifest.json")])
    return {str(p): sha(p.read_bytes()) for p in sorted(files)}


def verify():
    hashes = inventory()
    saved = read(MANIFEST.name)
    changes = [p for p in saved.keys() | hashes.keys() if hashes.get(p) != saved.get(p)]
    if changes:
        raise ValueError(f"Different files: {sorted(changes)}")
    if audit.report() != read("report.json"):
        raise ValueError("Stale diagnostics")
    if dict(pairs=pairs.check(), confirmation=confirmation.check()) != read("extra.json"):
        raise ValueError("Stale paired runs or forecast")
    if view.render() != view.OUTPUT.read_text():
        raise ValueError("Stale maps")
    for case in pairs.EXTRA:
        r = read(f"replay/{case}.json")
        with np.load(ROOT/"planet"/(case+".npz")) as stored:
            if r != dict(case=case, identical_history=True, identical_fields=len(stored.files)):
                raise ValueError(f"Replay mismatch for {case}")
    replay = read("recheck.json")
    if not (sorted(r["level"] for r in replay) == [3, 4, 5, 6] and all(r["identical"] for r in replay)):
        raise ValueError("BDF history check failed")
    print("Verified", len(saved), "files, four grid studies, three cloud studies, ten global runs and maps")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true")
    if parser.parse_args().record:
        save(MANIFEST, inventory())
    verify()
