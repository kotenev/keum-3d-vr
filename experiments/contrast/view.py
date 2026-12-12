"""Generate a local dashboard from archived numeric records."""

import csv
import json
from pathlib import Path

from experiments.persistent import read

from . import ROOT, audit, disk

OUTPUT = Path("mkdocs/assets/contrast-2026-12-12.html")
PAGE = Path("experiments/contrast/reader.html")


def render():
    with audit.CSV.open() as f:
        rows = list(csv.DictReader(f))
    curves = {
        k: [float(r["end_DU"]) for r in rows if r["case"] + "_" + r["state"] == k]
        for k in sorted({r["case"] + "_" + r["state"] for r in rows})
    }
    with disk.CSV.open() as f:
        sun = list(csv.DictReader(f))
    payload = {
        "curves": curves,
        "scores": read("scores.json", ROOT)["contrasts"],
        "late": read("transfer.json", ROOT),
        "disk": read("disk.json", ROOT),
        "radius": sum(float(v["radius60"]) for v in sun) / len(sun),
    }
    return PAGE.read_text().replace(
        "DATA_HERE", json.dumps(payload, separators=(",", ":"), allow_nan=False).replace("<", r"\u003c")
    )


if __name__ == "__main__":
    with OUTPUT.open("x") as f:
        f.write(render())
