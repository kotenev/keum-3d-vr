"""Recompute the evidence locally and check the archive against its manifest."""

import argparse
import subprocess
from pathlib import Path

import numpy as np

from experiments.bench import ROOT as PREVIOUS
from experiments.persistent import read, save, sha

from . import (
    ASSETS,
    ROOT,
    air,
    depth,
    factor,
    field,
    fixture,
    kit,
    plot,
    spatial,
    stability,
    tank,
)

MANIFEST = ROOT / "manifest.json"


def inventory():
    files = {
        p
        for d in (kit.CODE, ROOT)
        for p in d.rglob("*")
        if p.is_file() and p != MANIFEST and not p.name.startswith(".") and "__pycache__" not in p.parts
    }
    files.update(ASSETS.glob("returnmap-*"))
    files.update([kit.DOC, PREVIOUS / "manifest.json", Path("experiments/test_returnmap.py")])
    return {str(p): sha(p.read_bytes()) for p in sorted(files)}


def verify(record=False, lean=None):
    hashes = inventory()
    if not record and read(MANIFEST.name, ROOT) != hashes:
        raise ValueError("Evidence changed")
    for name, digest in read("manifest.json", PREVIOUS).items():
        if sha(Path(name).read_bytes()) != digest:
            raise ValueError(name)
    kit.check()
    audit = read("audit.json", fixture.FOLDER)
    for ext in ("step", "stl"):
        if sha((fixture.FOLDER / ("mask." + ext)).read_bytes()) != audit[ext + "_sha"]:
            raise ValueError(ext)
    n, v = fixture.validate(fixture.FOLDER / "mask.stl")
    if n != audit["triangles"]:
        raise ValueError("Triangle count")
    np.testing.assert_allclose(
        [v, audit["stl_mm3"], audit["step_mm3"]], audit["target_mm3"], rtol=1.0e-7
    )
    for path, labels in (
        (tank.OBS, tank.SPOTS),
        (tank.PROBE, tank.PROFILES),
        (field.TEMPLATE, field.HEADER),
    ):
        if path.read_text() != ",".join(labels) + "\n":
            raise ValueError(path)
    if tank.recipe() != tank.RECIPE.read_text() or plot.render() != plot.SVG.read_text():
        raise ValueError("Recipe or plot")
    for name, module, files in (
        ("tank", tank, [tank.CSV]),
        ("air", air, [air.CSV, air.DETAIL]),
        ("stability", stability, [stability.YEARLY, stability.PULSES]),
        ("spatial", spatial, [spatial.CSV]),
        ("contributions", factor, [factor.CSV]),
        ("depth", depth, [depth.CSV]),
    ):
        result, *texts = module.report()
        if result != read(name + ".json", ROOT) or texts != [p.read_text() for p in files]:
            raise ValueError(name)
        print(name, "OK", flush=True)
    if lean:
        s = subprocess.check_output([lean, kit.CODE / "Return.lean"], text=True)
        if "sorryAx" in s or s != (ROOT / "lean.txt").read_text():
            raise ValueError("Lean")
    if record:
        save(MANIFEST, hashes)
    print("Verified", len(hashes), "files")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--lean")
    cli.add_argument("--record", action="store_true")
    verify(**vars(cli.parse_args()))
