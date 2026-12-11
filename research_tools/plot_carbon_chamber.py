"""Render the coupled chamber's measured sensitivities without validation claims."""
import argparse
import csv
import gzip
import hashlib
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def render(directory):
    directory = Path(directory)
    root = directory / "campaign"
    report_bytes = (root / "report.json").read_bytes()
    report = json.loads(report_bytes)
    read = lambda name: json.loads(gzip.decompress((root / (name + ".json.gz")).read_bytes()))
    fine, dark, vertical = read("time_dt2p5"), read("dark"), read("vertical_eight")
    output = directory / "figures"
    output.mkdir(exist_ok=True)
    fig, axes = plt.subplots(2, 2, figsize=(11, 8), layout="constrained")
    steps = [20., 10., 5., 2.5]
    rows = []
    for gas in ("O3", "HCHO", "CO"):
        reference = report["cases"]["time_dt2p5"]["final_columns_m2"][gas]
        differences = []
        for dt in steps:
            name = "time_dt" + str(dt).replace(".", "p")
            column = report["cases"][name]["final_columns_m2"][gas]
            change = 100 * (column - reference) / reference
            differences.append(change)
            rows.append(["step", gas, dt, column, change])
        axes[0, 0].plot(steps, differences, "o-", label=gas)
    axes[0, 0].set(xlabel="Macro step, s", ylabel="Column change from dt=2.5 s, %", title="Measured time-step sensitivity")
    axes[0, 0].invert_xaxis()
    axes[0, 0].legend()
    for name, run in (("Illuminated", fine), ("Dark control", dark)):
        t = [row["time_s"] for row in run["history"]]
        tau = [row["radiation"]["maximum_HCHO_vertical_optical_depth"] for row in run["history"]]
        axes[0, 1].plot(t, tau, label=name)
    axes[0, 1].set(xlabel="Time, s", ylabel="Maximum HCHO optical depth", title="Composition feeds back on absorption")
    axes[0, 1].legend()
    for label, run, field in (("Initial, 4 cells", fine, "initial_concentrations_m3"),
                              ("Final, 4 cells", fine, "concentrations_m3"),
                              ("Final, 8 cells", vertical, "concentrations_m3")):
        edges = np.asarray(run["grid"]["z_edges_m"])
        axes[1, 0].plot(np.asarray(run[field]["HCHO"]) / 1e20, (edges[:-1] + edges[1:]) / 2, "o-", label=label)
    axes[1, 0].set(xlabel="HCHO concentration / 10²⁰ m⁻³", ylabel="Height in synthetic column, m", title="Coupled chemistry and diffusion")
    axes[1, 0].legend(fontsize=8)
    t = [row["time_s"] for row in fine["history"]]
    axes[1, 1].plot(t, [row["radiation"]["surface_direct_W_m2"] for row in fine["history"]], label="Direct")
    axes[1, 1].plot(t, [row["radiation"]["surface_diffuse_W_m2"] for row in fine["history"]], label="Diffuse")
    axes[1, 1].set(xlabel="Time, s", ylabel="Bottom irradiance, W/m²", title="Radiative solution re-evaluated in time")
    axes[1, 1].legend()
    for ax in axes.ravel():
        ax.grid(True, alpha=.2)
    fig.suptitle("KEUM: 298 K / 1 bar synthetic carbon chamber\n31 species · 89 reactions · 19 photolysis channels · no observational validation", fontsize=12)
    for suffix in ("png", "svg"):
        fig.savefig(output / ("carbon-coupling." + suffix), dpi=180)
    plt.close(fig)
    with (output / "time-sensitivity.csv").open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["control", "species", "dt_s", "column_m2", "change_from_finest_percent"])
        writer.writerows(rows)
    receipt = {"input_report_sha256": hashlib.sha256(report_bytes).hexdigest(),
               "plot_source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
               "files_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                  for p in sorted(output.iterdir()) if p.suffix in {".png", ".svg", ".csv"}}}
    (output / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", required=True, type=Path)
    print(json.dumps(render(parser.parse_args().directory), indent=2))
