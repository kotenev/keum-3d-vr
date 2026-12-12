"""Reconstruct annual records directly from inventories and fluxes at every step."""
import argparse
import csv
import io
from pathlib import Path
import numpy as np
from experiments.horizons import seasons
from experiments.persistent import read, save, sha, ROOT as PREVIOUS
from experiments.persistent.run import DU, MECH, KINDS, NAMES
from . import ROOT
from .run import digest, FIELDS

CSV = Path("mkdocs/assets/trajectory-2026-12-12.csv")
LEVELS = (12, 24, 48)


def audit(folder, steps):
    meta = read("run.json", folder)
    if (meta["mode"] != "mixture" or meta["steps"] != steps or meta["start"] != 0
            or meta["end"] != 300 or tuple(meta["species"]) != NAMES or meta["labels"] != FIELDS
            or not meta["rain"] or not meta["detailed"] or meta["worst_W_m2"] > 1.e-8
            or meta["drift"] > 1.e-8):
        raise ValueError("Invalid run metadata")
    for name in ("100", "200", "300", "steps", "annual"):
        if sha((folder/(name+".npz")).read_bytes()) != meta["files"][name]:
            raise ValueError(f"Digest mismatch {name}")
    with np.load(folder/"steps.npz") as data:
        clock, columns, signals, hashes = (data[key] for key in ("clock", "columns", "signals", "hashes"))
    with np.load(folder/"annual.npz") as data:
        annual = dict(data)
    count = 300*steps
    np.testing.assert_array_equal(clock, np.arange(count+1))
    if (columns.shape != (count+1, 4, 22) or signals.shape != (count, 2, 2, 2)
            or not np.isfinite(columns).all() or columns.min() < 0 or not np.isfinite(signals).all()
            or hashes.shape != (count+1, 32) or len(np.unique(hashes, axis=0)) != count+1):
        raise ValueError("Repeated or invalid chemical state")
    np.testing.assert_array_equal(columns[steps::steps], annual["inventory"])
    inventory = columns[steps::steps].copy()
    inventory[..., 12] += annual["store"]
    drift = abs((inventory @ MECH.element_matrix[:4].T)/annual["initial"]-1.)
    np.testing.assert_allclose(drift, annual["drift"], atol=1.e-13)
    np.testing.assert_allclose(drift.max(), meta["drift"], atol=1.e-13)
    ozone = columns[1:, :, 5].reshape(300, steps, 2, 2).mean(axis=1)/DU
    avg = signals.reshape(300, steps, 2, 2, 2).mean(axis=1)
    h = annual["history"]
    np.testing.assert_allclose(ozone, h[:, :, 6:8], atol=1.e-10, rtol=0.)
    np.testing.assert_allclose(avg[:, 0], h[:, :, 4:6], atol=1.e-10, rtol=0.)
    np.testing.assert_allclose(h[:, :, 1]-h[:, :, 2], h[:, :, 3], atol=1.e-12)
    area, _ = seasons.operator(meta["n"])
    for year in (100, 200, 300):
        with np.load(folder/f"{year}.npz") as data:
            i = year*steps
            if (data["step"] != i or data["mode"].item() != meta["mode"]
                    or digest(data["state"]) != hashes[i].tobytes()):
                raise ValueError("Checkpoint does not match the live trajectory")
            actual = np.einsum("i,z,cizs->cs", area/area.sum(), np.diff(annual["z"]), data["state"])
            np.testing.assert_array_equal(actual, columns[i])
    if steps in (24, 48):
        with np.load(PREVIOUS/f"ir{steps}/annual.npz") as archive:
            np.testing.assert_allclose(h[:, :, [0, 2, 6]], archive["history"][:, :, [0, 2, 6]],
                                       rtol=0., atol=1.e-10)
    return dict(steps_done=count, unique_states=count+1, max_drift=meta["drift"],
                max_residual_W_m2=meta["worst_W_m2"], years={str(i): h[i-1].tolist()
                for i in (1, 10, 50, 100, 101, 200, 300)}), h, avg[:, 1]


def report(root=ROOT):
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["steps", "kind", "year", *FIELDS, "ozone_only_SW_W_m2", "ozone_only_LW_W_m2"])
    runs = {}
    for steps in LEVELS:
        name = f"m{steps}"
        runs[name], h, ozone = audit(root/name, steps)
        for i, kind in enumerate(KINDS):
            for year in range(300):
                writer.writerow([steps, kind, year+1, *h[year, i], *ozone[year, i]])
    validation = read("validation.json", root)
    files = read("m48/run.json", root)["files"]
    if (validation["restart"]["snapshot"] != files["300"] or validation["restart"]["source"] != files["200"]
            or validation["challenge"]["checkpoint"] != files["100"]):
        raise ValueError("Replay source mismatch")
    return dict(runs=runs, labels=FIELDS, kinds=list(KINDS)), output.getvalue()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--csv", type=Path, default=CSV)
    args = parser.parse_args()
    summary, text = report(args.root)
    save(args.root/"summary.json", summary)
    with args.csv.open("x") as f:
        f.write(text)
