"""Generate VNA targets and compare calibrated complex measurements at the two radial ports."""
import argparse
import csv
from pathlib import Path
import numpy as np
from . import ROOT, read, save

HEADER = ["frequency_Hz", "graded_S11_real", "graded_S11_imag", "graded_S21_real", "graded_S21_imag",
          "flat_S11_real", "flat_S11_imag", "flat_S21_real", "flat_S21_imag"]


def targets(folder):
    waves = read("waves.json", folder)
    table = []
    for a, b in zip(waves["frequency"][::2], waves["frequency"][1::2], strict=True):
        row = [a["parameters"]["frequency"]]
        for case in (a, b):
            for i in range(2):
                # Convert e^-iwt field calculation to the e^+iwt network convention.
                row.extend([case["S_real"][i][0], -case["S_imag"][i][0]])
        table.append(row)
    return np.array(table)


def compare(reference, measured):
    if (measured.shape != reference.shape or not np.isfinite(measured).all()
            or not np.array_equal(measured[:, 0], reference[:, 0])):
        raise ValueError("Check frequency grid, order, finite values and both specimens")
    def reduce(table):
        z = table[:, 1::2]+1j*table[:, 2::2]
        t = z[:, 1::2]
        if np.min(abs(t)) < 1.e-6:
            raise ValueError("Transmission phase not resolved")
        phase = np.unwrap(np.angle(t), axis=0)
        delay = -np.gradient(phase, 2*np.pi*table[:, 0], axis=0)*1.e12
        return z, delay
    model, base = reduce(reference)
    z, delay = reduce(measured)
    return dict(rms_complex=np.sqrt(np.mean(abs(z-model)**2, axis=0)).tolist(),
                centre_delay_ps=delay[len(delay)//2].tolist(),
                differential_delay_rms_ps=float(np.sqrt(np.mean(np.diff(delay-base, axis=1)**2))),
                peak_power_sum=float((abs(z[:, 0::2])**2+abs(z[:, 1::2])**2).max()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=ROOT/"bench")
    parser.add_argument("--measured", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    model = targets(args.folder)
    if args.measured:
        if not args.output:
            parser.error("--output is required for measurement comparisons")
        with args.measured.open() as f:
            reader = csv.reader(f)
            if next(reader) != HEADER:
                raise ValueError("Check column names")
            save(args.output, compare(model, np.array(list(reader), float)))
    else:
        with (args.folder/"predicted_vna.csv").open("x", newline="") as out:
            writer = csv.writer(out)
            writer.writerow(HEADER)
            writer.writerows(model)
