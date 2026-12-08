#!/usr/bin/env python3
"""Summarize the two prespecified December 8 sensitivity studies without solving.

Run from the repository root.  Both completed reports are required before any
final output is created.  Matplotlib is needed only for PNG/PDF generation.
The fixed plan hashes and 5% thresholds are part of this dated study protocol.
"""

from __future__ import annotations

import argparse
import copy
import csv
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
CASES = {"clear": "Ясное небо", "overcast": "Облачный слой"}
EXPECTED_PLANS = {
    "clear": "e1e5bc63e48214687361d05ad8966eb8038f6361e349d210f4603af2c7645976",
    "overcast": "73f4c8677921dda1b11754575aed3592cf50e5227c5bf6ed0de5ccb3878fb974",
}
EXPECTED_BINDING = "69d4d0721b4c16ab76c6c8f83c5ee4110c6a96cf8e93b15caedef873995a0408"
RELATIVE_TOLERANCE = 0.05
COMPARISON_RULE = "abs(refined-baseline) <= absolute + relative*max(abs(refined),abs(baseline))"
VARIANTS = {
    "time_step_half": ("time", "Время: шаг / 2", "Время\nΔt / 2"),
    "spectral_step_half": ("spectrum", "Спектр: шаг / 2", "Спектр\nΔλ / 2"),
    "angular_double": ("angle", "Углы: число × 2", "Углы\nN × 2"),
    "vertical_double": ("height", "Высота: сетка × 2", "Высота\nслои × 2"),
}
METRICS = {
    "surface_direct_W_m2": ("Прямой поток на поверхности", "W m-2", "Прямой поток\n[Вт·м⁻²]"),
    "surface_diffuse_W_m2": ("Рассеянный поток на поверхности", "W m-2", "Рассеянный поток\n[Вт·м⁻²]"),
    "O3_column_m2": ("Содержание O₃ в столбе", "m-2", "Содержание O₃\nв столбе [м⁻²]"),
    "O1D_column_m2": ("Содержание O(¹D) в столбе", "m-2", "Содержание O(¹D)\nв столбе [м⁻²]"),
    "red_6300_R": ("Яркость линии 630,0 нм", "Rayleigh", "Линия 630,0 нм\n[Рэлей]"),
}
SHA = re.compile(r"[0-9a-f]{64}\Z")


class EvidenceError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise EvidenceError(message)


def digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                     allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def numeric(value, name, *, nonnegative=False):
    require(type(value) in (int, float) and math.isfinite(value), f"Nonfinite/non-numeric {name}")
    require(not nonnegative or value >= 0, f"Negative {name}")
    return value


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def read(path):
    raw = path.read_bytes()
    value = json.loads(raw, object_pairs_hook=_pairs,
                       parse_constant=lambda value: (_ for _ in ()).throw(
                           EvidenceError(f"Nonfinite JSON constant: {value}")))
    require(isinstance(value, dict), f"Expected an object: {path}")
    digest(value)  # Reject overflowed literals such as 1e999, including unused fields.
    return value, hashlib.sha256(raw).hexdigest()


def comparison(before, after):
    numeric(before, "baseline metric")
    numeric(after, "refined metric")
    difference = after - before
    scale = max(abs(before), abs(after))
    bound = RELATIVE_TOLERANCE * scale
    return {"baseline": before, "refined": after, "difference": difference,
            "relative_change": difference / scale if scale else 0.0,
            "allowed_absolute_difference": bound,
            "within_declared_tolerance": abs(difference) <= bound}


def validate_plan(plan, case):
    require(plan.get("schema") == "keum.atmosphere-study-plan.v1", "Unexpected plan schema")
    announced = plan.get("plan_sha256")
    require(announced == EXPECTED_PLANS[case], f"{case}: not the prespecified plan SHA")
    require(digest({k: v for k, v in plan.items() if k != "plan_sha256"}) == announced,
            f"{case}: plan content hash mismatch")
    binding = plan.get("source_binding")
    require(isinstance(binding, dict) and binding.get("sha256") == EXPECTED_BINDING,
            f"{case}: unexpected source binding")
    files = binding.get("files_sha256")
    require(isinstance(files, dict) and bool(files), f"{case}: missing source manifest")
    require(all(isinstance(k, str) and isinstance(v, str) and SHA.fullmatch(v)
                for k, v in files.items()), f"{case}: invalid source manifest hash")
    require(digest(files) == binding["sha256"], f"{case}: source manifest digest mismatch")
    require(plan.get("metrics") == list(METRICS), f"{case}: unexpected study metrics")
    expected_thresholds = {m: {"relative": RELATIVE_TOLERANCE, "absolute": 0.0} for m in METRICS}
    require(plan.get("thresholds") == expected_thresholds, f"{case}: thresholds differ from 5% / zero absolute")
    require(plan.get("comparison_rule") == COMPARISON_RULE, f"{case}: comparison rule changed")
    require(plan.get("observational_validation") is False
            and plan.get("asymptotic_convergence_established") is False,
            f"{case}: sensitivity cannot establish observational validity or asymptotic convergence")
    parameters = plan.get("parameters")
    require(isinstance(parameters, dict) and parameters.get("case") == case, f"{case}: wrong case parameters")
    expected_variants = {
        "baseline": {},
        "time_step_half": {"coupling_step_s": parameters["coupling_step_s"] / 2},
        "spectral_step_half": {"uv_step_nm": parameters["uv_step_nm"] / 2,
                               "visible_step_nm": parameters["visible_step_nm"] / 2},
        "angular_double": {"n_streams": parameters["n_streams"] * 2},
        "vertical_double": {"vertical_refinement": parameters["vertical_refinement"] * 2},
    }
    require(plan.get("variants") == expected_variants, f"{case}: numerical variants changed")
    require(plan.get("axes") == {"baseline": "baseline", **{k: v[0] for k, v in VARIANTS.items()}},
            f"{case}: numerical axes changed")


def validate_report(plan, report, case):
    require(report.get("schema") == "keum.atmosphere-study.v1", f"{case}: wrong report schema")
    require(report.get("status") == "completed", f"{case}: final report is not completed")
    require(report.get("source_unchanged_during_study") is True, f"{case}: sources changed during study")
    for key in ("plan_sha256", "source_binding", "parameters", "origin", "thresholds"):
        require(digest(report.get(key)) == digest(plan[key]), f"{case}: report/plan mismatch in {key}")
    require(report.get("observational_validation") is False
            and report.get("asymptotic_convergence_established") is False,
            f"{case}: invalid scientific status")
    history = report.get("execution_failure_history_sha256")
    require(isinstance(history, dict) and all(isinstance(k, str) and isinstance(v, str)
            and SHA.fullmatch(v) for k, v in history.items()), f"{case}: invalid failure history manifest")
    runs = report.get("runs")
    require(isinstance(runs, dict) and set(runs) == set(plan["variants"]), f"{case}: incomplete/extra variants")
    for name, run in runs.items():
        require(isinstance(run, dict), f"{case}/{name}: malformed run")
        require(run.get("axis") == plan["axes"][name], f"{case}/{name}: axis mismatch")
        require(digest(run.get("parameters")) == digest({**plan["parameters"], **plan["variants"][name]}),
                f"{case}/{name}: parameters differ from plan")
        require(isinstance(run.get("result_sha256"), str) and SHA.fullmatch(run["result_sha256"]),
                f"{case}/{name}: invalid result hash")
        numeric(run.get("wall_seconds"), f"{case}/{name} wall_seconds", nonnegative=True)
        values = run.get("metrics")
        require(isinstance(values, dict) and set(values) == set(METRICS), f"{case}/{name}: missing/extra metric")
        for key, value in values.items():
            numeric(value, f"{case}/{name}/{key}", nonnegative=True)
    reference = runs["baseline"]["metrics"]
    all_pass = True
    for name, run in runs.items():
        expected = {key: comparison(reference[key], run["metrics"][key]) for key in METRICS}
        observed = run.get("comparison")
        require(isinstance(observed, dict) and set(observed) == set(METRICS), f"{case}/{name}: missing comparisons")
        for key, row in expected.items():
            actual = observed[key]
            require(isinstance(actual, dict) and set(actual) == set(row), f"{case}/{name}/{key}: comparison fields differ")
            for field in row:
                if field == "within_declared_tolerance":
                    require(type(actual[field]) is bool, f"{case}/{name}/{key}: expected a boolean")
                else:
                    numeric(actual[field], f"{case}/{name}/{key}/{field}")
            require(actual == row, f"{case}/{name}/{key}: comparison does not reproduce from absolute metrics")
        passed = all(row["within_declared_tolerance"] for row in expected.values())
        require(run.get("within_declared_tolerances") is passed, f"{case}/{name}: per-run status mismatch")
        all_pass = all_pass and passed
    require(report.get("sensitivity_gate_passed") is all_pass, f"{case}: overall gate mismatch")
    expected_status = "within_declared_tolerances" if all_pass else "declared_tolerances_exceeded"
    require(report.get("sensitivity_status") == expected_status, f"{case}: sensitivity status mismatch")


def load_studies(input_root):
    # Check every final file first: no result is produced from partial checkpoints.
    required = [input_root / case / filename for case in CASES for filename in ("plan.json", "report.json")]
    missing = [str(path) for path in required if not path.is_file()]
    require(not missing, "Both completed reports are required; missing: " + ", ".join(missing))
    studies, inputs = {}, []
    for case in CASES:
        plan, plan_file_hash = read(input_root / case / "plan.json")
        report, report_file_hash = read(input_root / case / "report.json")
        validate_plan(plan, case)
        validate_report(plan, report, case)
        studies[case] = {"plan": plan, "report": report}
        inputs.extend([{"path": f"{case}/plan.json", "sha256": plan_file_hash},
                       {"path": f"{case}/report.json", "sha256": report_file_hash}])
    require(studies["clear"]["plan"]["source_binding"] == studies["overcast"]["plan"]["source_binding"],
            "The two studies use different source manifests")
    return studies, inputs


def make_rows(studies):
    absolute, relative = [], []
    for case, study in studies.items():
        report = study["report"]
        for name in ("baseline", *VARIANTS):
            run = report["runs"][name]
            for key, (label, units, _) in METRICS.items():
                absolute.append({"case": case, "variant": name, "axis": run["axis"],
                                 "metric": key, "metric_ru": label, "units": units,
                                 "value": run["metrics"][key], "result_sha256": run["result_sha256"]})
                if name == "baseline":
                    continue
                row = run["comparison"][key]
                percent = 100 * row["relative_change"]
                relative.append({"case": case, "variant": name, "axis": run["axis"],
                                 "metric": key, "metric_ru": label, "units": units,
                                 "baseline": row["baseline"], "refined": row["refined"],
                                 "signed_absolute_difference": row["difference"],
                                 "absolute_difference": abs(row["difference"]),
                                 "normalization_scale": max(abs(row["baseline"]), abs(row["refined"])),
                                 "signed_change_percent": percent, "absolute_change_percent": abs(percent),
                                 "relative_threshold_percent": 100 * RELATIVE_TOLERANCE,
                                 "absolute_tolerance": 0.0,
                                 "allowed_absolute_difference": row["allowed_absolute_difference"],
                                 "within_declared_tolerance": row["within_declared_tolerance"]})
    return absolute, relative


def write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: format(value, ".17g") if type(value) is float else
                             str(value).lower() if type(value) is bool else value
                             for key, value in row.items()})


def percent_label(value):
    if value == 0:
        return "0"
    return f"{value:+.3g}" if abs(value) < 0.01 else f"{value:+.2f}"


def write_plot(folder, studies, rows):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import Normalize
    from matplotlib.patches import Rectangle

    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 11,
                         "pdf.fonttype": 42, "ps.fonttype": 42, "axes.unicode_minus": True})
    lookup = {(row["case"], row["variant"], row["metric"]): row for row in rows}
    largest = max(abs(row["signed_change_percent"]) for row in rows)
    limit = max(5.0, math.ceil(largest * 10) / 10)
    norm, cmap = Normalize(vmin=-limit, vmax=limit), plt.get_cmap("RdBu_r")
    fig, axes = plt.subplots(1, 2, figsize=(14.8, 7.6))
    fig.subplots_adjust(left=0.19, right=0.88, bottom=0.27, top=0.78, wspace=0.13)
    for column, (case, title) in enumerate(CASES.items()):
        ax = axes[column]
        matrix = [[lookup[(case, variant, metric)]["signed_change_percent"]
                   for variant in VARIANTS] for metric in METRICS]
        image = ax.imshow(matrix, cmap=cmap, norm=norm, aspect="auto", interpolation="nearest")
        ax.set_title(title, fontsize=14, fontweight="bold", pad=15)
        ax.set_xticks(range(len(VARIANTS)), [entry[2] for entry in VARIANTS.values()])
        ax.set_yticks(range(len(METRICS)), [entry[2] for entry in METRICS.values()] if column == 0 else [""] * len(METRICS))
        ax.tick_params(axis="both", length=0, pad=9)
        for spine in ax.spines.values():
            spine.set_visible(False)
        for i, metric in enumerate(METRICS):
            for j, variant in enumerate(VARIANTS):
                row = lookup[(case, variant, metric)]
                value = row["signed_change_percent"]
                rgba = cmap(norm(value))
                luminance = 0.2126 * rgba[0] + 0.7152 * rgba[1] + 0.0722 * rgba[2]
                failed = not row["within_declared_tolerance"]
                ax.text(j, i, percent_label(value) + (" !" if failed else ""),
                        ha="center", va="center", fontsize=12,
                        color="white" if luminance < 0.47 else "#111111",
                        fontweight="bold" if failed else "normal")
                if failed:
                    ax.add_patch(Rectangle((j - .47, i - .47), .94, .94,
                                           fill=False, edgecolor="black", linewidth=2.2))
    bar_ax = fig.add_axes([.91, .27, .018, .51])
    bar = fig.colorbar(image, cax=bar_ax)
    bar.set_label("Изменение δ [%]", labelpad=10)
    # Keep one shared linear color scale and mark the original 5% criterion.
    if limit > 5:
        bar.ax.axhline(5, color="black", linewidth=1)
        bar.ax.axhline(-5, color="black", linewidth=1)
    fig.suptitle("Чувствительность к независимым уточнениям сеток", fontsize=17, y=.96)
    p = studies["clear"]["plan"]["parameters"]
    fig.text(.5, .88, f"Длительность {p['duration_s']:g} с; высота Солнца {p['solar_elevation_deg']:g}°; "
             "одна изменяемая ось за расчёт", ha="center", fontsize=11)
    fig.text(.5, .16, "δ [%] = 100 · (Mᵣ − Mᵦ) / max(|Mᵣ|, |Mᵦ|); при Mᵣ = Mᵦ = 0: δ = 0", ha="center", fontsize=12)
    fig.text(.5, .115, "Mᵦ — базовое значение; Mᵣ — значение после уточнения. Рамка и !: |δ| > 5%.", ha="center")
    fig.text(.5, .06, "Один уровень уточнения не доказывает сходимость. Согласие с наблюдениями не проверено.", ha="center")
    stamp = max(datetime.fromisoformat(s["plan"]["created_at_utc"]) for s in studies.values())
    fig.savefig(folder / "sensitivity.png", dpi=220, facecolor="white",
                metadata={"Software": "KEUM prespecified sensitivity summarizer"})
    fig.savefig(folder / "sensitivity.pdf", facecolor="white", metadata={
        "Title": "Чувствительность атмосферной модели к независимым уточнениям",
        "Author": "KEUM", "Subject": "Prespecified one-axis sensitivity, not convergence or observations",
        "Creator": "summarize_studies.py", "CreationDate": stamp, "ModDate": stamp})
    plt.close(fig)
    return matplotlib.__version__


def write_markdown(folder, studies, rows):
    lookup = {(r["case"], r["variant"], r["metric"]): r for r in rows}
    failed = [r for r in rows if not r["within_declared_tolerance"]]
    lines = ["# Чувствительность атмосферной модели к уточнению сеток", "",
             "Оба заранее запланированных исследования завершены. Представлены два случая, четыре независимые оси и пять метрик.", "",
             "**Это измеренная чувствительность одного уровня уточнения. Асимптотическая сходимость и наблюдательная валидация не установлены.**", "",
             "Нормировка: `δ = 100 × (M_refined − M_baseline) / max(|M_refined|, |M_baseline|)`; при обоих нулевых значениях `δ = 0`.", "",
             "Зафиксированный критерий: `|δ| ≤ 5%`, абсолютный допуск — ноль. Решение проверено по исходному правилу абсолютных разностей без округления процентов. Планы и допуски не изменялись.", "",
             f"Превышения: **{len(failed)} из {len(rows)}** сравнений отдельных метрик.", "",
             "| Случай | В пределах допуска | Превышения | Максимальное abs(δ) |", "|---|---:|---:|---:|"]
    for case, title in CASES.items():
        selected = [r for r in rows if r["case"] == case]
        count = sum(not r["within_declared_tolerance"] for r in selected)
        lines.append(f"| {title} | {len(selected)-count}/{len(selected)} | {count} | {max(r['absolute_change_percent'] for r in selected):.6g}% |")
    lines += ["", "## Изменения метрик, %", "", "Знак показывает направление изменения. **Жирный шрифт и !** обозначают превышение исходного допуска.", "",
              "| Случай / метрика | Время / 2 | Спектральный шаг / 2 | Углы × 2 | Высота × 2 |", "|---|---:|---:|---:|---:|"]
    for case, title in CASES.items():
        for metric, (label, _, _) in METRICS.items():
            cells = []
            for variant in VARIANTS:
                row = lookup[(case, variant, metric)]
                text = percent_label(row["signed_change_percent"])
                cells.append(text if row["within_declared_tolerance"] else f"**{text} !**")
            lines.append(f"| {title}: {label} | " + " | ".join(cells) + " |")
    lines += ["", "## Базовые абсолютные значения", "", "Числа ниже округлены для чтения; CSV сохраняет 17 значащих цифр для восстановления исходных float.", "",
              "| Метрика | Единицы | Ясное небо | Облачный слой |", "|---|---|---:|---:|"]
    for metric, (label, units, _) in METRICS.items():
        values = [studies[c]["report"]["runs"]["baseline"]["metrics"][metric] for c in CASES]
        lines.append(f"| {label} | {units} | {values[0]:.9g} | {values[1]:.9g} |")
    lines += ["", "## Файлы и воспроизводимость", "",
              "- [Абсолютные метрики: 50 строк](absolute-metrics.csv)",
              "- [Сравнения: 40 строк, абсолютные разности и проценты](sensitivity-percent.csv)",
              "- [График PNG](sensitivity.png) · [векторный PDF](sensitivity.pdf)",
              "- [Манифест входов, результатов и версий](summary.json)", "",
              "![Чувствительность по четырём осям и пяти метрикам](sensitivity.png)", "",
              "Входы — только completed `report.json` и соответствующий `plan.json` для clear/overcast. Проверены заранее зафиксированные plan SHA, внутренний манифест исходников, равенство привязки и порогов между планом и отчётом, все пять вариантов, их параметры и воспроизводимость каждого сравнения из абсолютных метрик. История неуспешных попыток, если она есть, остаётся в исходном отчёте.", "",
              "Полные физические поля хранятся в исходных checkpoints; этот анализатор не запускает решатель и не подменяет их проверку. Равенство source binding проверено между входами и внутри манифеста; текущий checkout не используется как новая физическая модель.", "",
              "Воспроизведение из корня репозитория (выходная директория должна быть новой):", "", "```bash",
              "python data/atmosphere_completion_2026-12-08/summarize_studies.py \\",
              "  --input-root build/atmosphere-studies \\",
              "  --output build/atmosphere-study-summary", "```", ""]
    (folder / "summary.md").write_text("\n".join(lines), encoding="utf-8")


def summarize(input_root, output):
    studies, input_records = load_studies(input_root)
    require(not output.exists(), "Output already exists; choose a new directory")
    require(not output.resolve().is_relative_to(input_root.resolve()), "Output cannot be inside the study input directory")
    require(output.resolve().is_relative_to(ROOT / "build"), "Write generated summaries under this repository's build/ directory")
    absolute, relative = make_rows(studies)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".study-summary-", dir=output.parent) as temp:
        folder = Path(temp)
        write_csv(folder / "absolute-metrics.csv", absolute)
        write_csv(folder / "sensitivity-percent.csv", relative)
        mpl_version = write_plot(folder, studies, relative)
        write_markdown(folder, studies, relative)
        summary = {
            "schema": "keum.atmosphere-study-summary.v1", "status": "completed",
            "source_binding_sha256": EXPECTED_BINDING, "plan_sha256": EXPECTED_PLANS,
            "inputs": input_records, "input_scope": "completed reports and prespecified plans only",
            "normalization": "signed_percent = 100*(refined-baseline)/max(abs(refined),abs(baseline)); zero if both zero",
            "relative_threshold_percent": 5.0, "absolute_tolerances": {m: 0.0 for m in METRICS},
            "comparison_rule": COMPARISON_RULE, "comparison_count": len(relative),
            "exceedance_count": sum(not r["within_declared_tolerance"] for r in relative),
            "exceedances": [r for r in relative if not r["within_declared_tolerance"]],
            "case_sensitivity_status": {c: s["report"]["sensitivity_status"] for c, s in studies.items()},
            "observational_validation": False, "asymptotic_convergence_established": False,
            "new_model_calculations": 0, "python_version": platform.python_version(),
            "matplotlib_version": mpl_version,
            "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "files_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.iterdir())},
        }
        (folder / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
        require(not output.exists(), "Output appeared while rendering; refusing replacement")
        os.rename(folder, output)
    return summary


def self_test(input_root):
    """In-memory contract tests only; synthetic reports are never published."""
    plan, _ = read(input_root / "clear" / "plan.json")

    def synthetic_report():
        report = {key: copy.deepcopy(plan[key]) for key in ("plan_sha256", "source_binding", "parameters", "origin", "thresholds")}
        report.update(schema="keum.atmosphere-study.v1", status="completed", source_unchanged_during_study=True,
                      observational_validation=False, asymptotic_convergence_established=False,
                      execution_failure_history_sha256={}, sensitivity_gate_passed=True,
                      sensitivity_status="within_declared_tolerances", runs={})
        for name, changes in plan["variants"].items():
            values = {key: float(i + 1) for i, key in enumerate(METRICS)}
            report["runs"][name] = {"axis": plan["axes"][name], "parameters": {**plan["parameters"], **changes},
                                   "result_sha256": "0" * 64, "wall_seconds": 0.0, "metrics": values,
                                   "comparison": {k: comparison(v, v) for k, v in values.items()},
                                   "within_declared_tolerances": True}
        return report

    class ContractTests(unittest.TestCase):
        def test_signed_max_normalization_and_zero(self):
            self.assertEqual(comparison(100, 110)["relative_change"], 10 / 110)
            self.assertEqual(comparison(100, 90)["relative_change"], -.1)
            self.assertEqual(comparison(0, 0)["relative_change"], 0)
            self.assertTrue(comparison(100, 95)["within_declared_tolerance"])
            self.assertFalse(comparison(100, 94.999)["within_declared_tolerance"])

        def test_fixed_plan_and_rehashed_threshold_tampering(self):
            validate_plan(plan, "clear")
            changed = copy.deepcopy(plan)
            changed["thresholds"][next(iter(METRICS))]["relative"] = .1
            changed["plan_sha256"] = digest({k: v for k, v in changed.items() if k != "plan_sha256"})
            with self.assertRaises(EvidenceError):
                validate_plan(changed, "clear")

        def test_report_and_absent_second_case_do_not_create_output(self):
            report = synthetic_report()
            validate_report(plan, report, "clear")
            report["status"] = "running"
            with self.assertRaises(EvidenceError):
                validate_report(plan, report, "clear")
            with tempfile.TemporaryDirectory() as directory:
                with self.assertRaises(EvidenceError):
                    load_studies(Path(directory))

        def test_altered_metrics_and_hidden_physical_changes_rejected(self):
            for edit in (lambda r: r["runs"]["time_step_half"]["metrics"].update(red_6300_R=99),
                         lambda r: r["runs"]["angular_double"]["parameters"].update(solar_scale=2),
                         lambda r: r.update(source_binding={}),
                         lambda r: r["runs"].pop("vertical_double"),
                         lambda r: r.update(observational_validation=True)):
                report = synthetic_report()
                edit(report)
                with self.assertRaises(EvidenceError):
                    validate_report(plan, report, "clear")

    return unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(ContractTests)).wasSuccessful()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-root", type=Path, default=ROOT / "build/atmosphere-studies")
    parser.add_argument("--output", type=Path, default=ROOT / "build/atmosphere-study-summary")
    parser.add_argument("--self-test", action="store_true", help="run synthetic in-memory contract checks; write no summaries or figures")
    args = parser.parse_args(argv)
    try:
        if args.self_test:
            return 0 if self_test(args.input_root) else 1
        summary = summarize(args.input_root, args.output)
    except (EvidenceError, OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        print(f"summarize-studies: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"status": summary["status"], "output": str(args.output),
                      "comparisons": summary["comparison_count"], "exceedances": summary["exceedance_count"],
                      "observational_validation": False, "asymptotic_convergence_established": False}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
