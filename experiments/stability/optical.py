"""Reproduce the *changes* of gradient in Basu et al. (2016), Figure 4."""

import argparse
import csv
import subprocess
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from experiments.continuum.medium import R
from experiments.discrimination.solar import as_csv
from experiments.persistent import save, sha

from . import ROOT

DOI = "10.1117/1.OE.55.9.090503"
URL = "https://pdfs.semanticscholar.org/5b1c/2bcc8e1ed46c26e69b2553b2ea2a8e6455e7.pdf"
DIGEST = "1ea5c02c468cd420fdadf578e399f99bfbc6128057c1bcfafaa958e918107bfc"
CSV = Path("mkdocs/assets/stability-optical-2026-12-12.csv")
START = datetime(2014, 7, 24, 21, 33)
LENGTH = 12800.0
THRESHOLDS = (32, 48, 64)
Y0 = 394.25
SCALE = 59.82


def pixels(pdf):
    if sha(pdf.read_bytes()) != DIGEST:
        raise ValueError("Check page layout and calibration for this PDF")
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(["pdfimages", "-f", "4", "-l", "4", pdf, Path(d) / "raw"], check=True)
        raw = (Path(d) / "raw-002.ppm").read_bytes()
    header = b"P6\n1000 536\n255\n"
    if not raw.startswith(header):
        raise ValueError("Unexpected image")
    return np.frombuffer(raw[len(header) :], dtype=np.uint8).reshape(536, 1000, 3)[:, :, 0]


def digitize(gray, threshold):
    # The 48 equal horizontal divisions span five hours each. Grid dashes
    # are lighter than the trace. Ignore the frame and isolated dark pixels.
    yy, xx = np.nonzero(gray[5:479, 40:979] < threshold)
    xx += 40
    yy += 5
    estimates = []
    for col in np.unique(xx):
        rows = yy[xx == col]
        if len(rows) < 2:
            continue
        estimates.append((int((col - 37.75) * 240 / 942.5), float(np.median(rows))))
    return estimates


def table(pdf):
    gray = pixels(pdf)
    out = [{"hour": j, "start_EST": (START + timedelta(hours=j)).isoformat()} for j in range(240)]
    for threshold in THRESHOLDS:
        trace = digitize(gray, threshold)
        for row in out:
            values = [v for h, v in trace if h == row["hour"]]
            row[f"columns_{threshold}"] = len(values)
            row[f"median_y_{threshold}"] = float(np.median(values)) if len(values) >= 2 else ""
    return as_csv(out)


def delta(change, length=LENGTH):
    """First-order differential refractivity, ppm/km for a shift in metres."""
    if not np.isfinite(change) or not np.isfinite(length) or length <= 0:
        raise ValueError("Invalid path")
    return -2e9 * change / length**2


def report():
    with CSV.open() as f:
        rows = list(csv.DictReader(f))
    if len(rows) != 240:
        raise ValueError("Expected 240 hourly bins")
    results = {}
    for t in THRESHOLDS:
        nights = []
        kept = []
        for i, row in enumerate(rows):
            stamp = START + timedelta(hours=i)
            if int(row["hour"]) != i or stamp.isoformat() != row["start_EST"]:
                raise ValueError("Inconsistent times")
            y = row[f"median_y_{t}"]
            cols = int(row[f"columns_{t}"])
            if not 0 <= cols <= 4 or bool(y) != (cols >= 2):
                raise ValueError("Invalid coverage")
            if y:
                if not 5 <= float(y) < 479:
                    raise ValueError("Out of range")
                kept.append((i, (Y0 - float(y)) / SCALE))
        for d in range(10):
            # Midpoints 00:03 to 05:03 and 13:03 to 17:03 EST on each date.
            h = [v for i, v in kept if 2 <= i - 24 * d <= 7]
            ref = [v for i, v in kept if 15 <= i - 24 * d <= 19]
            if min(len(h), len(ref)) < 3:
                continue
            shift = float(np.median(h) - np.median(ref))
            nights.append(
                {
                    "date": (START + timedelta(days=d + 1)).date().isoformat(),
                    "night_bins": len(h),
                    "afternoon_bins": len(ref),
                    "shift_m": shift,
                    "delta_ppm_km": delta(shift),
                }
            )
        vals = [x["delta_ppm_km"] for x in nights]
        results[str(t)] = {"hours": len(kept), "daily": nights, "median": float(np.median(vals))}
    return {
        "doi": DOI,
        "source": URL,
        "sha256": DIGEST,
        "length_m": LENGTH,
        "one_row_ppm_km": abs(delta(1 / SCALE)),
        "inverse_near_surface_ppm_km": 2e9 / R,
        "relative_only": True,
        "thresholds": results,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("pdf", type=Path)
    opt = cli.parse_args()
    with CSV.open("x") as f:
        f.write(table(opt.pdf))
    save(ROOT / "optical.json", report())
