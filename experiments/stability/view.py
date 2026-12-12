"""Generate an offline reader from the verified summaries and daily columns."""

import csv
import json
from pathlib import Path

from experiments.persistent import read

from . import ROOT, budget

OUTPUT = Path("mkdocs/assets/stability-2026-12-12.html")
PAGE = Path("experiments/stability/reader.html")


def render():
    with budget.CSV.open() as f:
        records = [
            {k: v if k == "kind" else float(v) for k, v in row.items()} for row in csv.DictReader(f)
        ]
    payload = {
        "rows": records,
        "scores": read("profiles.json", ROOT)["scores"],
        "mix": read("mixing.json", ROOT)["metrics"],
        "joint": read("joint.json", ROOT),
        "optics": read("optical.json", ROOT)["thresholds"],
    }
    return PAGE.read_text().replace(
        "DATA_HERE", json.dumps(payload, separators=(",", ":"), allow_nan=False)
    )


if __name__ == "__main__":
    with OUTPUT.open("x") as f:
        f.write(render())
