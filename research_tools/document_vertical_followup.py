"""Write the Russian follow-up report from verified, retained numerical evidence."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from .atmosphere_vertical_followup import canonical

ROOT = Path(__file__).resolve().parents[1]
NAMES = {
    "surface_direct_W_m2": "Прямой поток",
    "surface_diffuse_W_m2": "Рассеянный поток",
    "O3_column_m2": "Столб O₃",
    "O1D_column_m2": "Столб O(¹D)",
    "red_6300_R": "Линия 630 нм",
}
SOURCE_COMMIT = "b7b77e10789cea19f4f576da17ea2cf267935ad1"


def fmt(value, digits=6):
    return "—" if value is None else f"{value:.{digits}f}"


def write(directory):
    raw_report = (directory / "report.json").read_bytes()
    report = json.loads(raw_report)
    verified = json.loads((directory / "verification-reanalysis.json").read_bytes())
    if (not verified["verification_passed"]
            or report["plan_sha256"] != verified["execution_plan_sha256"]
            or hashlib.sha256(raw_report).hexdigest() != verified["original_report_sha256"]
            or canonical({k: v for k, v in verified.items() if k != "verification_sha256"})
                != verified["verification_sha256"]):
        raise ValueError("A successful audit of this exact report is required")
    ozone_time_percent = [
        100 * row["absolute_changes"]["combined_baseline_to_dt5_tight_rtol"]
        / report["summaries"][f"conservative_r{row['vertical_refinement']}"]["metrics"]["O3_column_m2"]
        for row in report["time_and_chemistry_controls"]["O3_column_m2"]["controls"]
    ]
    gallery_parity = json.loads((directory / "validation/legacy-gallery-physical-comparison-final.json").read_bytes())
    if (not gallery_parity["exact_scalar_values_equal"]
            or gallery_parity["recomputed_gallery_sha256"]
                != hashlib.sha256((ROOT / "demos/atmosphere-gallery.json").read_bytes()).hexdigest()):
        raise ValueError("An exact comparison of the current recomputed gallery is required")
    gallery_numbers = f"{gallery_parity['counts']['numerical_scalars']:,}".replace(",", " ")
    gallery_other = f"{gallery_parity['counts']['other_scalars']:,}".replace(",", " ")
    lines = [
        "# KEUM: исправление проекции профиля и проверка высотной сходимости", "",
        "Дополнение от 9 декабря 2026 года к [сохранённому пакету 2.2](../atmosphere_v22_2026-12-09/README.md). "
        "Немонотонность начального столба озона локализована в инициализации; добавлена точная консервативная проекция. "
        "Результат нового связанного опыта проверен отдельно от исправления кода и от исторической спектральной серии.", "",
        "## Фактический результат", "",
        f"Выполнены **{report['new_coupled_runs']} новых связанных расчётов**: воспроизведение legacy-базы, четыре высотных уровня "
        "консервативного режима и шесть временных/химических контролей. Дополнительно заново рассчитаны семь прежних "
        "сценариев галереи, пять опытов серии проверки разрешения (база и четыре уточнения) "
        "и пространственный пакет с 20 000 фотонных историй. "
        "Итого — 23 новых связанных атмосферных расчёта; пространственная задача учитывается отдельно.", "",
        f"**Общий условный высотный критерий: {'пройден' if report['conditional_height_gate_passed'] else 'НЕ пройден'}.** "
        f"Исходный критерий чувствительности относительно самой грубой сетки: "
        f"{'пройден' if report['coarse_relative_sensitivity_gate_passed'] else 'НЕ пройден'}. "
        "Эти два критерия различаются. Их отрицательные результаты сохранены; пороги не изменены.", "",
        "![Изменение начального столба озона и рассеянного потока](figures/vertical-conservation.png)", "",
        "## Подтверждённая причина и исправление", "",
        "Прежний код вычислял положительные концентрации по кусочно log-linear профилю AFGL в центре каждого слоя, "
        "а затем умножал их на толщину слоя. При изменении сетки слои по-разному пересекали исходные узлы. "
        "Поэтому даже до запуска химии изменялся интегральный столб одного и того же заданного профиля.", "",
        "Для O₃ исходные ошибки интеграла на уровнях 1/2/4/8 составляли примерно −0,577949%, +0,225055%, "
        "+0,014260% и −0,016204%. Новый режим интегрирует каждый исходный log-linear сегмент точно и делит "
        "сумму интегралов на толщину слоя. Аэрозоль получает точные средние экспоненциального профиля и нормировку "
        "на объявленной высотной области. Сохраняются интегральные столбы заданного интерполянта, а не утверждается "
        "отсутствие ошибки в самой климатологии.", "",
        f"Фактический начальный столб O₃ нового опыта — около "
        f"**{report['summaries']['conservative_r8']['initial_species_columns_m2']['O3']:.12e} м⁻²**; "
        f"его максимальное относительное различие между сетками — "
        f"**{report['initial_column_relative_spread']['O3']:.3e}**. "
        "Независимые проверки использовали 70-разрядные Decimal-первообразные, постоянные и почти постоянные профили, "
        "контраст плотностей 1e−200…1e200, пересечение нескольких узлов и локальное равенство интеграла coarse cell сумме refined cells.", "",
        "Температура и диагностическое давление остаются заданными значениями в центре слоя. Это явно отражено "
        "в метаданных: усреднение плотностей не замыкает тепловую или гидростатическую модель. Нелинейные скорости "
        "химии и температурно зависимое поглощение требуют самостоятельной проверки разрешения.", "",
        "## Четыре уровня при прежних критериях", "",
        "Параметры повторяют сохранённый короткий ясный опыт: 20 секунд, шаг связи 20 секунд, высота Солнца 35°, "
        "два потока, 1201 спектральный узел, source_adaptive с допуском представления источника 2%, без внешнего O₂-экрана. "
        "Изменена только явно выбранная политика проекции профиля. Высотные уровни 1/2/4/8 дают 19/38/76/152 слоя.", "",
        "| Показатель | Порядок 1/2/4 | Порядок 2/4/8 | Fine-grid GCI, % | Прежний условный критерий |",
        "|---|---:|---:|---:|---|",
    ]
    for metric, row in report["conservative_height_analysis"].items():
        orders = [t["observed_order"] for t in row["triplets"]]
        while len(orders) < 2:
            orders.append(None)
        estimate = row["finest_estimate"]
        lines.append(f"| {NAMES[metric]} | {fmt(orders[0])} | {fmt(orders[1])} | "
                     f"{fmt(estimate['gci_percent'] if estimate else None)} | "
                     f"{'Пройден' if row['conditional_convergence_gate_passed'] else 'Не пройден: ' + row['reason']} |")
    lines += [
        "", "Прежние требования сохранены: минимум четыре уровня, положительный порядок, согласие двух оценок "
        "порядка в пределах 25% от большей и fine-grid GCI не выше 5% с коэффициентом 1,25. "
        "Порог согласия порядков — диагностическое правило проекта, а не норматив NASA. "
        "Методические основания: [NASA/NPARC, grid convergence](https://www.grc.nasa.gov/www/wind/valid/tutorial/spatconv.html).", "",
        "Для рассеянного потока прежние оценки 1,098404 и 1,941927 стали согласованными. "
        "Столб O₃ теперь меняется монотонно, но последние разности не подтверждают положительный устойчивый порядок. "
        "Отсутствующую GCI-оценку для O₃ нельзя заменять нулём или трактовать как доказанную малую полную ошибку.", "",
        "В принятом механизме излучение 630 нм пропорционально населённости O(¹D). Поэтому одинаковые порядки "
        "и GCI для этих двух выходов не являются двумя независимыми подтверждениями модели.", "",
        f"Отдельный исходный тест чувствительности относительно самой грубой сетки также остаётся отрицательным: "
        f"для O(¹D) и линии 630 нм изменение достигает "
        f"{100 * max(report['coarse_relative_sensitivity']['O1D_column_m2']):.6f}% при прежнем пороге 5%. "
        "Причина отрицательного статуса этого теста отличается от отсутствия устойчивого порядка для O₃.", "",
        "## Временной шаг и допуск химии", "",
        "На уровнях 4 и 8 выполнены отдельные расчёты с chemistry_rtol=1e−7 и шагами связи 20, 10 и 5 секунд. "
        "В таблице изменения нормированы на разность между высотными уровнями 4 и 8 исходной консервативной серии. "
        "Это измеренная чувствительность, не строгая верхняя граница ошибки и не новый критерий приёмки.", "",
        "| Показатель | Слоёв | Изменение rtol 1e−5 → 1e−7 / высотная разность | Изменение dt 20 → 5 с при tight rtol / высотная разность | Полное смещение baseline → tight dt5 / высотная разность |",
        "|---|---:|---:|---:|---:|",
    ]
    for metric, value in report["time_and_chemistry_controls"].items():
        for row in value["controls"]:
            ratio = row["relative_to_r4_r8_spatial_difference"]
            lines.append(f"| {NAMES[metric]} | {19 * row['vertical_refinement']} | "
                         f"{fmt(ratio['chemistry_rtol_1e-5_to_1e-7'])} | "
                         f"{fmt(ratio['coupling_dt20_to5_at_tight_rtol'])} | "
                         f"{fmt(ratio['combined_baseline_to_dt5_tight_rtol'])} |")
    lines += [
        "", f"Большое отношение для O₃ возникает при сравнении с очень малой высотной разностью. "
        f"Полное смещение baseline → tight dt5 составляет только {ozone_time_percent[0]:.8f}% столба на 76 слоях "
        f"и {ozone_time_percent[1]:.8f}% на 152 слоях. Временное разрешение поэтому существенно для интерпретации "
        "наблюдаемого пространственного порядка в этом опыте. "
        "Оно само по себе не доказывает единственную причину несогласованных пространственных порядков: общая временная "
        "ошибка может частично сокращаться при сравнении сеток. Следующий необходимый расчёт — расширенная временная "
        "серия с четвёртым уровнем (2,5 секунды) на фиксированной тонкой пространственной сетке и последующая "
        "высотная серия при контролируемой временной ошибке. "
        "Общие рекомендации: [NASA temporal convergence](https://www.grc.nasa.gov/www/wind/valid/tutorial/tempconv.html) и "
        "[NASA verification assessment](https://www.grc.nasa.gov/www/wind/valid/tutorial/verassess.html).", "",
        "## Совместимость и повторный анализ", "",
        f"Новый legacy-расчёт совпал с исходной базой: **{'да' if report['legacy_parity']['identical'] else 'нет'}**. "
        "Исключены только source_binding и фактическое wall-clock время. Runtime и все научные поля остаются проверяемыми. "
        "Пересчитанная legacy-галерея также сравнивается отдельно с сохранённым пакетом; её согласованность не является "
        "научной приёмкой консервативного режима.", "",
        "Первоначальный reader не проверял дублирующий SHA источника в receipt, хотя авторитетная привязка полного result "
        "проверялась. Это обнаружено независимым отрицательным тестом. Исполненный runner и план сохранены; reader затем "
        "усилен, а отдельный read-only аудитор повторно проверяет все результаты, служебные поля и научные сводки. "
        "Архивный Python не исполняется, новые решатели не запускаются, исходный отчёт не переписывается.", "",
        "При первой публикации CI обнаружил самостоятельную ошибку упаковки: JSON галереи сохранялся с сортировкой ключей, "
        "а HTML создавался из ещё не сериализованного словаря. Поэтому сохранённый HTML не совпадал с повторной сборкой "
        "из фактического JSON. Исправлен порядок сборки: HTML теперь создаётся из заново прочитанных сериализованных данных. "
        "Все 13 расчётных checkpoints сохранены; повторная упаковка выполнена с запрещёнными вызовами решателей. "
        "Исходный неуспех CI и прежний HTML сохранены отдельно. "
        "[Проверяемая повторная упаковка](recomputed-gallery/assembly-repair.json) не подменяет первоначальный расчёт.", "",
        "Следующий CI выявил непереносимое требование побитового равенства повторных интегралов архивных полей. "
        "В контролируемых процессах OpenBLAS Haswell воспроизвёл показанное в CI изменение интеграла O₃ на один ULP "
        "(относительно 1,663e−16); структура, метаданные и послойные поля совпали точно. "
        "Изменена только тестовая проверка пяти положительных интегралов: допустимое округление определяется "
        "числом операций и точностью binary64, без абсолютного допуска. Разность и процент в каждом отчёте "
        "должны точно следовать из его собственных исходных интегралов. Хеши архивов, научные критерии и "
        "производственные алгоритмы не менялись. Полный CI diff был обрезан, а выбранное CI ядро не записано; "
        "контролируемый опыт устанавливает воспроизводимый механизм и совпадение показанных чисел. "
        "[Исходный неуспех и доказательства переносимости](ci-portability/README.md) сохранены отдельно.", "",
        "Независимые численные пробы: [полный отчёт](validation/independent/probe-results-final.json). "
        "Совместимость пересчитанной галереи: "
        "[точное сравнение научных значений](validation/legacy-gallery-physical-comparison-final.json). "
        f"Второй отчёт проверяет {gallery_numbers} числовых "
        f"и {gallery_other} других скалярных значений; различий нет.", "",
        f"Исполненный source checkpoint: [{SOURCE_COMMIT[:7]}](https://github.com/kotenev/keum-3d-vr/commit/{SOURCE_COMMIT}). "
        f"Source binding: `{report['source_binding_sha256']}`. План: `{report['plan_sha256']}`.", "",
        "Проверить сохранённые результаты без физических расчётов:", "",
        "```bash", "OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m research_tools.verify_atmosphere_vertical_followup \\",
        "  --directory data/atmosphere_vertical_followup_2026-12-09 --check-only", "```", "",
        "Воспроизвести новую серию на текущих исходниках, сохраняя собственный новый план:", "",
        "```bash", "python -m research_tools.atmosphere_vertical_followup prepare --directory build/new-vertical-study",
        "OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m research_tools.atmosphere_vertical_followup run \\",
        "  --directory build/new-vertical-study --workers 2",
        "python -m research_tools.atmosphere_vertical_followup analyze --directory build/new-vertical-study", "```", "",
        "Использование нового режима в одном опыте: добавить `\"vertical_profile_policy\": \"conservative\"` "
        "в JSON-конфигурацию и передать её через `python -m labs.concave.advanced run --config ...`. "
        "По умолчанию сохраняется legacy_midpoint; прежние архивные параметры не получают новую физическую интерпретацию.", "",
        "## Остающиеся ограничения", "",
        "Общая сходимость атмосферы и наблюдательная точность не установлены. Спектральная серия версии 2.2 остаётся "
        "успешной именно в своей исходной постановке; в новой высотной серии спектр фиксирован. Не выполнена новая "
        "совместная оценка спектральной, угловой, высотной и временной ошибок для всех режимов. Температура, плотность фона "
        "и аэрозоли заданы; механизм химии, геометрия диффузного переноса, неразрешённые линии и реальные измеренные "
        "профили требуют дальнейших исследований. Никакого доказательства альтернативной космологии из этих тестов не следует.", "",
        "Машинные источники: [исходный отчёт](report.json), [строгая повторная проверка](verification-reanalysis.json), "
        "[план](plan.json), [receipts](receipts/), [полные результаты](results/), "
        "[первоначальная ошибка CI](ci-initial/receipt.json).", "",
    ]
    (directory / "README.md").write_text("\n".join(lines))
    article = "\n".join(lines).replace("(../atmosphere_v22_2026-12-09/README.md)",
        "(https://github.com/kotenev/keum-3d-vr/blob/main/data/atmosphere_v22_2026-12-09/README.md)")
    article = article.replace("(figures/vertical-conservation.png)", "(../assets/atmosphere-vertical-conservation.png)")
    for path in ("report.json", "verification-reanalysis.json", "plan.json", "receipts/", "results/", "ci-initial/receipt.json",
                 "recomputed-gallery/assembly-repair.json", "validation/independent/probe-results-final.json",
                 "validation/legacy-gallery-physical-comparison-final.json", "ci-portability/README.md"):
        kind = "tree" if path.endswith("/") else "blob"
        article = article.replace(f"({path})", f"(https://github.com/kotenev/keum-3d-vr/{kind}/main/data/atmosphere_vertical_followup_2026-12-09/{path})")
    (ROOT / "mkdocs/models/atmosphere-vertical-followup-2026-12-09.md").write_text(article)
    (ROOT / "mkdocs/assets/atmosphere-vertical-conservation.png").write_bytes(
        (directory / "figures/vertical-conservation.png").read_bytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args()
    write(args.directory)
