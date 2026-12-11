"""Build the follow-up tables/figures from complete, verified evidence only."""
from __future__ import annotations

import argparse
import csv
import io
import json
from pathlib import Path

from . import atmosphere_ode_controls as ode
from . import atmosphere_carbon_followup as carbon
from . import independent_ode_control_audit as independent
from . import atmosphere_transport_controls as transport
from . import atmosphere_ode_height_extension as height
from . import atmosphere_mc_repeats as monte_carlo


def write_csv(path, rows):
    with path.open("x", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def extended_figures(figures, h, m, plt):
    """Export all comparison values without silently dropping unvisited cells."""
    height_rows = []
    for metric, series in h["height_analysis"].items():
        reference = series["values"][-1]
        for level, value in zip(series["refinements"], series["values"]):
            height_rows.append({"metric": metric, "refinement": level,
                "layers": h["summaries"][height.controls.task_name(level)]["layers"],
                "value": value, "relative_to_finest": (value - reference) / reference})
    write_csv(figures / "height-four-grid-values.csv", height_rows)
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.5), constrained_layout=True)
    labels = {"surface_direct_W_m2": "Прямой поток", "surface_diffuse_W_m2": "Рассеянный поток",
              "O1D_column_m2": "Столб O(¹D)", "red_6300_R": "Свечение 630 нм"}
    for metric, label in labels.items():
        points = [row for row in height_rows if row["metric"] == metric]
        axes[0].plot(range(4), [100 * row["relative_to_finest"] for row in points],
                     marker="x" if metric == "red_6300_R" else "o", label=label,
                     linestyle="--" if metric == "red_6300_R" else "-", linewidth=1.5,
                     alpha=.75 if metric == "red_6300_R" else 1)
    ozone = [row for row in height_rows if row["metric"] == "O3_column_m2"]
    axes[1].plot(range(4), [1e6 * row["relative_to_finest"] for row in ozone],
                 marker="o", color="#a34439")
    for axis in axes:
        axis.set_xticks(range(4), [19, 38, 76, 152])
        axis.set_xlabel("Слоёв в колонне")
        axis.grid(alpha=.22)
        axis.axhline(0, color="#555555", linewidth=.7)
    axes[0].set(title="Отклонение от результата на 152 слоях", ylabel="Относительное изменение, %")
    axes[0].legend(frameon=False, fontsize=9)
    axes[1].set(title="O₃: критерий согласованности порядков не пройден", ylabel="Относительное изменение, ppm")
    fig.suptitle("Четыре сетки при dt = 2,5 с и chemistry_rtol = 10⁻⁸")
    fig.savefig(figures / "height-four-grid.png", dpi=180)
    fig.savefig(figures / "height-four-grid.svg", metadata={"Date": None})
    plt.close(fig)

    budget_rows = [{"category": name, **row} for name, row in m["budget_between_run_variation"].items()]
    write_csv(figures / "monte-carlo-budget-variation.csv", budget_rows)
    seed_rows = [{key: row[key] for key in (
        "photon_seed", "cloud_seed", "packets", "wall_seconds", "unvisited_cells",
        "median_relative_standard_error_sampled", "maximum_relative_standard_error_sampled",
        "equal_volume_voxel_mean_photon_flux")} for row in m["per_run"]]
    write_csv(figures / "monte-carlo-per-seed.csv", seed_rows)
    visited = m["voxel_between_run_variation"]["visited_run_count"]
    coverage = [[visited[a][0][z] for z in range(20)] for a in range(24)]
    voxel = m["voxel_between_run_variation"]
    voxel_rows = [{"azimuth_cell": a, "radial_cell": z, "visited_runs": coverage[a][z],
                  "mean_photon_flux": voxel["mean"][a][0][z],
                  "sample_sd": voxel["sample_sd"][a][0][z],
                  "relative_sample_sd_percent": (100 * voxel["sample_sd"][a][0][z] / voxel["mean"][a][0][z]
                                                 if voxel["mean"][a][0][z] else None),
                  "between_run_standard_error_of_mean": voxel["between_run_standard_error_of_mean"][a][0][z],
                  "rms_within_run_standard_error": voxel["rms_within_run_standard_error"][a][0][z]}
                 for a in range(24) for z in range(20)]
    write_csv(figures / "monte-carlo-all-480-cells.csv", voxel_rows)
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.7), constrained_layout=True)
    means = [row["equal_volume_voxel_mean_photon_flux"] for row in seed_rows]
    average = m["equal_volume_voxel_mean_between_run_variation"]
    axes[0].plot(range(4), means, "o", color="#226c88", markersize=7)
    axes[0].axhline(average["mean"], color="#226c88", label="Среднее четырёх запусков")
    axes[0].axhspan(average["mean"] - average["sample_sd"], average["mean"] + average["sample_sd"],
                    alpha=.14, color="#226c88", label="±1 выборочное SD запусков")
    axes[0].set_xticks(range(4), m["photon_seeds"])
    axes[0].set(xlabel="Seed фотонов", ylabel="Средний поток по сетке, фотон/(м²·с·нм)",
                title="Четыре полных реализации одного поля")
    axes[0].ticklabel_format(axis="y", style="sci", scilimits=(0, 0), useOffset=False)
    axes[0].legend(frameon=False, fontsize=8, loc="best")
    axes[0].grid(alpha=.22)
    relative_sd = [[100 * voxel["sample_sd"][a][0][z] / voxel["mean"][a][0][z]
                    if voxel["mean"][a][0][z] else float("nan") for z in range(20)] for a in range(24)]
    image = axes[1].imshow(relative_sd, origin="lower", aspect="auto", vmin=0, cmap="viridis")
    axes[1].set(xlabel="Индекс радиальной ячейки", ylabel="Индекс угловой ячейки",
                title="Межзапусковая вариация по всей сетке")
    fig.colorbar(image, ax=axes[1], label="Выборочное SD / среднее, %")
    fig.suptitle("Monte Carlo: 4 × 20 000 пакетов, одна фиксированная облачная сцена")
    fig.savefig(figures / "monte-carlo-four-seeds.png", dpi=180)
    fig.savefig(figures / "monte-carlo-four-seeds.svg", metadata={"Date": None})
    plt.close(fig)


def extended_sections(h, m, rawurl, mcurl):
    lines = ["", "## Завершённая серия четырёх сеток при rtol = 10⁻⁸", "",
        "К двум ранее выполненным расчётам на 76 и 152 слоях добавлены недостающие 19 и 38 слоёв. Четыре точки имеют одинаковые физические параметры, шаг связи 2,5 с и химический допуск 10⁻⁸. Два старших результата прочитаны по неизменным receipts; новый план фиксирует только два недостающих исполнения. Проверка и подготовка этой страницы не запускают решатель.", "",
        "| Показатель | Порядок на 19/38/76 слоях | Порядок на 38/76/152 слоях | Относительный разброс порядков | GCI тонкой пары, % | Совместный условный критерий |",
        "| --- | ---: | ---: | ---: | ---: | --- |"]
    for metric, row in h["height_analysis"].items():
        orders = [part["observed_order"] for part in row["triplets"]]
        lines.append(f"| `{metric}` | {orders[0]:.9g} | {orders[1]:.9g} | {row['order_spread_relative']:.9g} | "
                     f"{row['finest_estimate']['gci_percent']:.9g} | {'пройден' if row['conditional_convergence_gate_passed'] else '**не пройден**'} |")
    ozone = h["height_analysis"]["O3_column_m2"]
    lines.extend(["", f"Для O₃ разброс порядков равен **{ozone['order_spread_relative']:.9g}** при сохранённом пороге **0,25**. Малый GCI тонкой пары сам по себе не проходит второе обязательное условие. Общий флаг `conditional_height_gate_passed` остаётся `false`; старый отрицательный результат и его пороги сохранены. Остальные четыре показателя проходят только условные критерии данной одномерной серии.", "",
        f"Начальные столбы O₃ между четырьмя сетками различаются относительно не более чем на {h['initial_O3_relative_spread']:.8e}. Полные новые результаты, арифметические проверки и подписанные послойные разности на 19 общих ячейках находятся в отдельном отчёте. Согласие начального столба не доказывает сходимость конечного поля.", "",
        f"![Четырёхсеточная серия и сохранённый отрицательный критерий O3]({rawurl}/figures/height-four-grid.png)", "",
        "Все значения графика сохранены в `figures/height-four-grid-values.csv`. Отсчёт от тонкой сетки служит визуальным сравнением; тонкая сетка не объявляется точным решением.", "",
        "В проверке нового кода сохранён первоначальный неуспех синтетического теста. Исправлена только его синтетическая последовательность с плохо обусловленным почти нулевым разбросом порядков; физические поля, исторический аудитор, аналитический код опыта и пороги не изменены. Шесть итоговых тестов и повторная проверка четырёх полей прошли. Ограничение относительного сравнения крайне малых разбросов в прежнем аудиторе записано отдельно в `ode-height-extension/completion.json`.", "",
        "## Monte Carlo с четырьмя разными seed", "",
        f"Выполнены **{m['seed_count']} новых запуска**, суммарно **{m['total_packets']:,} пакетов**. Облачный seed остаётся 7; seed фотонов: " + ", ".join(map(str, m["photon_seeds"])) + ". Геометрия, освещение 550 нм, оптический callback и число пакетов 20 000 на запуск зафиксированы до первой траектории. Все четыре результата входят в отчёт, включая нулевые значения непосещённых ячеек.", "",
        "| Seed фотонов | Пакетов | Непосещённых ячеек из 480 | Медианная внутренняя относительная SE среди посещённых ячеек | Средний поток по всем 480 ячейкам |",
        "| ---: | ---: | ---: | ---: | ---: |"])
    for row in m["per_run"]:
        median = row["median_relative_standard_error_sampled"]
        rendered = "нет посещённых ячеек" if median is None else f"{100*median:.6g}%"
        lines.append(f"| {row['photon_seed']} | {row['packets']} | {row['unvisited_cells']} | {rendered} | {row['equal_volume_voxel_mean_photon_flux']:.9e} |")
    lines.extend(["", "Средний поток имеет единицы фотон/(м²·с·нм). Медиана SE относится только к ячейкам с ненулевым вкладом; число непосещённых ячеек показано явно. Неопределённость среднего всего поля вычисляется по четырём полным реализациям. Внутренние ошибки отдельных ячеек не складываются как независимые.", "",
        "| Категория баланса пакета | Средняя доля | Выборочное SD между запусками | SE среднего четырёх запусков | RMS внутренней SE одного запуска | SD / RMS SE |",
        "| --- | ---: | ---: | ---: | ---: | ---: |"])
    for name, row in m["budget_between_run_variation"].items():
        ratio = row["sd_over_rms_internal_error"]
        rendered = "не определено" if ratio is None else f"{ratio:.6g}"
        lines.append(f"| `{name}` | {row['mean']:.9g} | {row['sample_sd']:.6g} | {row['between_run_standard_error_of_mean']:.6g} | {row['rms_within_run_standard_error']:.6g} | {rendered} |")
    average = m["equal_volume_voxel_mean_between_run_variation"]
    lines.extend(["", f"Среднее всего поля: {average['mean']:.9e}; выборочное SD четырёх реализаций: {average['sample_sd']:.9e}; SE этого среднего: {average['between_run_standard_error_of_mean']:.9e}. Максимальный остаток замыкания одного пакета — {m['maximum_packet_closure_error']:.6g}; максимальное отклонение суммы категорий от единицы — {m['maximum_absolute_fraction_sum_residual']:.6g}.", "",
        f"![Разброс Monte Carlo для среднего поля и всех 480 ячеек]({rawurl}/figures/monte-carlo-four-seeds.png)", "",
        "Правая панель показывает выборочное SD четырёх запусков относительно их среднего в каждой ячейке. Все 480 ячеек имеют ненулевой вклад во всех четырёх реализациях; полная матрица посещения сохранена вместе с численными полями. Покрытие сетки не является достаточным условием малой статистической ошибки.", "",
        "SD использует делитель n−1; SE среднего равна SD/√4. Отношение SD к RMS внутренней SE — описательная диагностика. Четыре seed дают малую выборку вариации; новый порог приёмки, p-value, доказательство несмещённости или калибровки неопределённости не вводятся. Математическая независимость потоков PRNG не доказана. MYSTIC или другой независимый алгоритм переноса не запускался.", "",
        f"[Полный MC-отчёт]({mcurl}/report.json), планы, сцена, времена попыток, исходные поля и receipts сохраняются отдельно. В JSON представлены все 480 voxel-значений и 20 сферических слоёв. CSV этой страницы содержит все 480 ячеек и четыре seed, без отбора удачных реализаций.", ""])
    return lines


def build(directory, document, mc_directory):
    directory, document = Path(directory).resolve(), Path(document).resolve()
    if document.exists() or (directory / "figures").exists():
        raise ValueError("Preserve documents and figures; use new output paths")
    ode_verification = ode.verify(directory / "ode-controls")
    independent_verification = independent.audit(directory / "ode-controls")
    carbon_verification = carbon.verify(directory / "carbon")
    transport_verification = transport.verify(directory / "transport-controls")
    height_verification = height.verify(directory / "ode-height-extension")
    mc_directory = Path(mc_directory).resolve()
    mc_verification = monte_carlo.verify(mc_directory)
    o = ode.previous.checked_json(directory / "ode-controls", "report.json")
    c = ode.previous.checked_json(directory / "carbon", "report.json")
    t = ode.previous.checked_json(directory / "transport-controls", "report.json")
    h = ode.previous.checked_json(directory / "ode-height-extension", "report.json")
    m = monte_carlo.read(mc_directory / "report.json")
    history = ode.previous.checked_json(directory, "carbon-source-correction-history.json")
    figures = directory / "figures"
    figures.mkdir()
    rows = []
    for metric, value in o["tolerance_spatial_interaction"].items():
        rows.append({"metric": metric, **{key: item for key, item in value.items()
                    if not isinstance(item, bool)}})
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    (figures / "ode-spatial-sensitivity.csv").write_text(stream.getvalue())
    carbon_rows = [{"case": name, "species": species, "final_concentration_m3": value}
                   for name, result in c["final_carbon_concentrations_m3"].items()
                   for species, value in result.items()]
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=list(carbon_rows[0]))
    writer.writeheader()
    writer.writerows(carbon_rows)
    (figures / "carbon-final-concentrations.csv").write_text(stream.getvalue())
    transport_rows = [{"case": name, **{key: value for key, value in row.items()
                      if key != "analytic_references"}} for name, row in t["summaries"].items()]
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=list(transport_rows[0]))
    writer.writeheader()
    writer.writerows(transport_rows)
    (figures / "transport-error-norms.csv").write_text(stream.getvalue())

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10,
                         "axes.spines.top": False, "axes.spines.right": False,
                         "figure.facecolor": "#f6f8fb", "axes.facecolor": "white"})
    fig, axes = plt.subplots(1, 3, figsize=(13, 4), constrained_layout=True)
    for name, label, style in (("dark", "Темнота", "--"), ("light_half_step", "Освещение", "-")):
        value = ode.previous.checked_json(directory / "carbon", name + ".json")
        times = [row["time_s"] for row in value["history"]]
        for ax, species, scale in zip(axes, ("HCHO", "CO", "CO2"), (1e20, 1e19, 1e14)):
            ax.plot(times, [row["concentrations_m3"][species][0] / scale for row in value["history"]],
                    style, linewidth=2, label=label)
            ax.set(xlabel="Время, с", ylabel=f"{species}, {scale:.0e} молекул/м³")
            ax.grid(alpha=.2)
    axes[0].legend(frameon=False)
    fig.suptitle("Синтетический углеродный box: 298 K, 1 бар, полоса HCHO 240–360 нм", fontsize=12)
    fig.savefig(figures / "carbon-trajectories.png", dpi=170)
    fig.savefig(figures / "carbon-trajectories.svg", metadata={"Date": None})
    plt.close(fig)
    extended_figures(figures, h, m, plt)

    url = "https://github.com/kotenev/keum-3d-vr/blob/main/" + directory.relative_to(ode.ROOT).as_posix()
    rawurl = "https://raw.githubusercontent.com/kotenev/keum-3d-vr/main/" + directory.relative_to(ode.ROOT).as_posix()
    lines = ["# Атмосфера: четыре сетки, углеродная фотохимия и повторы Monte Carlo", "",
        "## Что выполнено", "",
        "Для прежней атмосферной задачи выполнены два новых расчёта при `dt=2,5 с`: 76 и 152 слоя, `chemistry_rtol=1e-8`. Они сопоставлены с двумя проверенными архивными расчётами при `1e-7`. Менялся только относительный допуск химического решателя. Параметры, исходники, начальные поля, 1201 спектральный узел, два потока и абсолютный допуск сохранены.", "",
        "Отдельный углеродный исследовательский box расширен на восемь каналов: окисление CO, обе ветви CH₃O₂+HO₂, две ветви самореакции CH₃O₂ и два канала фотолиза HCHO. В механизме 31 частица и 89 реакций. Добавлено поглощение HCHO и зависимость среднего фотолиза от его столба в однородном слое.", "",
        "Также выполнены восемь коротких компонентных опытов конечного объёма с точным косинусным решением: четыре пространственных и четыре временных уровня. Они проверяют действующий оператор переноса отдельно от атмосферной химии.", "",
        "Затем отдельным неизменяемым планом дополнена высотная серия до 19/38/76/152 слоёв при том же химическом допуске 10⁻⁸. Для фиксированной облачной сцены выполнены четыре Monte Carlo-запуска с разными seed фотонов, по 20 000 пакетов каждый. Ни одна из новых серий не заменяет прежние результаты.", "",
        "Исторические отрицательные результаты высотной сходимости O₃ сохранены. Новые контроли измеряют чувствительность; полная атмосферная фотохимия и наблюдательная точность не установлены.", "",
        "## Химический допуск на тонком временном шаге", "",
        "В таблице G — подписанная пространственная разность Q(r4)−Q(r8), δQ — значение при `1e-8` минус значение при `1e-7`. Отношения нормированы на |G| при `1e-7`; они не являются долей полной ошибки. Общий сдвиг двух сеток может сокращаться при вычитании.", "",
        "| Показатель | G при 1e-7 | G при 1e-8 | δQ(r4)/∣G∣, % | δQ(r8)/∣G∣, % | δG/∣G∣, % |",
        "| --- | ---: | ---: | ---: | ---: | ---: |"]
    def percent(numerator, denominator):
        return "не определено" if denominator == 0 else f"{100*numerator/denominator:.8g}"
    for metric, value in o["tolerance_spatial_interaction"].items():
        d = value["absolute_nominal_spatial_gap"]
        lines.append(f"| `{metric}` | {value['signed_spatial_gap_nominal']:.10e} | {value['signed_spatial_gap_tight']:.10e} | "
                     f"{percent(value['coarse_grid_tolerance_shift'], d)} | {percent(value['fine_grid_tolerance_shift'], d)} | "
                     f"{percent(value['spatial_gap_shift'], d)} |")
    lines.extend(["", "Полные показатели, начальные поля, принятые BDF/Radau-попытки, проекции отрицательных плотностей и послойные бюджеты O₃ сохраняются в исходных результатах и отчёте. Две величины rtol не дают строгой границы ODE-ошибки. Последующее дополнение до четырёх сеток сохранено в отдельном плане и отчёте ниже; исходный двухсеточный отчёт не заменён.", "",
        "Дополнительный независимый аудитор использует только стандартную библиотеку Python, читает четыре полных результата и заново интегрирует пять показателей. Он не импортирует физические решатели или код кампании. Подписанные разности четырёх значений и 19 общих ячеек O₃ дополнительно проверены с 80-значной арифметикой Decimal. Это контроль происхождения и арифметики сохранённых полей, а не независимый физический эксперимент.", "",
        "Методические основания разделения пространственных, временных и итерационных ошибок: [NASA/NPARC: verification assessment](https://www.grc.nasa.gov/www/wind/valid/tutorial/verassess.html) и [temporal convergence](https://www.grc.nasa.gov/www/wind/valid/tutorial/tempconv.html). Численные пороги старого проекта сохранены; NASA не устанавливает их конкретные значения.", "",
        "## Конечный объём и фактический временной порядок переноса", "",
        "Проверен существующий `dynamics.diffuse_column` на однородной колонне с закрытыми границами: длина 1 м, K=0,1 м²/с, фон 10²⁰ м⁻³, время 0,4 с. Начальное отношение примеси — `10⁻⁶ + 2·10⁻⁷ cos(πz/L)`. В ячейки передаются точные интегральные средние косинуса, а не значения в центрах. Методические основания конечного объёма: [NIST FiPy](https://pages.nist.gov/fipy/en/stable/numerical/discret.html); FiPy в расчётах не используется.", "",
        "Для постоянного фона точное решение имеет множитель `exp[−K(π/L)²t]`. Дискретная пространственная мода имеет собственное число `λh=4 sin²(π/2N)/h²`. После m макрошагов из двух Backward Euler half-step точный множитель дискретной схемы — `(1+K·λh·dt/2)^(−2m)`.", "",
        "В пространственной серии 16/32/64/128 ячеек шаг фиксирован на 0,0125 с. Сравнение проводится с той же временной формулой, применённой к непрерывному собственному числу `(π/L)²`; таким образом отдельно измеряется пространственная составляющая. Во временной серии 0,1/0,05/0,025/0,0125 с фиксированы 256 ячеек, а эталоном служит непрерывная по времени дискретная мода `exp(−K·λh·t)`. Это отделение ошибок не является совместной оценкой полной атмосферной задачи.", "",
        "| Уточнение | Наблюдаемые порядки трёх соседних пар |",
        "| --- | --- |",
        "| Пространство | " + ", ".join(f"{v:.9f}" for v in t["observed_orders"]["spatial"]) + " |",
        "| Время | " + ", ".join(f"{v:.9f}" for v in t["observed_orders"]["temporal"]) + " |", "",
        f"Максимальное нормированное RMS-отличие реальных 376 вызовов переноса от точного решения полной дискретной схемы — {t['maximum_relative_rms_vs_fully_discrete_reference']:.8e}; максимальный относительный остаток столба — {t['maximum_absolute_relative_column_drift']:.8e}. Подтверждён первый временной порядок этого компонентного случая: два Backward Euler half-step не превращаются во второй порядок из-за слова Strang в диагностике. Оператор и исторические критерии не изменены.", "",
        "## Новые физические процессы в углеродном box", "",
        "| Процесс | Реализация и первоисточник |",
        "| --- | --- |",
        "| CO + OH → CO₂ + H | Два слагаемых одного коэффициента: нулевое давление и вклад столкновений. IUPAC II.A2.12, с.3693–3694. Для сухого воздуха используется явное приближение равной эффективности N₂/O₂, рассмотренное Rolletter et al.2025, §3.1. |",
        "| CH₃O₂ + HO₂ | Раздельные каналы CH₃OOH+O₂ и HCHO+H₂O+O₂; общий коэффициент и ветвление из II.A2a.53, с.3770. |",
        "| CH₃O₂ + CH₃O₂ | Раздельные каналы CH₃OH+HCHO+O₂ и 2CH₃O+O₂; стехиометрический расход двух радикалов на событие. II.A6.139, с.3914–3916. |",
        "| HCHO + фотон | H+HCO либо H₂+CO. 150 значений сечения на 1-нм интервалах и 26 узлов квантовых выходов; реализована общая область 240–360 нм. II.A8.197, с.3994–3998. |", "",
        "Источники: [Atkinson et al., 2006, полный первичный обзор](https://acp.copernicus.org/articles/6/3625/2006/acp-6-3625-2006.pdf) и [Rolletter et al., 2025, измерения реакции CO+OH](https://acp.copernicus.org/articles/25/3481/2025/). Это версия механизма с явно выбранными оценками 2006 года; она не обозначается как последняя полная рекомендация IUPAC.", "",
        "Таблица сечений прочитана как средние значения внутри 1-нм интервалов. Квадратура разбивается на всех границах интервалов, узлах спектра и квантовых выходов; двухточечная формула Гаусса интегрирует выбранное полиномиальное представление. Это устраняет размазывание границ таблицы, но не восстанавливает отсутствующую тонкую спектральную структуру.", "",
        "Для однородного слоя средний поток умножается на `(1−exp(−τ))/τ`, вычисляемый устойчиво через `expm1`. При τ=0 используется предел 1. По каждому каналу проверяется равенство числа поглощённых фотонов с учётом квантового выхода произведению `J × столб HCHO`. Код отклоняет давление и температуру вне точно заданных 298 K и 1 бар; экстраполяция квантовых выходов не выполняется.", "",
        "### Фактические контрольные расчёты", "",
        "Синтетический спектр — постоянные 10¹⁷ фотонов/(м²·с·нм) в полосе 240–360 нм; начальные концентрации и слой 1000 м зафиксированы до расчётов. Выполнены четыре сценария длительностью 600 с: темнота, освещение при rtol=1e-6 и 1e-8 с шагом 20 с, освещение при rtol=1e-8 с шагом 10 с. Это контролируемый численный опыт, не запись атмосферных наблюдений.", "",
        f"![Углеродный box: фактические траектории]({rawurl}/figures/carbon-trajectories.png)", "",
        "| Контроль | Фактическое значение |",
        "| --- | ---: |",
        f"| Максимальная чувствительность конечных углеродных частиц к rtol | {100*max(c['sensitivity_by_carbon_species']['rtol'].values()):.8g}% |",
        f"| Максимальная чувствительность к шагу связи 20→10 с | {100*max(c['sensitivity_by_carbon_species']['coupling_step'].values()):.8g}% |",
        f"| Максимальный относительный остаток атомного бюджета | {max(c['maximum_relative_element_drift'].values()):.8e} |",
        f"| Максимальный относительный остаток фотонного бюджета | {max(c['maximum_photon_balance_residual'].values()):.8e} |",
        f"| Повторы отклонённых BDF/Radau-попыток | {sum(c['retry_count'].values())} |", "",
        "Чувствительность каждой частицы нормирована на максимум её двух сравниваемых концентраций с нижним масштабом 1 молекула/м³. Поэтому показатели крайне малых радикальных концентраций не следует трактовать как относительную неопределённость физического измерения.", "",
        f"Первоначальные четыре расчёта с вкладом только N₂, повтор после исправления переносимости проверки, версия с N₂-эквивалентным воздухом и повтор после исправления проверки комплексных входов сохранены раздельно. Четыре конечных сценария не означают только четыре исполнения: журнал происхождения содержит все {history['physical_box_executions_all_stages']} исполнений углеродного box. Повторные исполнения не объявляются независимыми экспериментами.", "",
        "## Проверки и границы", "",
        "Тесты сравнивают окисление CO и самореакцию метилперокси с независимыми аналитическими решениями, оба канала фотолиза — с экспоненциальным распадом, спектральный интеграл — с независимой адаптивной квадратурой. Проверены атомная стехиометрия, тёмный предел, самопоглощение, фотонный баланс, отклонение недопустимых входов, повреждённых файлов и подменённых параметров. Все архивные хеши проверяются точно; для повторной арифметики фотонного и атомного бюджета разрешён документированный допуск округления binary64.", ""])
    lines.extend(["- " + value for value in (
        "Высотная сходимость O₃ и полная многомерная сходимость атмосферного решателя остаются неподтверждёнными.",
        "Углеродный box подключается отдельно. Рабочая атмосферная сеть и исторические численные результаты не подменены.",
        "В данном box освещение действует только через HCHO; остальные фотолизные каналы явно выключены. Поэтому опыт не является моделью полного солнечного облучения атмосферы.",
        "CH₃OH и CH₃OOH остаются конечными резервуарами; их фотолиз и окисление, полная VOC-сеть, нитратные ветви, галогены, сера, водные и гетерогенные реакции не реализованы.",
        "Однородный слой не решает многократное рассеяние, перенос по высоте или тепловой баланс.",
        "Численные проверки не подтверждают альтернативную геометрию Земли и не заменяют внешние измерения.")])
    mcurl = "https://github.com/kotenev/keum-3d-vr/blob/main/data/atmosphere_mc_repeats_2026-12-11"
    lines.extend(extended_sections(h, m, rawurl, mcurl))
    lines.extend(["", "## Воспроизведение", "", "```bash",
        "OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m research_tools.atmosphere_ode_controls verify \\",
        "  --directory data/atmosphere_followup_2026-12-11/ode-controls",
        "OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m research_tools.atmosphere_carbon_followup verify \\",
        "  --directory data/atmosphere_followup_2026-12-11/carbon",
        "python -S -m research_tools.independent_ode_control_audit \\",
        "  --directory data/atmosphere_followup_2026-12-11/ode-controls",
        "OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m research_tools.atmosphere_transport_controls verify \\",
        "  --directory data/atmosphere_followup_2026-12-11/transport-controls",
        "OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m research_tools.atmosphere_ode_height_extension verify \\",
        "  --directory data/atmosphere_followup_2026-12-11/ode-height-extension",
        "OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m research_tools.atmosphere_mc_repeats verify \\",
        "  --directory data/atmosphere_mc_repeats_2026-12-11",
        "python -m unittest research_tools.test_atmosphere_ode_controls \\",
        "  research_tools.test_atmosphere_carbon_followup research_tools.test_independent_ode_control_audit \\",
        "  research_tools.test_atmosphere_transport_controls \\",
        "  research_tools.test_atmosphere_ode_height_extension research_tools.test_atmosphere_mc_repeats -v",
        "```", "", "Команды `verify` читают полные результаты и не запускают решатели. Новые исполнения требуют отдельных пустых каталогов; сохранённые результаты не перезаписываются.", "",
        f"[ODE-план]({url}/ode-controls/plan.json) · [ODE-отчёт]({url}/ode-controls/report.json) · [Углеродный план]({url}/carbon/plan.json) · [Углеродный отчёт]({url}/carbon/report.json) · [Контроль переноса]({url}/transport-controls/report.json) · [История изменения CO]({url}/carbon-source-correction-history.json)", "",
        f"ODE report SHA-256: `{o['report_sha256']}`. Carbon report SHA-256: `{c['report_sha256']}`.", "",
        f"Four-grid report SHA-256: `{h['report_sha256']}`. Monte Carlo report SHA-256: `{m['report_sha256']}`.", "",
        f"[Четырёхсеточный отчёт]({url}/ode-height-extension/report.json) · [Monte Carlo]({mcurl}/report.json) · [CSV, PNG, SVG и manifest]({url}/figures)", ""])
    document.parent.mkdir(parents=True, exist_ok=True)
    document.write_text("\n".join(lines))
    manifest = {path.name: ode.sha(path.read_bytes()) for path in figures.iterdir() if path.is_file()}
    ode.write_new(figures / "manifest.json", {"schema": "keum.atmosphere-followup-figures.v1",
                  "generator_sha256": ode.sha(Path(__file__).read_bytes()), "files_sha256": manifest,
                  "document_sha256": ode.sha(document.read_bytes()),
                  "source_reports": {"ode": o["report_sha256"], "carbon": c["report_sha256"], "transport": t["report_sha256"],
                                     "height": h["report_sha256"], "monte_carlo": m["report_sha256"]},
                  "verification": {"ode": ode_verification, "carbon": carbon_verification,
                                   "independent_ode": independent_verification,
                                   "transport": transport_verification, "height": height_verification,
                                   "monte_carlo": mc_verification}})
    return {"document": str(document), "figures": len(manifest)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--document", required=True, type=Path)
    parser.add_argument("--mc-directory", type=Path,
                        default=ode.ROOT / "data/atmosphere_mc_repeats_2026-12-11")
    args = parser.parse_args(argv)
    print(json.dumps(build(args.directory, args.document, args.mc_directory)))


if __name__ == "__main__":
    main()
