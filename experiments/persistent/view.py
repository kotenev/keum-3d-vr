"""Offline dashboard and a machine-readable annual series."""
import csv
import io
import json
from pathlib import Path
import numpy as np
from . import ROOT
from .audit import CASES
from .run import LABELS, KINDS

OUTPUT = Path("mkdocs/assets/persistent-2026-12-12.html")
CSV = OUTPUT.with_suffix(".csv")


def render(folder=ROOT):
    data = {}
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["case", "kind", "year", *LABELS])
    for name in CASES:
        with np.load(folder/name/"annual.npz") as a:
            history = a["history"]
            for i, kind in enumerate(KINDS):
                for year, row in enumerate(history[:, i], 1):
                    writer.writerow([name, kind, year, *row])
            data[name] = history.transpose(1, 2, 0).round(10).tolist()
    html = Path(__file__).with_name("viewer.html").read_text()
    return html.replace("__DATA__", json.dumps(data, separators=(",", ":"), allow_nan=False)), buffer.getvalue()


if __name__ == "__main__":
    for path, text in zip((OUTPUT, CSV), render()):
        with path.open("x") as f:
            f.write(text)
