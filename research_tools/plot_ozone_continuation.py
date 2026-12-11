"""Render linked ozone convergence reports; never import or call a solver.

The chart preserves scalar, fixed76 and union-profile diagnostics separately.
Full time/ODE profile shifts retain the common component which can cancel in
the difference-of-differences control. These shifts receive no new threshold.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FIXED = ROOT / "data/ozone_resolved_fixed_grid_audit_2026-12-11"
LEVELS = [4, 8, 16, 32]
SCHEMA = "keum.ozone-continuation-figures.v1"
OUTPUTS = {"ozone-continuation.png", "ozone-continuation.svg", "ozone-continuation.csv"}
FIELDS = ("panel", "metric", "refinements", "vertical_cells", "value", "units", "status")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return sha(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                          allow_nan=False).encode())


def number(value, *, nonnegative=True):
    require(isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
            and (not nonnegative or value >= 0), "Nonfinite or invalid chart value")
    return float(value)


def table_rows(continuous, fixed, scalar):
    """Prepare every plotted value, preserving unidentified orders as empty cells."""
    require(continuous["height_refinements"] == LEVELS and
            continuous["vertical_layers"] == [19 * level for level in LEVELS] and
            fixed["fixed_common_grid_cells"] == 76, "Incompatible refinement sequence")
    scalar_analysis = scalar["height_analysis"]["O3_column_m2"]
    require(scalar_analysis["refinements"] == LEVELS and len(scalar_analysis["values"]) == 4,
            "Scalar report does not describe the same four grids")
    columns = [number(value) for value in scalar_analysis["values"]]
    require(all(value > 0 for value in columns), "A positive nominal column is required")
    analyses = {"fixed76": fixed["fixed_common_grid_profile_analysis"],
                "union": continuous["continuous_profile_analysis"]}
    pairs = list(zip(LEVELS, LEVELS[1:]))
    for analysis in analyses.values():
        require([row["refinements"] for row in analysis["pairs"]] == [list(pair) for pair in pairs],
                "Pair labels or ordering differ between reports")
    rows = []

    def add(panel, metric, refinements, value, units, status):
        rows.append(dict(zip(FIELDS, (panel, metric, "/".join(map(str, refinements)),
            "/".join(str(19 * level) for level in refinements), value, units, status))))

    for index, pair in enumerate(pairs):
        add("relative_difference", "scalar_column", pair,
            100 * abs(columns[index] - columns[index + 1]) / columns[index + 1], "percent",
            "descriptive_absolute_column_difference")
        for name, analysis in analyses.items():
            add("relative_difference", name, pair,
                100 * number(analysis["pairs"][index]["relative_L1"]), "percent", "descriptive_L1")

    scalar_orders = {}
    for item in scalar_analysis["triplets"]:
        labels = tuple(item["refinements"])
        require(labels in ((4, 8, 16), (8, 16, 32)) and labels not in scalar_orders,
                "Invalid or repeated scalar triplet")
        scalar_orders[labels] = item["observed_order"]
    for index, triplet in enumerate(((4, 8, 16), (8, 16, 32))):
        available = {"scalar_column": scalar_orders.get(triplet)}
        for name, analysis in analyses.items():
            require(len(analysis["observed_orders"]) in (0, 2), "Incomplete profile order sequence")
            available[name] = analysis["observed_orders"][index] if analysis["observed_orders"] else None
        for name, value in available.items():
            add("observed_order", name, triplet,
                None if value is None else number(value, nonnegative=False), "dimensionless",
                "not_identified" if value is None else "conditional_observed_order")

    for kind in ("time-control", "ode-control"):
        control = continuous["sensitivity_controls"][kind]
        require(set(control["per_grid_full_profile_sensitivity"]) == {"16", "32"},
                "A full control profile shift is missing")
        for level in (16, 32):
            item = control["per_grid_full_profile_sensitivity"][str(level)]
            require(item["acceptance_threshold_applied"] is False, "An unregistered full-shift threshold was applied")
            add("full_control_shift", kind, (level,),
                100 * number(item["relative_to_nominal_column"]), "percent",
                "descriptive_no_acceptance_threshold")
        interaction = control["relative_to_nominal_spatial_L1"]
        add("spatial_difference_control", kind, (16, 32),
            None if interaction is None else 100 * number(interaction), "percent",
            "passed" if control["below_declared_contamination_limit"] else "not_passed")
    return rows


def csv_bytes(rows):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode()


def load_inputs(directory, fixed_directory=DEFAULT_FIXED):
    """Verify report/plan/seal links; full raw-payload audits are separate gates."""
    directory, fixed_directory = Path(directory).resolve(), Path(fixed_directory).resolve()
    inputs = {}

    def read(path):
        path = Path(path).resolve()
        require(path.is_relative_to(ROOT.resolve()) and path.is_file(), "Missing or external chart input")
        raw = path.read_bytes()
        inputs[path.relative_to(ROOT).as_posix()] = sha(raw)
        return json.loads(raw), sha(raw)

    plan, plan_sha = read(directory / "plan.json")
    fixed_plan, fixed_plan_sha = read(fixed_directory / "plan.json")
    require(plan["campaign_path"] == fixed_plan["campaign_path"], "Audit campaigns differ")
    campaign = ROOT / plan["campaign_path"]
    physical_plan, physical_plan_sha = read(campaign / "plan.json")
    require(plan["campaign_plan_file_sha256"] == fixed_plan["campaign_plan_sha256"] == physical_plan_sha,
            "Campaign plan linkage differs")
    require(physical_plan["plan_sha256"] == canonical({k: v for k, v in physical_plan.items() if k != "plan_sha256"}),
            "Campaign canonical plan digest differs")
    continuous, _ = read(directory / "report.json")
    fixed, _ = read(fixed_directory / "report.json")
    scalar, scalar_sha = read(campaign / "report.json")
    require(continuous["schema"] == "keum.ozone-continuous-profile-audit.v1" and
            fixed["schema"] == "keum.independent-ozone-refinement-audit.v2" and
            scalar["schema"] == "keum.ozone-refinement.v2-grouped" and scalar["status"] == "completed",
            "Completed compatible reports are required")
    require(scalar["plan_sha256"] == physical_plan["plan_sha256"] and
            scalar["report_sha256"] == canonical({k: v for k, v in scalar.items() if k != "report_sha256"}),
            "Scalar report plan or canonical digest differs")
    require(continuous["campaign_report_sha256"] == fixed["campaign_report_sha256"] == scalar_sha and
            continuous["plan_file_sha256"] == plan_sha and fixed["fixed_policy_sha256"] == fixed_plan_sha,
            "Report input linkage differs")
    require(bool(continuous["input_provenance"]) and all(
        fixed["input_provenance"].get(name) == digest for name, digest in continuous["input_provenance"].items()),
        "Independent audits do not bind the same physical results")
    for location, report, key, expected_plan in (
            (directory, continuous, "implementation_file_sha256", plan_sha),
            (fixed_directory, fixed, "implementation_sha256", fixed_plan_sha)):
        implementation, implementation_sha = read(location / "implementation.json")
        require(report[key] == implementation_sha and implementation["plan_sha256"] == expected_plan,
                "Audit implementation or policy linkage differs")
        for relative, digest in implementation["sources_sha256"].items():
            for path in (ROOT / relative, location / "executed-sources" / relative):
                resolved = path.resolve()
                require(resolved.is_relative_to(ROOT.resolve()) and resolved.is_file(), "Missing sealed chart source")
                actual = sha(resolved.read_bytes())
                require(actual == digest, "Sealed audit source changed")
                inputs[resolved.relative_to(ROOT).as_posix()] = actual
    require(all(report["observational_validation"] is False for report in (continuous, fixed, scalar)),
            "This chart does not support observational-validation claims")
    return continuous, fixed, scalar, inputs


def render(directory, fixed_directory=DEFAULT_FIXED):
    continuous, fixed, scalar, inputs = load_inputs(directory, fixed_directory)
    rows = table_rows(continuous, fixed, scalar)
    output = Path(directory) / "figures"
    require(not output.is_symlink() and (not output.exists() or not any(output.iterdir())),
            "Preserve earlier figures: the output directory must be empty")
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams["svg.hashsalt"] = "keum-ozone-continuation-v1"
    fig, axes = plt.subplots(1, 3, figsize=(15.4, 5.4))
    colors = {"scalar_column": "#768493", "fixed76": "#1267a3", "union": "#c85b13"}
    labels = {"scalar_column": "Absolute column difference", "fixed76": "Fixed 76-cell L1", "union": "Union-profile L1"}
    for metric in colors:
        selected = [r for r in rows if r["panel"] == "relative_difference" and r["metric"] == metric]
        axes[0].plot(range(3), [r["value"] for r in selected], "o-", color=colors[metric], label=labels[metric])
    axes[0].set_xticks(range(3), ["76 / 152", "152 / 304", "304 / 608"])
    axes[0].set_yscale("symlog", linthresh=1e-6)
    axes[0].set(xlabel="Adjacent grids (cells)", ylabel="Difference / finer O3 column (%)", title="Column and profile differences")
    axes[0].legend(fontsize=8, loc="best")
    missing = []
    for index, metric in enumerate(colors):
        selected = [r for r in rows if r["panel"] == "observed_order" and r["metric"] == metric]
        for group, row in enumerate(selected):
            if row["value"] is None:
                missing.append(f"{metric}: {row['vertical_cells']}")
                continue
            bar = axes[1].bar(group + (index - 1) * .24, row["value"], .24, color=colors[metric],
                             label=labels[metric] if group == 0 else None)
            axes[1].bar_label(bar, labels=[f"{row['value']:.3g}"], padding=3, fontsize=8)
    axes[1].set_xticks(range(2), ["76 / 152 / 304", "152 / 304 / 608"])
    axes[1].set(xlabel="Consecutive grid triplets (cells)", ylabel="Conditional observed order", title="Order depends on the norm")
    axes[1].axhline(0, color="#9aa5b1", lw=.7)
    if missing:
        axes[1].text(.02, .98, "Not identified:\n" + "\n".join(missing), va="top", fontsize=7,
                     transform=axes[1].transAxes)
    for index, (kind, label, color) in enumerate((("time-control", "Half coupling step", "#1267a3"),
                                                ("ode-control", "Tighter chemistry tolerance", "#c85b13"))):
        selected = [r for r in rows if r["panel"] == "full_control_shift" and r["metric"] == kind]
        bars = axes[2].bar([i + (index - .5) * .35 for i in range(2)], [r["value"] for r in selected],
                           .35, color=color, label=label)
        axes[2].bar_label(bars, labels=[f"{r['value']:.2g}" for r in selected], padding=3, fontsize=8)
    axes[2].set_xticks(range(2), ["304", "608"])
    axes[2].set(xlabel="Vertical cells", ylabel="Full profile shift / nominal O3 column (%)", title="Shared control shifts remain visible")
    axes[2].ticklabel_format(axis="y", style="sci", scilimits=(-3, 3))
    axes[2].legend(fontsize=8, loc="best")
    for ax in axes:
        ax.grid(axis="y", alpha=.22)
        ax.set_axisbelow(True)
        ax.margins(y=.18)
    fig.suptitle("KEUM ozone: three complementary numerical checks", fontsize=17, weight="bold", y=.985)
    fig.text(.5, .925, "Archived exterior-column experiment · 76–608 cells · thresholds preserved · no new atmospheric solve", ha="center", fontsize=10)
    fig.text(.5, .025, "Union L1 concerns stored piecewise-constant profiles. Full control shifts have no additional acceptance threshold.\nThese diagnostics establish neither absolute physical accuracy nor observational or multidimensional convergence.", ha="center", fontsize=9)
    fig.tight_layout(rect=(0, .10, 1, .9))
    output.mkdir(exist_ok=True)
    for suffix in ("png", "svg"):
        metadata = {"Date": None, "Creator": "KEUM"} if suffix == "svg" else {"Software": "KEUM"}
        fig.savefig(output / ("ozone-continuation." + suffix), dpi=180, bbox_inches="tight", metadata=metadata)
    plt.close(fig)
    (output / "ozone-continuation.csv").write_bytes(csv_bytes(rows))
    receipt = {"schema": SCHEMA, "input_files_sha256": inputs, "plot_source_sha256": sha(Path(__file__).read_bytes()),
        "files_sha256": {name: sha((output / name).read_bytes()) for name in sorted(OUTPUTS)},
        "csv_rows": len(rows), "new_solver_calls": 0, "observational_validation": False,
        "raw_payload_reverification_performed_here": False,
        "scope": "Figure links and table values; completed physical and independent report audits remain separate gates"}
    with (output / "receipt.json").open("x") as stream:
        json.dump(receipt, stream, indent=2, allow_nan=False)
        stream.write("\n")
    return {"figures_created": 2, "csv_rows": len(rows), "new_solver_calls": 0}


def verify(directory, fixed_directory=DEFAULT_FIXED):
    continuous, fixed, scalar, inputs = load_inputs(directory, fixed_directory)
    rows = table_rows(continuous, fixed, scalar)
    output = Path(directory) / "figures"
    receipt = json.loads((output / "receipt.json").read_bytes())
    require(receipt["schema"] == SCHEMA and receipt["input_files_sha256"] == inputs and
            receipt["plot_source_sha256"] == sha(Path(__file__).read_bytes()) and
            set(receipt["files_sha256"]) == OUTPUTS and receipt["csv_rows"] == len(rows) and
            receipt["new_solver_calls"] == 0 and receipt["observational_validation"] is False,
            "Figure inputs, implementation or inventory differ")
    for name, digest in receipt["files_sha256"].items():
        require(not (output / name).is_symlink() and sha((output / name).read_bytes()) == digest,
                "Saved figure or table bytes changed")
    require((output / "ozone-continuation.csv").read_bytes() == csv_bytes(rows), "Figure table differs from reports")
    return {"verified": True, "outputs_checked": 3, "csv_rows": len(rows), "new_solver_calls": 0}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("render", "verify"))
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--fixed-directory", default=DEFAULT_FIXED, type=Path)
    args = parser.parse_args(argv)
    print(json.dumps(globals()[args.command](args.directory, args.fixed_directory), indent=2))


if __name__ == "__main__":
    main()
