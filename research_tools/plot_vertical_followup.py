"""Plot the preserved vertical diagnosis without running the atmospheric solver."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from labs.concave.advanced import photodata
from labs.concave.advanced.settings import Experiment
from .atmosphere_vertical_followup import canonical

ROOT = Path(__file__).resolve().parents[1]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(directory):
    directory = Path(directory).resolve()
    report_path = directory / "report.json"
    plan_path = directory / "plan.json"
    old_path = ROOT / "data/atmosphere_v22_2026-12-09/height-study/convergence.json"
    report = json.loads(report_path.read_bytes())
    verification_path = directory / "verification-reanalysis.json"
    verified = json.loads(verification_path.read_bytes())
    plan = json.loads(plan_path.read_bytes())
    old = json.loads(old_path.read_bytes())
    if (report["plan_sha256"] != plan["plan_sha256"]
            or not verified["verification_passed"]
            or verified["execution_plan_sha256"] != report["plan_sha256"]
            or verified["original_report_sha256"] != sha(report_path)
            or verified["input_files_sha256"]["followup/plan.json"] != sha(plan_path)
            or verified["input_files_sha256"]["historical/convergence.json"] != sha(old_path)
            or canonical({k: v for k, v in verified.items() if k != "verification_sha256"})
                != verified["verification_sha256"]):
        raise ValueError("An intact audit of this exact report and plan is required")
    levels = plan["policy"]["height_levels"]
    if [row["vertical_refinement"] for row in old["selected_levels"]] != levels:
        raise ValueError("Historical and new refinement levels disagree")
    rows = []
    for level in levels:
        config = Experiment.from_dict(plan["tasks"][f"conservative_r{level}"])
        edges, _ = config.grids()
        reference = photodata.reference_atmosphere(edges, vertical_profile_policy="legacy_midpoint")
        legacy_initial = float(np.dot(reference["concentrations_m3"]["O3"], np.diff(edges)))
        new = report["summaries"][f"conservative_r{level}"]
        index = levels.index(level)
        rows.append({
            "refinement": level, "layers": new["layers"],
            "legacy_initial_O3_m2": legacy_initial,
            "conservative_initial_O3_m2": new["initial_species_columns_m2"]["O3"],
            "legacy_final_diffuse_W_m2": old["metric_results"]["surface_diffuse_W_m2"]["values"][index],
            "conservative_final_diffuse_W_m2": new["metrics"]["surface_diffuse_W_m2"],
            "legacy_final_O3_m2": old["metric_results"]["O3_column_m2"]["values"][index],
            "conservative_final_O3_m2": new["metrics"]["O3_column_m2"],
        })
    output = directory / "figures"
    output.mkdir(parents=True, exist_ok=True)
    csv_path = output / "vertical-comparison.csv"
    with csv_path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 11,
                         "axes.spines.top": False, "axes.spines.right": False,
                         "svg.hashsalt": "keum-vertical-followup-20261209"})
    fig, axes = plt.subplots(1, 2, figsize=(13.6, 5.1))
    fig.patch.set_facecolor("#f6f8fc")
    for ax in axes:
        ax.set_facecolor("#ffffff")
        ax.grid(axis="y", color="#e0e5ef", linewidth=.8)
        ax.set_xscale("log", base=2)
        ax.set_xticks(levels, [str(row["layers"]) for row in rows])
        ax.set_xlabel("Число слоёв: уточнение 1 / 2 / 4 / 8")
    reference_column = rows[-1]["conservative_initial_O3_m2"]
    axes[0].plot(levels, [100 * (r["legacy_initial_O3_m2"] / reference_column - 1) for r in rows],
                 "o-", color="#b55631", linewidth=2.2, label="Значения в центрах слоёв")
    axes[0].plot(levels, [100 * (r["conservative_initial_O3_m2"] / reference_column - 1) for r in rows],
                 "s-", color="#12677b", linewidth=2.2, label="Средние по слоям")
    axes[0].axhline(0, color="#7b879a", linewidth=.7)
    axes[0].set_ylabel("Отклонение от интеграла профиля, %")
    axes[0].set_title("A. Начальный столб O₃: до химии", loc="left", fontweight="bold")
    axes[0].legend(frameon=False, loc="lower right")

    axes[1].plot(levels, [r["legacy_final_diffuse_W_m2"] for r in rows], "o-",
                 color="#b55631", linewidth=2.2, label="Исходный расчёт")
    axes[1].plot(levels, [r["conservative_final_diffuse_W_m2"] for r in rows], "s-",
                 color="#12677b", linewidth=2.2, label="Консервативная проекция")
    axes[1].set_ylabel("Рассеянный поток у поверхности, Вт/м²")
    axes[1].set_title("B. Рассеянный поток после 20 с", loc="left", fontweight="bold")
    axes[1].legend(frameon=False, loc="lower right")
    orders = [row["observed_order"] for row in report["conservative_height_analysis"]["surface_diffuse_W_m2"]["triplets"]]
    fig.suptitle("KEUM: проверка ошибки высотной дискретизации", fontsize=18,
                 fontweight="bold", x=.06, ha="left", y=.99)
    gate = "пройден" if report["conditional_height_gate_passed"] else "НЕ пройден"
    fig.text(.06, .06,
             f"Порядки рассеянного потока после исправления: {orders[0]:.3f} и {orders[1]:.3f}. "
             f"Общий высотный критерий: {gate}.", fontsize=11, color="#26344c")
    fig.text(.06, .02,
             "Сравнивается один и тот же заданный профиль; это численная проверка, а не сопоставление с измеренной атмосферой.",
             fontsize=9, color="#59677d")
    fig.tight_layout(rect=(.025, .09, .99, .90))
    png, svg = output / "vertical-conservation.png", output / "vertical-conservation.svg"
    fig.savefig(png, dpi=180, facecolor=fig.get_facecolor())
    fig.savefig(svg, facecolor=fig.get_facecolor(), metadata={"Date": None})
    plt.close(fig)
    inputs = (report_path, plan_path, old_path, verification_path, Path(photodata.__file__),
              photodata.DATA / "atmosphere_reference.json", Path(__file__))
    receipt = {
        "schema": "keum.vertical-followup-figure.v1",
        "input_sha256": {p.relative_to(ROOT).as_posix(): sha(p) for p in inputs},
        "output_sha256": {p.name: sha(p) for p in (png, svg, csv_path)},
        "new_coupled_solver_calls": 0,
        "legacy_initialization": "Re-evaluated unchanged legacy reference profile at the exact planned layer centres, not a new coupled calculation",
        "conservative_initialization": "Actual preserved initial fields from the new coupled runs",
        "final_fluxes": "Actual preserved old/new four-level calculations",
        "observational_validation": False,
    }
    (output / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.directory)))
