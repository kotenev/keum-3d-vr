"""Portable comparison of the recorded resolution and observational checks."""

import csv
import json
from pathlib import Path

from experiments.persistent import read

from . import ROOT
from .annual import CSV
from .collect import FOLDER

OUTPUT = Path("mkdocs/assets/validation-2026-12-12.html")


def render():
    with (FOLDER / "air.csv").open() as f:
        air = [
            {
                "file": r["file"],
                "site": r["station"],
                "actual": float(r["air_ppm"]),
                "upper": float(r["air_max_ppm"]),
                "target": float(r["required_ppm"]),
            }
            for r in csv.DictReader(f)
        ]
    data = {
        k: read(k + ".json", ROOT)
        for k in ("resolution", "sondes", "laboratory", "cloud_limit", "replication", "layers")
    }
    with CSV.open() as f:
        data["annual"] = [
            [float(r[k]) for k in ("inverse_daily_mean_DU", "outside_daily_mean_DU", "delta_mean_DU")]
            for r in csv.DictReader(f)
        ]
    data["air"] = sorted(air, key=lambda r: r["actual"])
    encoded = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    return Path(__file__).with_name("viewer.html").read_text().replace("/*DATA*/", encoded)


if __name__ == "__main__":
    OUTPUT.write_text(render())
