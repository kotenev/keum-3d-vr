"""Plot the completed four-level studies without interpreting level 4 as truth."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[2]
LABELS = {
    "surface_direct_W_m2": "Прямой поток",
    "surface_diffuse_W_m2": "Рассеянный поток",
    "O3_column_m2": "Столб O₃",
    "O1D_column_m2": "Столб O(¹D)",
    "red_6300_R": "Свечение 630 нм",
}
COLORS = ("#1b7c9e", "#e19a27", "#2a9d69", "#a84f9d", "#cf554a")
STYLES = (("-", "o"), ("-", "s"), ("-.", "^"), ("--", "D"), (":", "x"))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def build(campaign, output):
    campaign, output = Path(campaign).resolve(), Path(output).resolve()
    if not (campaign / "completion.json").is_file():
        raise ValueError("A completed campaign is required")
    if output.exists() or not output.is_relative_to(ROOT / "build"):
        raise ValueError("Choose a new output directory inside build/")
    inputs = {case: campaign / (case + "-height-convergence.json") for case in ("clear", "overcast")}
    reports = {case: json.loads(path.read_bytes()) for case, path in inputs.items()}
    output.mkdir(parents=True)
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 11,
                         "axes.spines.top": False, "axes.spines.right": False,
                         "svg.hashsalt": "keum-atmosphere-limits-v1"})
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 6), sharex=True)
    rows = []
    for ax, (case, report) in zip(axes, reports.items()):
        levels = report["selected_levels"]
        refinements = [row["vertical_refinement"] for row in levels]
        if refinements != [1, 2, 3, 4]:
            raise ValueError("This figure represents the declared 1/2/3/4 sequence")
        for (metric, label), color, (linestyle, marker) in zip(LABELS.items(), COLORS, STYLES):
            values = [row["metrics"][metric] for row in levels]
            reference = values[-1]
            relative = [None if reference == 0 else 100*(value-reference)/abs(reference) for value in values]
            if reference != 0:
                ax.plot(refinements, relative, marker=marker, linestyle=linestyle,
                        markersize=6, markerfacecolor="white", linewidth=2, color=color, label=label)
            for refinement, value, difference in zip(refinements, values, relative):
                rows.append({"case": case, "metric": metric, "vertical_refinement": refinement,
                             "value": value, "units": report["metric_results"][metric]["units"],
                             "difference_relative_to_computed_level_4_percent": difference})
        ax.axhline(0, color="#7b8490", linewidth=.8)
        ax.axvspan(1.94, 2.06, color="#60758b", alpha=.12)
        ax.set_xticks(refinements)
        ax.set_xlabel("Уровень высотного уточнения")
        ax.set_ylabel("Отличие от вычисленного уровня 4, %")
        ax.set_title("Ясный сценарий" if case == "clear" else "Облачный сценарий", loc="left", weight="bold")
        ax.grid(axis="y", alpha=.2)
    fig.suptitle("Как меняется результат при уточнении высотной сетки", x=.07, ha="left", fontsize=17, weight="bold")
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", bbox_to_anchor=(.51, .08), ncol=3, frameon=False)
    fig.text(.07, .045, "Галерея использует уровень 2 (серая полоса). Уровень 4 — вычисленная точка сравнения, не точное решение.", fontsize=10)
    fig.text(.07, .015, "Столб O(¹D) и линия 630 нм пропорциональны в этой модели; их нормированные кривые совпадают.", fontsize=10)
    fig.subplots_adjust(left=.075, right=.985, bottom=.26, top=.86, wspace=.28)
    fig.savefig(output / "height-refinement.png", dpi=160, facecolor="white", metadata={"Software": "KEUM atmospheric campaign"})
    fig.savefig(output / "height-refinement.svg", facecolor="white", metadata={"Date": None})
    plt.close(fig)
    with (output / "height-values.csv").open("x", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0])); writer.writeheader(); writer.writerows(rows)
    summary = {"schema": "keum.atmosphere-height-summary.v1", "cases": {},
               "normalization": "Difference from computed level 4, not a true error; gallery uses level 2",
               "observational_validation": False}
    lines = ["# Четыре уровня высотного уточнения", "",
             "![Изменение результатов относительно рассчитанного уровня 4](height-refinement.png)", "",
             "График сравнивает вычисленные значения. Нулевое отличие уровня 4 следует из нормировки и не является оценкой его ошибки.", "",
             "Условный GCI ниже относится к наиболее подробному уровню 4; галерея использует уровень 2. Порог 5% и правило согласованности порядков 25% зафиксированы заранее.", "",
             "| Сценарий | Метрика | Порядки на тройках 1/2/3 и 2/3/4 | GCI уровня 4, % | Условный критерий | Причина |",
             "|---|---|---|---:|---|---|"]
    for case, report in reports.items():
        summary["cases"][case] = {"conditional_convergence_gate_passed": report["conditional_convergence_gate_passed"],
                                  "report_sha256": report["report_sha256"], "metrics": report["metric_results"]}
        for metric, result in report["metric_results"].items():
            orders = "; ".join("—" if t["observed_order"] is None else f'{t["observed_order"]:.6g}' for t in result["triplets"])
            finest = result["finest_estimate"]
            gci = "—" if finest is None else f'{finest["gci_percent"]:.6g}'
            lines.append(f'| {case} | {LABELS[metric]} | {orders or "—"} | {gci} | {result["conditional_convergence_gate_passed"]} | `{result["reason"]}` |')
    (output / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False)+"\n")
    (output / "summary.md").write_text("\n".join(lines)+"\n")
    manifest = {"script_sha256": sha(__file__), "matplotlib_version": matplotlib.__version__,
                "inputs": {case: {"path": path.name, "sha256": sha(path)} for case, path in inputs.items()},
                "outputs": {p.name: {"sha256": sha(p), "bytes": p.stat().st_size} for p in sorted(output.iterdir())}}
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2)+"\n")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.campaign, args.output), indent=2))
