"""Read-only verification of output bytes, atmosphere reductions, CAD records and wave physics."""
from pathlib import Path
import argparse
import csv
import json
import zipfile
import numpy as np
from experiments.horizons import ROOT as PREVIOUS
from . import ROOT, save, sha, read, audit, wave, view, measure

MANIFEST = ROOT/"manifest.json"
BUNDLE = Path("mkdocs/assets/dynamo-bench-2026-12-12.zip")


def inventory():
    files = [p for d in (Path("experiments/dynamo"), ROOT) for p in d.rglob("*")
             if p.is_file() and p != MANIFEST and not p.name.startswith(".") and "__pycache__" not in p.parts]
    files.extend([view.OUTPUT, BUNDLE, Path("experiments/test_dynamo.py"),
                  Path("mkdocs/models/dynamo-2026-12-12.md"), PREVIOUS/"manifest.json",
                  PREVIOUS/"season_72.npz", PREVIOUS/"land.nc", PREVIOUS/"air.sig995.mon.ltm.1991-2020.nc"])
    return {str(p): sha(p.read_bytes()) for p in sorted(files)}


def package():
    with zipfile.ZipFile(BUNDLE, "x") as archive:
        for path in sorted((ROOT/"bench").glob("*")):
            if path.is_file() and not path.name.startswith("."):
                archive.writestr(zipfile.ZipInfo(path.name), path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)


def verify():
    hashes = inventory()
    if read(MANIFEST.name) != hashes:
        raise ValueError("Archive content changed")
    if json.loads(json.dumps(audit.report(), allow_nan=False)) != read("report.json"):
        raise ValueError("Saved diagnostics differ")
    if view.render() != view.OUTPUT.read_text():
        raise ValueError("Stale viewer")
    folder = ROOT/"bench"
    with zipfile.ZipFile(BUNDLE) as archive:
        members = {p.name for p in folder.iterdir() if p.is_file() and not p.name.startswith(".")}
        if set(archive.namelist()) != members:
            raise ValueError("Incomplete bundle")
        for name in members:
            if archive.read(name) != (folder/name).read_bytes():
                raise ValueError(name)
    for name, row in read("bench/solids.json").items():
        if (row["sha256"] != sha((folder/(name+".step")).read_bytes()) or
                abs(row["volume_mm3"]/row["target_mm3"]-1.) > 1.e-6):
            raise ValueError(name)
    with (folder/"predicted_vna.csv").open() as f:
        rows = csv.reader(f)
        if next(rows) != measure.HEADER:
            raise ValueError("CSV header")
        np.testing.assert_array_equal(np.array(list(rows), float), measure.targets(folder))
    for group in read("bench/waves.json").values():
        for r in group:
            s = wave.solve(**r["parameters"])
            np.testing.assert_allclose(s, np.array(r["S_real"])+1j*np.array(r["S_imag"]), atol=1e-10)
    print("Verified", len(hashes), "files, atmospheric diagnostics, 69 wave solutions and viewer")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--package", action="store_true")
    args = parser.parse_args()
    if args.package:
        package()
    if args.record:
        save(MANIFEST, inventory())
    if not args.package or args.record:
        verify()
