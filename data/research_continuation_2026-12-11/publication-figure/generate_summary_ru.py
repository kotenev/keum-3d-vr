"""Create a Russian presentation figure from completed, immutable evidence.

This module imports no atmospheric solver. The canonical CSV supplies the exact
plotted values; the final summary and its bound reports are independently checked
before drawing. The original scientific figure and evidence remain unchanged.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[3]
OUTPUT = Path(__file__).resolve().parent
SUMMARY = ROOT / "data/research_continuation_2026-12-11/final-numerical-summary.json"
TABLE = ROOT / "data/ozone_continuous_profile_2026-12-11/figures/ozone-continuation.csv"
NAME = "ozone-convergence-summary-ru"
ASSET = ROOT / "mkdocs/assets" / (NAME + ".png")
PROTECTED = [
    ROOT / "research_tools/plot_ozone_continuation.py",
    ROOT / "mkdocs/assets/ozone-continuation.png",
    *[TABLE.parent / name for name in (
        "ozone-continuation.png", "ozone-continuation.svg",
        "ozone-continuation.csv", "receipt.json")],
]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def relative(path):
    return Path(path).relative_to(ROOT).as_posix()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def label(value):
    """Four significant digits for small values; Russian decimal separator."""
    if value >= .01:
        return f"{value:.3f}".replace(".", ",")
    power = math.floor(math.log10(value))
    mantissa = f"{value / 10**power:.3f}".replace(".", "{,}")
    return rf"${mantissa}\cdot10^{{{power}}}$"


def main():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import FuncFormatter, LogLocator, NullLocator

    inputs_before = {relative(path): sha(path) for path in [SUMMARY, TABLE]}
    protected_before = {relative(path): sha(path) for path in PROTECTED}
    summary = json.loads(SUMMARY.read_bytes())
    require(summary["completed_tasks"] == 7, "The seven-task campaign is incomplete")
    require(summary["column"]["conditional_convergence_gate_passed"] is False,
            "Update the presentation wording if the scalar result changes")
    for key in ("observational_validation", "rigorous_error_bound",
                "full_multidimensional_convergence_established"):
        require(summary[key] is False, "The presentation scope differs from the evidence")
    for name, digest in summary["canonical_reports_sha256"].items():
        require(sha(ROOT / name) == digest, "A summary-bound canonical report changed")

    with TABLE.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    indexed = {(r["panel"], r["metric"], r["refinements"]): r for r in rows}
    require(len(indexed) == len(rows), "Duplicate canonical CSV keys")
    expected = {}
    columns = summary["column"]["values_m2"]
    pairs = ("4/8", "8/16", "16/32")
    triples = ("4/8/16", "8/16/32")
    mappings = (("scalar_column", "column"), ("fixed76", "fixed76"),
                ("union", "continuous_profile"))
    for i, pair in enumerate(pairs):
        expected[("relative_difference", "scalar_column", pair)] = (
            100 * abs(columns[i] - columns[i + 1]) / columns[i + 1])
        for metric, section in mappings[1:]:
            expected[("relative_difference", metric, pair)] = (
                100 * summary[section]["relative_L1"][i])
    for metric, section in mappings:
        for i, triple in enumerate(triples):
            expected[("observed_order", metric, triple)] = summary[section]["observed_orders"][i]
    for kind in ("time-control", "ode-control"):
        control = summary["sensitivity_controls"][kind]
        require(control["per_grid_full_shifts_have_acceptance_threshold"] is False,
                "An unregistered threshold was applied to full profile shifts")
        for level in ("16", "32"):
            expected[("full_control_shift", kind, level)] = (
                100 * control["per_grid_full_shifts_relative_to_column"][level])

    maximum_relative_discrepancy = 0.
    for key, value in expected.items():
        actual = float(indexed[key]["value"])
        require(math.isfinite(actual) and actual > 0, "Invalid plotted value")
        # A few summary values have one-ulp CSV decimal-roundtrip differences.
        discrepancy = abs(actual - value) / max(abs(actual), abs(value))
        maximum_relative_discrepancy = max(maximum_relative_discrepancy, discrepancy)
        require(math.isclose(actual, value, rel_tol=5e-14, abs_tol=0),
                "Summary and canonical CSV disagree: " + str(key))

    def values(panel, metric, refinements):
        return [float(indexed[(panel, metric, refinement)]["value"])
                for refinement in refinements]

    plt.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": 11,
        "axes.labelcolor": "#293748", "text.color": "#192B40",
        "xtick.color": "#45546A", "ytick.color": "#45546A",
        "axes.edgecolor": "#C6CED7", "axes.spines.top": False,
        "axes.spines.right": False, "svg.hashsalt": "keum-presentation-summary-ru-v1",
        "figure.facecolor": "white", "axes.facecolor": "white",
    })
    fig, axes = plt.subplots(1, 3, figsize=(19.8, 8.0))
    fig.subplots_adjust(left=.055, right=.985, bottom=.30, top=.72, wspace=.37)
    colors = {"scalar_column": "#526271", "fixed76": "#157E78", "union": "#CB6B25"}
    names = {"scalar_column": "Столб O₃", "fixed76": "Проекция на 76 ячеек (L₁)",
             "union": "Полный профиль (L₁)"}
    norm_handles = []
    for metric in colors:
        series = values("relative_difference", metric, pairs)
        line, = axes[0].plot(range(3), series, marker="o", markersize=6.5,
                             linewidth=2.1, color=colors[metric], label=names[metric])
        norm_handles.append(line)
        for x, value in enumerate(series):
            offset = -9 if metric == "scalar_column" else 11
            axes[0].annotate(label(value), (x, value), xytext=(0, offset),
                             textcoords="offset points", ha="center",
                             va="top" if offset < 0 else "bottom", fontsize=9.8,
                             color=colors[metric])
    axes[0].set_yscale("log")
    axes[0].set_ylim(1e-6, 12)
    axes[0].set_xlim(-.19, 2.19)
    axes[0].set_xticks(range(3), ["76 → 152", "152 → 304", "304 → 608"])
    axes[0].set_xlabel("Соседние сетки, число слоёв", labelpad=11)
    axes[0].set_ylabel("Разность / столб тонкой сетки, %", labelpad=10)
    axes[0].set_title("1  Разности соседних сеток", loc="left", pad=20, weight="bold", fontsize=13.4)

    for index, metric in enumerate(colors):
        series = values("observed_order", metric, triples)
        bars = axes[1].bar([x + (index - 1) * .23 for x in range(2)], series,
                           width=.20, color=colors[metric], zorder=3)
        axes[1].bar_label(bars, labels=[f"{v:.3f}".replace(".", ",") for v in series],
                          padding=6, fontsize=10.4, color=colors[metric])
    axes[1].set_ylim(0, 3.28)
    axes[1].yaxis.set_major_formatter(FuncFormatter(lambda value, _: f"{value:.1f}".replace(".", ",")))
    axes[1].set_xlim(-.55, 1.55)
    axes[1].set_xticks(range(2), ["76 / 152 / 304", "152 / 304 / 608"])
    axes[1].set_xlabel("Тройки сеток, число слоёв", labelpad=11)
    axes[1].set_ylabel("Наблюдаемый порядок p", labelpad=10)
    axes[1].set_title("2  Наблюдаемые порядки", loc="left", pad=20, weight="bold", fontsize=13.4)

    control_handles = []
    for kind, name, color, marker, offset in (
            ("time-control", "Шаг связи 2,5 → 1,25 с", "#315DA8", "o", 13),
            ("ode-control", "Допуск ОДУ 10⁻⁸ → 10⁻⁹", "#7944A2", "s", -11)):
        series = values("full_control_shift", kind, ("16", "32"))
        line, = axes[2].plot(range(2), series, color=color, marker=marker,
                             markersize=7, linewidth=2.1, label=name)
        control_handles.append(line)
        for x, value in enumerate(series):
            axes[2].annotate(label(value), (x, value), xytext=(0, offset),
                             textcoords="offset points", ha="center",
                             va="bottom" if offset > 0 else "top", fontsize=10.7,
                             color=color)
    axes[2].set_yscale("log")
    axes[2].set_ylim(2e-10, 1.5e-4)
    axes[2].set_xlim(-.23, 1.23)
    axes[2].set_xticks(range(2), ["304", "608"])
    axes[2].set_xlabel("Число слоёв", labelpad=11)
    axes[2].set_ylabel("Сдвиг профиля / номинальный столб, %", labelpad=10)
    axes[2].set_title("3  Полные сдвиги профиля", loc="left", pad=20, weight="bold", fontsize=13.4)

    for ax in axes:
        ax.grid(axis="y", color="#DCE2E9", linewidth=.8, alpha=.9)
        ax.set_axisbelow(True)
        ax.tick_params(axis="both", length=3.5, labelsize=10.4)
    for ax in (axes[0], axes[2]):
        ax.yaxis.set_major_locator(LogLocator(base=10, numticks=9))
        ax.yaxis.set_minor_locator(NullLocator())

    fig.text(.055, .965, "KEUM · Численная сходимость озона", ha="left", va="top",
             fontsize=25, weight="bold")
    fig.text(.055, .913,
             "7/7 расчётов  •  76–608 слоёв  •  Критерий сходимости столба: НЕ ПРОЙДЕН",
             ha="left", va="top", fontsize=14, color="#A43438", weight="bold")
    fig.text(.055, .871,
             "Внешняя атмосферная колонка · 20 секунд модельного времени · Пороги исходного плана сохранены",
             ha="left", va="top", fontsize=11.6, color="#536177")
    fig.legend(handles=norm_handles, loc="upper left", bbox_to_anchor=(.049, .833),
               ncol=3, frameon=False, fontsize=10.6, handlelength=2.1, columnspacing=1.8)
    fig.legend(handles=control_handles, loc="upper left", bbox_to_anchor=(.731, .840),
               ncol=1, frameon=False, fontsize=10.4, handlelength=2.1, labelspacing=.65)
    fig.text(.735, .217,
             "Полные сдвиги — описательная диагностика.\nОтдельный порог приемки для них не задан.",
             ha="left", va="top", fontsize=10.2, color="#536177")
    fig.add_artist(plt.Line2D([.055, .985], [.169, .169], transform=fig.transFigure,
                             color="#DCE2E9", linewidth=1))
    fig.text(.055, .141,
             "Столб: критерий не выполнен из-за несогласованных порядков (2,825 → 1,182).",
             ha="left", va="top", fontsize=11.8, color="#A43438", weight="bold")
    fig.text(.055, .101,
             "Полный профиль: согласованный первый порядок относится к сохранённым кусочно-постоянным профилям.",
             ha="left", va="top", fontsize=11.5, color="#45546A")
    fig.text(.055, .063,
             "Он не устанавливает наблюдательную точность, строгую границу ошибки или полную многомерную сходимость.",
             ha="left", va="top", fontsize=11.5, color="#45546A")

    for suffix in ("png", "svg"):
        metadata = {"Date": None, "Creator": "KEUM presentation artifact"} if suffix == "svg" else {
            "Software": "KEUM presentation artifact"}
        fig.savefig(OUTPUT / (NAME + "." + suffix), dpi=180, metadata=metadata)
    plt.close(fig)
    shutil.copyfile(OUTPUT / (NAME + ".png"), ASSET)
    require(inputs_before == {relative(path): sha(path) for path in [SUMMARY, TABLE]},
            "A presentation input changed during rendering")
    require(protected_before == {relative(path): sha(path) for path in PROTECTED},
            "Original scientific evidence changed during rendering")
    outputs = [OUTPUT / (NAME + ".png"), OUTPUT / (NAME + ".svg"), ASSET]
    manifest = {
        "schema": "keum.ozone-convergence-summary-presentation.v1",
        "presentation_only": True,
        "original_scientific_evidence_modified": False,
        "solver_calls": 0,
        "language": "ru",
        "input_files_sha256": inputs_before,
        "generator": relative(Path(__file__)),
        "generator_sha256": sha(Path(__file__)),
        "files_sha256": {relative(path): sha(path) for path in outputs},
        "protected_original_files_sha256": protected_before,
        "canonical_reports_sha256": summary["canonical_reports_sha256"],
        "plotted_csv_rows": [indexed[key] for key in expected],
        "plot_values_taken_exactly_from_canonical_csv": True,
        "summary_crosscheck_relative_tolerance": 5e-14,
        "maximum_summary_csv_relative_discrepancy": maximum_relative_discrepancy,
        "labels_are_rounded_for_display": True,
        "column_conditional_convergence_gate_passed": False,
        "per_grid_full_shifts_have_acceptance_threshold": False,
        "observational_validation": False,
        "rigorous_error_bound": False,
        "full_multidimensional_convergence_established": False,
        "matplotlib_version": matplotlib.__version__,
        "scope": "Presentation of completed canonical diagnostics; no new scientific acceptance criteria.",
    }
    (OUTPUT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False,
        indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"created": [relative(path) for path in outputs],
        "plotted_rows": len(expected), "presentation_only": True, "solver_calls": 0,
        "maximum_summary_csv_relative_discrepancy": maximum_relative_discrepancy}, ensure_ascii=False))


if __name__ == "__main__":
    main()
