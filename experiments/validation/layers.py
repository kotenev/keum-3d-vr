"""Attribute matched ozone profile errors to the eight resolved height bins."""

import csv
import zipfile

import numpy as np

from experiments.discrimination.solar import as_csv
from experiments.persistent import read, save, sha
from experiments.profiles.features import parse

from . import ROOT
from .sondes import EDGES, FOLDER, KINDS, layer_columns, snapshot


def report():
    fields = {}
    for kind in KINDS:
        d = ROOT / "day621" / kind
        info = read("latest.json", d)
        path = d / info["state"]
        if sha(path.read_bytes()) != info["sha256"] or info["days"] != 621:
            raise ValueError(d)
        with np.load(path) as a:
            fields[kind] = a["gas"][:, 2:10, 5].reshape(4, 8, 8)
    models = {d: np.stack([snapshot(d, k) for k in KINDS]) for d in (91, 128, 256, 365, 456)}
    models[621] = np.stack(list(fields.values()))
    with (FOLDER / "ozone.csv").open() as f:
        rows = list(csv.DictReader(f))
    hashes = read("sources.json", FOLDER)
    out, records = {}, []
    with zipfile.ZipFile(FOLDER / "profiles.zip") as arc:
        for d, grids in models.items():
            items = []
            for row in rows:
                if int(row["target"]) != (d - 1) % 365 + 1:
                    continue
                raw = arc.read(row["file"])
                if sha(raw) != hashes[row["file"]]:
                    raise ValueError(row)
                _, _, width, y, est = layer_columns(parse(raw)[0], grids)
                loss = abs(est - y) / y.sum()
                if d <= 365:
                    np.testing.assert_allclose(
                        loss.sum(1), [float(row[k + "_loss"]) for k in KINDS], rtol=1.0e-13
                    )
                items.append(np.vstack([y, est, loss]))
                for i, z in enumerate(EDGES[:-1]):
                    records.append(
                        {
                            "day": d,
                            "file": row["file"],
                            "lower_m": z,
                            "coverage_m": width[i],
                            "observed": y[i],
                            "inverse": est[0, i],
                            "outside": est[1, i],
                            "inverse_loss": loss[0, i],
                            "outside_loss": loss[1, i],
                        }
                    )
            avg = np.mean(items, axis=0)
            out[str(d)] = {
                "flights": len(items),
                "observed": avg[0].tolist(),
                "inverse": avg[1].tolist(),
                "outside": avg[2].tolist(),
                "inverse_loss": avg[3].tolist(),
                "outside_loss": avg[4].tolist(),
            }
    return out, as_csv(records)


if __name__ == "__main__":
    result, text = report()
    save(ROOT / "layers.json", result)
    with (ROOT / "layers.csv").open("x") as f:
        f.write(text)
