"""Verify the frozen experimental bundle, including the computed diagnostics."""
import argparse
import json
from pathlib import Path

from . import ROOT, audit, comparison, sensitivity, sha, save, view

MANIFEST = ROOT / "manifest.json"


def inventory():
    folders = [ROOT, Path("experiments/continuum")]
    paths = [p for folder in folders for p in folder.rglob("*")
             if p.is_file() and p != MANIFEST and "__pycache__" not in p.parts
             and not p.name.startswith(".")]
    paths += [Path("experiments/test_continuum.py"), view.OUTPUT,
              Path("mkdocs/models/continuum-2026-12-12.md")]
    return {str(p): sha(p.read_bytes()) for p in sorted(paths)}


def verify():
    hashes = inventory()
    saved = json.loads(MANIFEST.read_bytes())
    changed = [p for p in saved.keys() | hashes.keys() if hashes.get(p) != saved.get(p)]
    if changed:
        raise ValueError(f"Different files: {sorted(changed)}")
    for module, name in ((audit, "report"), (sensitivity, "sensitivity"), (comparison, "comparison")):
        if module.report() != audit.read(name + ".json"):
            raise ValueError(f"Stale {name}")
    if view.render() != view.OUTPUT.read_text():
        raise ValueError("Viewer does not match archived fields")
    print("Verified", len(saved), "files, three analyses and the offline viewer")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true")
    if parser.parse_args().record:
        save(MANIFEST, inventory())
    verify()
