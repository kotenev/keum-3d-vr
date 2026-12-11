"""Plot the retained continuum errors, including the failed coarse grid."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


def render(directory):
    directory = Path(directory)
    raw = (directory / "extended/report.json").read_bytes()
    report = json.loads(raw)
    output = directory / "figures"
    output.mkdir(exist_ok=True)
    groups = [
        ("Stratified diffusion", "stratified_diffusion_joint_h_dt_path", [16, 32, 64, 128], "Cells; dt = T/N²"),
        ("Heterogeneous diffusion", "heterogeneous_diffusion_time", [4, 8, 16, 32], "Time steps; fixed irregular grid"),
        ("3D periodic advection", "three_dimensional_advection", [16, 32, 64, 128, 256], "Nx; Ny = Nx/2, Nz = Nx/4"),
    ]
    fig, axes = plt.subplots(1, 3, figsize=(13, 4), layout="constrained")
    rows = []
    for ax, (title, key, levels, label) in zip(axes, groups):
        errors = report["error_series"][key]
        ax.loglog(levels, errors, "o-", color="#1c6393", base=2)
        ax.set_title(title)
        ax.set_xlabel(label)
        ax.set_ylabel("Relative RMS error")
        ax.set_xticks(levels, [str(v) for v in levels])
        ax.grid(True, alpha=.2, which="both")
        for i, (level, error) in enumerate(zip(levels, errors)):
            rows.append([key, level, format(error, ".17g"), "" if i == 0 else format(report["observed_orders"][key][i - 1], ".17g")])
    axes[2].plot([16], [report["error_series"]["three_dimensional_advection"][0]], "s", color="#b33a25", markersize=8)
    axes[2].text(.03, .04, "Coarse 16→32 order: 0.705\nRetained failure; resolved window: 32–256", transform=axes[2].transAxes, fontsize=8, color="#9e2d1f")
    fig.suptitle("KEUM: analytic and independent-algorithm component checks\nNo atmospheric, observational or radiative-transfer validation implied", fontsize=12)
    for suffix in ("png", "svg"):
        fig.savefig(output / ("transport-convergence." + suffix), dpi=180)
    plt.close(fig)
    with (output / "transport-convergence.csv").open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["series", "level", "relative_rms_error", "order_from_previous_level"])
        writer.writerows(rows)
    receipt = {"input_report_sha256": hashlib.sha256(raw).hexdigest(),
               "plot_source_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
               "files_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(output.iterdir()) if p.suffix in {"png", ".png", ".svg", ".csv"}}}
    (output / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", required=True, type=Path)
    print(json.dumps(render(parser.parse_args().directory), indent=2))
