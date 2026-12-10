"""Render Russian documentation, CSV, and figures from a retained campaign report.

This module reads report.json and never imports or calls atmospheric solvers.
It checks the report identity, preserves unresolved/false scientific statuses,
and creates all outputs exclusively. It is a presentation step, not an
independent verification of the full experimental archives.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "keum.atmosphere-time-height.v1"
REPO = "https://github.com/kotenev/keum-3d-vr"
RAW = "https://raw.githubusercontent.com/kotenev/keum-3d-vr/main"
DEFAULT_DOCS = ROOT / "mkdocs/models/atmosphere-time-height-2026-12-09.md"
METRICS = {
    "surface_direct_W_m2": ("Прямой поток", "Вт/м²"),
    "surface_diffuse_W_m2": ("Рассеянный поток", "Вт/м²"),
    "O3_column_m2": ("Столб O₃", "м⁻²"),
    "O1D_column_m2": ("Столб O(¹D)", "м⁻²"),
    "red_6300_R": ("Линия 630 нм", "Rayleigh"),
}
ORIGINS = {"new_execution": "новый расчёт", "verified_previous_execution": "проверенный архив"}
STEPS = (20, 10, 5, 2.5)
LEVELS = (1, 2, 4, 8)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return sha(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def task_name(level, dt):
    return f"r{level}_dt{dt:g}".replace(".", "p")


def task_coordinates(name):
    match = re.fullmatch(r"r([1248])_dt(20|10|5|2p5)", name)
    if not match:
        raise ValueError("Unknown report task: " + str(name))
    return int(match[1]), float(match[2].replace("p", "."))


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key: " + key)
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError("Nonfinite JSON value: " + value)


def _finite_tree(value):
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("Report contains a nonfinite number")
    if isinstance(value, dict):
        for item in value.values():
            _finite_tree(item)
    elif isinstance(value, list):
        for item in value:
            _finite_tree(item)


def read_report(path):
    raw = path.read_bytes()
    report = json.loads(raw, object_pairs_hook=_pairs, parse_constant=_reject_constant)
    _finite_tree(report)
    if (report.get("schema") != SCHEMA or report.get("status") != "completed"
            or report.get("report_sha256") != canonical({k: v for k, v in report.items() if k != "report_sha256"})):
        raise ValueError("A completed report with an intact canonical SHA-256 is required")
    expected = {task_name(r, dt) for r in LEVELS for dt in (STEPS if r in (4, 8) else (5, 2.5))}
    if (set(report["summaries"]) != expected or set(report["receipt_provenance"]) != expected
            or report.get("total_parameter_points") != 12 or report.get("new_coupled_runs") != 6
            or report.get("reused_coupled_runs") != 6):
        raise ValueError("The complete twelve-point campaign with six new and six reused results is required")
    counts = dict.fromkeys(ORIGINS, 0)
    for name in expected:
        level, dt = task_coordinates(name)
        origin = report["receipt_provenance"][name]["origin"]
        wanted = "verified_previous_execution" if level in (4, 8) and dt in (20, 10, 5) else "new_execution"
        if origin != wanted:
            raise ValueError("Unexpected execution provenance: " + name)
        counts[origin] += 1
        summary = report["summaries"][name]
        if set(summary["metrics"]) != set(METRICS) or summary["layers"] != 19 * level:
            raise ValueError("Metric inventory or layer count differs: " + name)
    if list(counts.values()) != [6, 6]:
        raise ValueError("Execution origin counts differ")
    for group, wanted in (("height_analysis", {"dt5", "dt2.5"}), ("temporal_analysis", {"r4", "r8"})):
        if set(report[group]) != wanted:
            raise ValueError("Incomplete convergence series: " + group)
        for series in report[group].values():
            if set(series) != set(METRICS):
                raise ValueError("Convergence metric inventory differs")
            for value in series.values():
                if type(value["conditional_convergence_gate_passed"]) is not bool:
                    raise ValueError("Scientific gate must be a Boolean")
    if set(report["signed_spatial_temporal_interaction"]) != set(METRICS):
        raise ValueError("Incomplete temporal interaction metrics")
    for dt in (5, 2.5):
        for pair in ("r1_minus_r2", "r2_minus_r4", "r4_minus_r8"):
            cell = report["common_grid_ozone_budgets"][f"dt{dt:g}"][pair]
            if cell["common_cells"] != 19 or len(cell["common_edges_m"]) != 20:
                raise ValueError("The original common nineteen-cell partition is required")
            for phase in ("initial", "final", "change_from_initial"):
                if any(len(cell[phase][key]) != 19 for key in (
                        "coarse_cell_columns_m2", "fine_cell_columns_m2", "signed_coarse_minus_fine_m2")):
                    raise ValueError("Incomplete cell budget")
    return report, raw


def number(value, digits=6, *, scientific=False):
    if value is None:
        return "не определено"
    return f"{value:.{digits}{'e' if scientific else 'f'}}"


def percent(value, denominator):
    return None if denominator == 0 else 100 * value / denominator


def gate(value):
    if type(value) is not bool:
        raise ValueError("A scientific status is not a Boolean")
    return "пройден" if value else "НЕ пройден"


def estimate_fields(analysis):
    orders = [item.get("observed_order") for item in analysis["triplets"]]
    orders = (orders + [None, None])[:2]
    estimate = analysis["finest_estimate"]
    return orders[0], orders[1], None if estimate is None else estimate["gci_percent"]


def point_rows(report):
    rows = []
    for name in sorted(report["summaries"], key=lambda n: (task_coordinates(n)[0], -task_coordinates(n)[1])):
        level, dt = task_coordinates(name)
        summary = report["summaries"][name]
        chem = summary["chemistry_diagnostics"]
        rows.append({"task": name, "vertical_refinement": level, "coupling_step_s": dt,
            "layers": summary["layers"], "origin": report["receipt_provenance"][name]["origin"],
            "initial_O3_column_m2": summary["initial_species_columns_m2"]["O3"],
            **summary["metrics"], "chemistry_macro_steps": chem["macro_steps"],
            "chemistry_retry_count": chem["retry_count"],
            "accepted_method_counts": json.dumps(chem["accepted_method_counts"], sort_keys=True),
            "projection_absolute_m3_sum": chem["projection_absolute_m3_sum"],
            "temperature_clipping_records": chem["temperature_clipping_records"],
            "maximum_chemistry_conservation_relative_error": chem["maximum_chemistry_conservation_relative_error"],
            "maximum_element_drift": summary["maximum_element_drift"],
            "maximum_diffuse_balance_error": summary["maximum_diffuse_balance_error"],
            "nominal_chemistry_rtol": chem["nominal_rtol"]})
    return rows


def convergence_rows(report):
    rows = []
    for kind, field in (("temporal", "temporal_analysis"), ("height", "height_analysis")):
        for name, metrics in report[field].items():
            for metric in METRICS:
                analysis = metrics[metric]
                first, second, gci = estimate_fields(analysis)
                rows.append({"axis": kind, "series": name, "metric": metric,
                    "first_observed_order": first, "second_observed_order": second,
                    "finest_gci_percent": gci, "conditional_gate_passed": analysis["conditional_convergence_gate_passed"],
                    "status": analysis["status"], "reason": analysis["reason"],
                    "difference_noise_floor": analysis["difference_noise_floor"],
                    "order_spread_relative": analysis["order_spread_relative"]})
    return rows


def interaction_rows(report):
    rows = []
    for metric, series in report["signed_spatial_temporal_interaction"].items():
        denominator = abs(series["signed_r4_minus_r8_by_step"]["20"])
        comparisons = list(series["adjacent_time_refinements"]) + [
            {"coarse_dt_s": 20, "fine_dt_s": 2.5, **series["full_dt20_to2p5"]}]
        for comparison in comparisons:
            a, b = comparison["coarse_dt_s"], comparison["fine_dt_s"]
            coarse_grid_reference = report["summaries"][task_name(4, a)]["metrics"][metric]
            fine_grid_reference = report["summaries"][task_name(8, a)]["metrics"][metric]
            rows.append({"metric": metric, **comparison,
                "reference_abs_spatial_gap_at_dt20": denominator,
                "differential_percent_of_abs_spatial_gap_dt20": percent(comparison["difference_of_differences"], denominator),
                "coarse_grid_reference_at_coarse_dt": coarse_grid_reference,
                "fine_grid_reference_at_coarse_dt": fine_grid_reference,
                "coarse_grid_temporal_change_percent_of_own_coarse_dt": percent(comparison["coarse_grid_temporal_change"], coarse_grid_reference),
                "fine_grid_temporal_change_percent_of_own_coarse_dt": percent(comparison["fine_grid_temporal_change"], fine_grid_reference)})
    return rows


def cell_rows(report):
    rows = []
    for dt in (5, 2.5):
        for pair, common in report["common_grid_ozone_budgets"][f"dt{dt:g}"].items():
            edges = common["common_edges_m"]
            for phase in ("initial", "final", "change_from_initial"):
                values = common[phase]
                aggregates = {key: value for key, value in values.items() if not isinstance(value, list)}
                for i, (left, right) in enumerate(zip(edges, edges[1:])):
                    rows.append({"coupling_step_s": dt, "pair": pair, "phase": phase,
                        "common_cell": i, "lower_edge_m": left, "upper_edge_m": right,
                        "coarse_cell_column_m2": values["coarse_cell_columns_m2"][i],
                        "fine_cell_column_m2": values["fine_cell_columns_m2"][i],
                        "signed_coarse_minus_fine_cell_m2": values["signed_coarse_minus_fine_m2"][i],
                        **aggregates})
    return rows


def csv_bytes(rows):
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode("utf-8")


def repo_path(path):
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError as exc:
        raise ValueError("Outputs and evidence must be inside this repository") from exc


def source_link(path, *, raw=False):
    return f"{RAW if raw else REPO + '/blob/main'}/{repo_path(path)}"


def markdown(report, directory, figures, points, convergence, interactions):
    synthetic = report.get("synthetic_fixture") is True
    status_text = "; ".join(f"dt {key[2:]} с — **{gate(value)}**"
                            for key, value in report["conditional_height_gate_passed_by_dt"].items())
    time_text = "; ".join(f"{key} — **{gate(value)}**"
                          for key, value in report["conditional_temporal_gate_passed_by_grid"].items())
    lines = ["# KEUM: временная и высотная сходимость атмосферного расчёта", ""]
    if synthetic:
        lines += ["**СИНТЕТИЧЕСКАЯ ПРОВЕРКА ГЕНЕРАТОРА. Числа ниже не являются результатом атмосферного расчёта.**", ""]
    lines += [
        "## Результат продолжения", "",
        f"Проверены **{report['total_parameter_points']} параметрических точек**: "
        f"**{report['new_coupled_runs']} новых расчётов** и **{report['reused_coupled_runs']} ранее выполненных расчётов**, "
        "повторно использованных после проверки исходных байтов, параметров и происхождения. Архивные точки не считаются новыми запусками.", "",
        "Количество новых расчётов здесь обозначает новые параметрические точки относительно предыдущего этапа. "
        f"История восстановления публикации и дополнительных исполнений отдельно описана в [README набора]({source_link(directory / 'README.md')}).", "",
        f"Условные высотные критерии: {status_text}. Условные временные критерии: {time_text}.", "",
        "Общая многомерная сходимость и наблюдательная точность не установлены. Успех отдельного условного критерия "
        "не превращает оценку GCI в строгую границу ошибки. Предыдущие отрицательные результаты и пороги сохранены.", "",
        "Постановка: ясная внешняя атмосфера, конечное время 20 с, консервативная проекция профилей, "
        "высота Солнца 35°, фиксированные 1201 спектральный узел и два потока; номинальный `chemistry_rtol=1e-7`. "
        "Новые временные шаги не изменяют начальную задачу. "
        f"Относительный разброс начального столба O₃ между четырьмя сетками при dt2,5 — "
        f"**{report['initial_O3_relative_spread']:.6e}**.", "",
        "## Все параметрические точки", "",
        "В таблице приведены конечные значения при t=20 с. `r` — множитель уточнения исходной высотной сетки.", "",
        "| Точка | Слоёв | dt, с | Происхождение | Прямой поток, Вт/м² | Рассеянный поток, Вт/м² | O₃, м⁻² | O(¹D), м⁻² | 630 нм, Rayleigh |",
        "|---|---:|---:|---|---:|---:|---:|---:|---:|",
    ]
    for row in points:
        lines.append(f"| `{row['task']}` | {row['layers']} | {row['coupling_step_s']:g} | {ORIGINS[row['origin']]} | "
            f"{row['surface_direct_W_m2']:.8f} | {row['surface_diffuse_W_m2']:.8f} | {row['O3_column_m2']:.10e} | "
            f"{row['O1D_column_m2']:.8e} | {row['red_6300_R']:.8e} |")
    lines += ["", "## Условные временные порядки и GCI", "",
        "На каждой фиксированной сетке сравниваются dt20/10/5/2,5 с. Две оценки порядка относятся "
        "к тройкам 20/10/5 и 10/5/2,5. Неопределённая оценка сохраняется как «не определено».", "",
        "| Сетка | Показатель | p: 20/10/5 | p: 10/5/2,5 | GCI тонкого шага, % | Критерий | Причина |",
        "|---|---|---:|---:|---:|---|---|" ]
    for row in convergence:
        if row["axis"] == "temporal":
            lines.append(f"| {row['series']} | {METRICS[row['metric']][0]} | {number(row['first_observed_order'])} | "
                f"{number(row['second_observed_order'])} | {number(row['finest_gci_percent'], 8)} | "
                f"{gate(row['conditional_gate_passed'])} | `{row['reason']}` |")
    lines += ["", "## Условные высотные порядки и GCI", "",
        "Для каждого фиксированного dt сравниваются 19/38/76/152 слоя. Тройки порядков — r1/r2/r4 и r2/r4/r8.", "",
        "| Шаг | Показатель | p: 1/2/4 | p: 2/4/8 | GCI тонкой сетки, % | Критерий | Причина |",
        "|---|---|---:|---:|---:|---|---|" ]
    for row in convergence:
        if row["axis"] == "height":
            lines.append(f"| {row['series'][2:]} с | {METRICS[row['metric']][0]} | {number(row['first_observed_order'])} | "
                f"{number(row['second_observed_order'])} | {number(row['finest_gci_percent'], 8)} | "
                f"{gate(row['conditional_gate_passed'])} | `{row['reason']}` |")
    lines += ["", "Сохранены прежние правила: четыре уровня, положительный порядок, относительный разброс порядков "
        "не выше 25%, GCI тонкой сетки/шага не выше 5%, коэффициент 1,25 и объявленный порог различимости разностей. "
        "Это условная диагностическая политика проекта; NASA не устанавливает для неё порог согласия порядков 25%. "
        "Если разности не разрешены над порогом или положительный устойчивый порядок отсутствует, статус остаётся отрицательным. "
        "Отсутствующую GCI нельзя заменять нулём.", "",
        "## Временные сдвиги и подписанная высотная разность O₃", "",
        f"![Временные сдвиги O₃ и разность r4−r8]({source_link(figures / 'time-height-ozone.png', raw=True)})", "",
        "Обозначим Q(r,dt) конечный столб O₃. Подписанная пространственная разность — "
        "G(dt)=Q(r4,dt)−Q(r8,dt). Для всех процентов изменения G ниже используется один фиксированный "
        "знаменатель D=|G(20 с)|. Значение D не является оценкой полной ошибки.", "",
    ]
    ozone = report["signed_spatial_temporal_interaction"]["O3_column_m2"]
    gap = ozone["signed_r4_minus_r8_by_step"]
    denominator = abs(gap["20"])
    lines += [f"**D = {denominator:.12e} м⁻².** При D=0 относительное изменение не определяется.", "",
        "| dt, с | G(dt), м⁻² | G(dt)−G(20 с), м⁻² | 100·[G(dt)−G(20 с)]/D, % |",
        "|---:|---:|---:|---:|" ]
    for dt in STEPS:
        value = gap[f"{dt:g}"]
        difference = value - gap["20"]
        lines.append(f"| {dt:g} | {value:.12e} | {difference:.12e} | {number(percent(difference, denominator), 8)} |")
    lines += ["", "При переходе a→b временной сдвиг каждой сетки равен δQ(r)=Q(r,b)−Q(r,a). "
        "Изменение пространственной разности равно δG=G(b)−G(a). Общий временной сдвиг может почти сократиться "
        "при вычитании двух сеток, поэтому его большая величина сама по себе не доказывает причину неустойчивого пространственного порядка.", "",
        "| dt: a→b, с | δQ(r4), м⁻² | δQ(r8), м⁻² | δG, м⁻² | 100·δG/D, % |",
        "|---|---:|---:|---:|---:|" ]
    selected = [row for row in interactions if row["metric"] == "O3_column_m2"]
    for row in selected:
        lines.append(f"| {row['coarse_dt_s']:g}→{row['fine_dt_s']:g} | {row['coarse_grid_temporal_change']:.12e} | "
            f"{row['fine_grid_temporal_change']:.12e} | {row['difference_of_differences']:.12e} | "
            f"{number(row['differential_percent_of_abs_spatial_gap_dt20'], 8)} |")
    lines += ["", "Отдельно приведены проценты сдвига относительно собственного столба каждой сетки "
        "в начале соответствующего уточнения: 100·δQ(r)/Q(r,a). Эти знаменатели отличаются от D.", "",
        "| dt: a→b, с | 100·δQ(r4)/Q(r4,a), % | 100·δQ(r8)/Q(r8,a), % |",
        "|---|---:|---:|" ]
    for row in selected:
        lines.append(f"| {row['coarse_dt_s']:g}→{row['fine_dt_s']:g} | "
            f"{number(row['coarse_grid_temporal_change_percent_of_own_coarse_dt'], 10)} | "
            f"{number(row['fine_grid_temporal_change_percent_of_own_coarse_dt'], 10)} |")
    identity_residual = max(abs(row["floating_point_identity_residual"]) for row in selected)
    lines += ["", f"Максимальный сохранённый остаток округления между двумя формами разности разностей — "
        f"{identity_residual:.6e} м⁻². CSV также содержит компенсированную сумму четырёх исходных значений.", "",
        "## Компенсация высотных вкладов O₃", "",
        f"![Подписанные вклады общих высотных интервалов O₃]({source_link(figures / 'time-height-cell-budgets.png', raw=True)})", "",
        "Поля агрегированы на одни и те же 19 исходных высотных интервалов. Вклад dᵢ каждой ячейки — "
        "столб более грубой сетки минус столб более тонкой. N=Σdᵢ, L₁=Σ|dᵢ|. "
        "R=L₁/|N| показывает силу взаимного сокращения; F=|N|/L₁ — сохранившаяся доля подписанной суммы. "
        "При N=0 R не определён; при L₁=0 F не определена. Ни одна из этих неопределённостей не означает прохождение критерия.", "",
        "«Изменение» означает послойное final−initial, вычисленное до агрегирования. Оно отделяет эволюцию "
        "от различия начальной проекции. Подписанные вклады суммируются через `math.fsum`; они могут отличаться "
        "на округление от вычитания двух предварительно округлённых больших интегралов. R и F зависят от указанного общего разбиения.", "",
        "| dt, с | Сетки | Поле | N, м⁻² | L₁, м⁻² | R=L₁/∣N∣ | F=∣N∣/L₁ |",
        "|---:|---|---|---:|---:|---:|---:|" ]
    for dt in (5, 2.5):
        for pair in ("r2_minus_r4", "r4_minus_r8"):
            for phase, label in (("final", "конечное"), ("change_from_initial", "изменение")):
                values = report["common_grid_ozone_budgets"][f"dt{dt:g}"][pair][phase]
                lines.append(f"| {dt:g} | {pair.replace('_minus_', ' − ')} | {label} | "
                    f"{values['net_signed_difference_m2']:.12e} | {values['l1_cell_difference_m2']:.12e} | "
                    f"{number(values['cancellation_ratio_l1_over_abs_net'], 8)} | "
                    f"{number(values['retained_fraction_abs_net_over_l1'], 8)} |")
    lines += ["", "На рисунке показан dt2,5 с; CSV содержит оба dt, все три соседние пары сеток "
        "и initial/final/change-from-initial. Сильное сокращение объясняет, почему небольшой остаток полного "
        "столба не является достаточным описанием распределённой ошибки по высоте. Оно не устанавливает "
        "единственную причину отсутствия устойчивого порядка.", "",
        "## Реальные численные контроли", "",
        "| Точка | Macro-steps | Повторы BDF/Radau | Принятые методы | Записи clipping температуры | Σ проекций отрицательных плотностей, м⁻³ | Максимальный остаток химического бюджета |",
        "|---|---:|---:|---|---:|---:|---:|" ]
    for row in points:
        methods = json.loads(row["accepted_method_counts"])
        text = "; ".join(f"{method}: {count}" for method, count in sorted(methods.items()))
        lines.append(f"| `{row['task']}` | {row['chemistry_macro_steps']} | {row['chemistry_retry_count']} | "
            f"{text} | {row['temperature_clipping_records']} | {row['projection_absolute_m3_sum']:.8e} | "
            f"{row['maximum_chemistry_conservation_relative_error']:.8e} |")
    lines += ["", "Количество записей clipping — диагностический счётчик обработанных обращений, "
        "не число независимых физических областей и не граница неопределённости. Сумма проекций плотности "
        "не является интегральным атмосферным столбом. Номинальный rtol не заменяет фактическую историю retries.", "",
        "## Границы интерпретации", "",
        "- На новом тонком временном шаге не выполнена отдельная пара допусков химии. Исторический контроль "
        "rtol при dt20 не ограничивает ODE-ошибку при dt2,5.",
        "- Спектральное и угловое разрешение фиксировано. Этот этап не устанавливает совместную сходимость по всем осям.",
        "- Профили температуры и фона заданы; 20-секундная начальная задача не является проверенным климатологическим равновесием.",
        "- O(¹D) и линия 630 нм используют один механизм и не являются независимыми подтверждениями.",
        "- Перенос использует два шага Backward Euler по dt/2; фотолиз заморожен на macro-step. "
        "Слово Strang в диагностике само по себе не устанавливает второй порядок всей связанной схемы.",
        "- Условные порядки и GCI не доказывают наблюдательную точность либо альтернативную геометрию Земли.", "",
        "## Происхождение и воспроизведение", "",
        f"Plan SHA-256: `{report['plan_sha256']}`. Report canonical SHA-256: `{report['report_sha256']}`. "
        f"Physics binding: `{report['source_binding_sha256']}`.", "",
        "Этот документ отображает сохранённый отчёт и проверяет его собственный digest. Генератор не запускает решатели, "
        "не пересчитывает научные критерии и не заменяет независимую проверку всех архивов. "
        "Команда повторной проверки сохранённых результатов:", "",
        "```bash", "OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m research_tools.atmosphere_time_height verify \\",
        f"  --directory {repo_path(directory)}", "```", "",
        "Машинные источники: "
        f"[план]({source_link(directory / 'plan.json')}), "
        f"[полный отчёт]({source_link(directory / 'report.json')}), "
        f"[происхождение исходных результатов]({REPO}/tree/main/{repo_path(directory)}/receipts), "
        f"[части полных результатов]({REPO}/tree/main/{repo_path(directory)}/results), "
        f"[проверенный предыдущий этап]({REPO}/blob/main/data/atmosphere_vertical_followup_2026-12-09/report.json).", "",
        "Таблицы: " + ", ".join(f"[{name}]({source_link(figures / name)})" for name in (
            "time-height-points.csv", "time-height-convergence.csv", "time-height-temporal-interaction.csv", "time-height-cell-budgets.csv")) + ".", "",
        "Методические источники: "
        "[NASA/NPARC: временная сходимость](https://www.grc.nasa.gov/www/wind/valid/tutorial/tempconv.html), "
        "[пространственная сходимость](https://www.grc.nasa.gov/www/wind/valid/tutorial/spatconv.html), "
        "[оценка верификации](https://www.grc.nasa.gov/www/wind/valid/tutorial/verassess.html).", "",
    ]
    return "\n".join(lines).encode("utf-8")


def figure_bytes(figure):
    values = {}
    for extension in ("png", "svg"):
        stream = io.BytesIO()
        metadata = {"Date": None} if extension == "svg" else {"Software": "KEUM document_time_height"}
        figure.savefig(stream, format=extension, dpi=180, facecolor=figure.get_facecolor(), metadata=metadata)
        values[extension] = stream.getvalue()
    return values


def figures(report):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10,
        "axes.spines.top": False, "axes.spines.right": False,
        "svg.hashsalt": "keum-time-height-20261209"})
    synthetic = report.get("synthetic_fixture") is True
    banner = "СИНТЕТИЧЕСКАЯ ПРОВЕРКА — НЕ РЕЗУЛЬТАТ РАСЧЁТА" if synthetic else "KEUM · 20-секундный атмосферный опыт"
    figure, axes = plt.subplots(1, 2, figsize=(13.6, 5.7))
    figure.patch.set_facecolor("#f6f8fc")
    for ax in axes:
        ax.set_facecolor("white")
        ax.grid(axis="y", color="#e0e5ef", linewidth=.8)
        ax.set_xscale("log", base=2)
        ax.set_xticks(STEPS, ["20", "10", "5", "2,5"])
        ax.set_xlim(23, 2.2)
        ax.set_xlabel("Шаг связи dt, с · направление уточнения →")
        ax.axhline(0, color="#7b879a", linewidth=.8)
    for level, color, marker in ((4, "#12677b", "o"), (8, "#b55631", "s")):
        values = [report["summaries"][task_name(level, dt)]["metrics"]["O3_column_m2"] for dt in STEPS]
        axes[0].plot(STEPS, [(value - values[0]) / 1e17 for value in values], marker + "-",
            linewidth=2, color=color, label=f"r{level} · {19 * level} слоёв")
    gap = report["signed_spatial_temporal_interaction"]["O3_column_m2"]["signed_r4_minus_r8_by_step"]
    axes[1].plot(STEPS, [gap[f"{dt:g}"] / 1e16 for dt in STEPS], "D-", linewidth=2.2,
                 color="#6554a4", label="Q(r4,dt) − Q(r8,dt)")
    axes[0].set_ylabel("Q(r,dt) − Q(r,20 с), 10¹⁷ м⁻²")
    axes[1].set_ylabel("Подписанная высотная разность, 10¹⁶ м⁻²")
    axes[0].set_title("A. Временное изменение полного столба O₃", loc="left", weight="bold")
    axes[1].set_title("B. Разность двух сеток при том же dt", loc="left", weight="bold")
    for ax in axes:
        ax.legend(frameon=False, loc="best")
    figure.suptitle(banner, x=.055, y=.98, ha="left", fontsize=16, weight="bold")
    figure.text(.055, .065, "Большой общий временной сдвиг может сократиться в разности сеток. Масштабы осей двух панелей различаются.", color="#34445c")
    figure.text(.055, .025, "Это измеренные изменения численного решения, не строгие оценки ошибки и не наблюдательная валидация.", fontsize=9, color="#59677d")
    figure.tight_layout(rect=(.025, .105, .995, .91))
    ozone = figure_bytes(figure)
    plt.close(figure)

    figure, axes = plt.subplots(1, 2, figsize=(13.6, 8.5), sharey=True)
    figure.patch.set_facecolor("#f6f8fc")
    common = report["common_grid_ozone_budgets"]["dt2.5"]
    for panel_index, (ax, pair, label) in enumerate(zip(axes, ("r2_minus_r4", "r4_minus_r8"),
            ("r2 − r4: 38 − 76 слоёв", "r4 − r8: 76 − 152 слоёв"))):
        values = common[pair]
        edges = values["common_edges_m"]
        ticks = list(range(19))
        for phase, offset, color, phase_label in (("final", -.18, "#12677b", "Конечный O₃"),
                ("change_from_initial", .18, "#d49042", "Изменение относительно начального")):
            ax.barh([i + offset for i in ticks], [v / 1e17 for v in values[phase]["signed_coarse_minus_fine_m2"]],
                    height=.33, color=color, label=phase_label, zorder=3)
        ax.set_yticks(ticks, [f"{a / 1000:g}–{b / 1000:g}" for a, b in zip(edges, edges[1:])])
        ax.set_facecolor("white")
        ax.grid(axis="x", color="#e0e5ef", linewidth=.8)
        ax.axvline(0, color="#7b879a", linewidth=.9)
        ax.set_xlabel("Вклад ячейки: coarse − fine, 10¹⁷ м⁻²")
        ax.set_title(label, loc="left", weight="bold")
        retained = values["change_from_initial"]["retained_fraction_abs_net_over_l1"]
        ratio = values["change_from_initial"]["cancellation_ratio_l1_over_abs_net"]
        figure.text(.055 + panel_index * .5, .08,
                    f"Для изменения: L₁/|N| = {number(ratio, 4)}; |N|/L₁ = {number(retained, 4)}",
                    fontsize=9, color="#34445c")
    axes[0].set_ylabel("Общие высотные интервалы, км")
    handles, labels = axes[0].get_legend_handles_labels()
    figure.legend(handles, labels, frameon=False, fontsize=10, loc="upper center",
                  bbox_to_anchor=(.53, .88), ncol=2)
    figure.suptitle(banner + "\nПодписанные вклады O₃ по высоте · dt = 2,5 с", x=.055, y=.985,
                   ha="left", fontsize=16, weight="bold")
    figure.text(.055, .035, "Все 19 интервалов сохранены. Разнонаправленные вклады могут скрываться в малой разности полного столба.", fontsize=9, color="#59677d")
    figure.tight_layout(rect=(.02, .12, .995, .87))
    cells = figure_bytes(figure)
    plt.close(figure)
    return {f"time-height-ozone.{extension}": raw for extension, raw in ozone.items()} | {
        f"time-height-cell-budgets.{extension}": raw for extension, raw in cells.items()}


def build(directory, docs=DEFAULT_DOCS):
    directory, docs = Path(directory).resolve(), Path(docs).resolve()
    repo_path(directory)
    repo_path(docs)
    report_path = directory / "report.json"
    report, raw = read_report(report_path)
    figure_directory = directory / "figures"
    names = ("time-height-ozone.png", "time-height-ozone.svg", "time-height-cell-budgets.png",
             "time-height-cell-budgets.svg", "time-height-points.csv", "time-height-convergence.csv",
             "time-height-temporal-interaction.csv", "time-height-cell-budgets.csv", "document-receipt.json")
    targets = [docs, *(figure_directory / name for name in names)]
    if len(set(targets)) != len(targets) or any(path.exists() for path in targets):
        raise FileExistsError("Output already exists; documentation generation never overwrites retained evidence")
    points = point_rows(report)
    convergence = convergence_rows(report)
    interactions = interaction_rows(report)
    output = {figure_directory / name: value for name, value in figures(report).items()}
    output[figure_directory / "time-height-points.csv"] = csv_bytes(points)
    output[figure_directory / "time-height-convergence.csv"] = csv_bytes(convergence)
    output[figure_directory / "time-height-temporal-interaction.csv"] = csv_bytes(interactions)
    output[figure_directory / "time-height-cell-budgets.csv"] = csv_bytes(cell_rows(report))
    output[docs] = markdown(report, directory, figure_directory, points, convergence, interactions)
    if report_path.read_bytes() != raw:
        raise ValueError("Report changed during rendering")
    receipt = {"schema": "keum.atmosphere-time-height-documentation.v1",
        "report_sha256": report["report_sha256"], "input_report_bytes_sha256": sha(raw),
        "plan_sha256": report["plan_sha256"], "generator_sha256": sha(Path(__file__).read_bytes()),
        "input_report_path": repo_path(report_path),
        "output_sha256": {repo_path(path): sha(value) for path, value in output.items()},
        "new_solver_calls": 0, "scientific_analysis_recomputed": False,
        "synthetic_fixture": report.get("synthetic_fixture") is True,
        "presentation_scope": "A digest-bound presentation of report.json; full evidence verification is a separate command."}
    output[figure_directory / "document-receipt.json"] = (json.dumps(receipt, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
    # Render fully before writing. Every destination is then created exclusively;
    # a collision fails instead of replacing any retained output.
    for path, value in output.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(value)
    return receipt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--docs", type=Path, default=DEFAULT_DOCS)
    args = parser.parse_args(argv)
    print(json.dumps(build(args.directory, args.docs), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
