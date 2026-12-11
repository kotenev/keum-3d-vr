"""Render or audit the completed NOAA coordinate comparison without new physics."""
from __future__ import annotations

import argparse
import csv
import io
import json
from pathlib import Path

from . import atmosphere_ozonesonde_coordinates as coordinate


def rows_from_report(report):
    rows = []
    for profile in report["profiles"]:
        old = profile["comparisons"][coordinate.MODES[2]]["final"]
        new = profile["comparisons"][coordinate.MODES[0]]["final"]
        alternative = profile["comparisons"][coordinate.MODES[1]]["final"]
        column = new["geometric_partial_columns"]
        rows.append({"date": profile["launch_time_utc"][:10], "used_bins": new["used_bins"],
            "maximum_boundary_shift_m": new["maximum_boundary_coordinate_shift_m"],
            "old_profile_L1_percent": 100 * old["profile_metrics_in_reported_height"]["normalized_L1_difference"],
            "mapped_profile_L1_percent": 100 * new["profile_metrics_in_reported_height"]["normalized_L1_difference"],
            "absolute_standard_profile_L1_percent": 100 * alternative["profile_metrics_in_reported_height"]["normalized_L1_difference"],
            "observed_geometric_partial_DU_reconstruction": column["observed_constant_bin_reconstruction_DU"],
            "model_geometric_partial_DU": column["model_exact_piecewise_constant_DU"],
            "geometric_column_bias_percent": 100 * column["normalized_bias_vs_reconstruction"],
            "conditional_column_bound_width_percent": 100 * column["bound_width_relative_to_reconstruction"]})
    return rows


def csv_bytes(report):
    rows = rows_from_report(report)
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader(); writer.writerows(rows)
    return stream.getvalue().encode()


def render(directory):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    directory = Path(directory)
    coordinate.verify(directory)
    report = json.loads((directory / "report.json").read_bytes())
    rows = rows_from_report(report)
    plt.rcParams["svg.hashsalt"] = "keum-ozonesonde-coordinate-v2"
    fig, axes = plt.subplots(1, 2, figsize=(11.5, 5.2), gridspec_kw={"width_ratios": [1, 1.45]})
    mapping = coordinate.HeightMapping(report["profiles"][0]["native_metadata"]["launch_m"])
    h = np.linspace(1750, 31750, 180)
    axes[0].plot([mapping.geometric(float(v)) - v for v in h], h / 1000, color="#1267a3", lw=2)
    axes[0].set(xlabel="Geometric minus reported height (m)", ylabel="Reported geopotential coordinate (km)",
                title="Explicit height correction")
    axes[0].grid(alpha=.25)
    indices = np.arange(len(rows)); width = .35
    old = [row["old_profile_L1_percent"] for row in rows]
    new = [row["mapped_profile_L1_percent"] for row in rows]
    axes[1].bar(indices - width / 2, old, width, color="#a8b4c0", label="Original height proxy")
    bars = axes[1].bar(indices + width / 2, new, width, color="#c85b13", label="Mapped bin operator")
    axes[1].bar_label(bars, labels=[f"{v:.2f}%" for v in new], padding=3, fontsize=9)
    axes[1].set_xticks(indices, [row["date"] for row in rows], rotation=12)
    axes[1].set(ylabel="Normalized profile L1 difference (%)", title="Measured profile mismatch remains", ylim=(0, 94))
    axes[1].legend(loc="upper left", fontsize=9)
    axes[1].grid(axis="y", alpha=.22)
    axes[1].set_axisbelow(True)
    fig.suptitle("NOAA ozone: a declared coordinate operator", fontsize=17, weight="bold", y=.99)
    fig.text(.5, .925, "Same four Boulder soundings · same archived AFGL experiment · no parameter fitting", ha="center", fontsize=10)
    fig.text(.5, .025, "Launch-anchored standard-atmosphere gravity; local geodetic datum and actual sampling response remain unverified.\nCoordinate consistency does not establish atmospheric or Earth-geometry validation.", ha="center", fontsize=9)
    fig.tight_layout(rect=(0, .10, 1, .9))
    target = directory / "figures"
    if target.exists() and any(target.iterdir()):
        raise ValueError("Preserve previous coordinate figures; output directory must be empty")
    target.mkdir(exist_ok=True)
    for suffix in ("png", "svg"):
        metadata = {"Date": None, "Creator": "KEUM"} if suffix == "svg" else {"Software": "KEUM"}
        fig.savefig(target / ("ozone-coordinate-operator." + suffix), dpi=170, bbox_inches="tight", metadata=metadata)
    plt.close(fig)
    coordinate.write_new(target / "coordinate-comparison.csv", csv_bytes(report))
    coordinate.write_new(target / "receipt.json", {
        "input_report_sha256": coordinate.sha((directory / "report.json").read_bytes()),
        "plot_source_sha256": coordinate.sha(Path(__file__).read_bytes()),
        "files_sha256": {p.name: coordinate.sha(p.read_bytes()) for p in sorted(target.iterdir()) if p.is_file()}})
    return {"figures_created": 2, "new_atmospheric_solver_calls": 0, "new_observation_downloads": 0}


def verify(directory):
    directory = Path(directory)
    report = json.loads((directory / "report.json").read_bytes())
    target = directory / "figures"
    receipt = json.loads((target / "receipt.json").read_bytes())
    if (receipt["input_report_sha256"] != coordinate.sha((directory / "report.json").read_bytes()) or
            receipt["plot_source_sha256"] != coordinate.sha(Path(__file__).read_bytes()) or
            set(receipt["files_sha256"]) != {"ozone-coordinate-operator.png", "ozone-coordinate-operator.svg", "coordinate-comparison.csv"}):
        raise ValueError("Coordinate figure source or inventory differs")
    for name, digest in receipt["files_sha256"].items():
        if (target / name).is_symlink() or coordinate.sha((target / name).read_bytes()) != digest:
            raise ValueError("Coordinate figure bytes changed")
    if (target / "coordinate-comparison.csv").read_bytes() != csv_bytes(report):
        raise ValueError("Coordinate figure table differs from the completed report")
    return {"verified": True, "figure_links_checked": 3, "new_atmospheric_solver_calls": 0, "new_observation_downloads": 0}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("render", "verify"))
    parser.add_argument("--directory", required=True, type=Path)
    args = parser.parse_args(argv)
    print(json.dumps(globals()[args.command](args.directory), indent=2))


if __name__ == "__main__":
    main()
