# CI portability evidence / Переносимость проверки CI

## Русский

Этот пакет сохраняет исходный неудачный GitHub CI и контролируемое воспроизведение различий округления. Исходные журналы, ZIP, результаты и конфигурации скопированы побайтно; прежние отчёты, планы, физические критерии и production-код сохранены.

**Исходный CI:** [workflow 48375020122](https://github.com/kotenev/keum-3d-vr/actions/runs/48375020122), job `148557266488`, head `90b9f5819502068efae41169f80706fbd4b52a4e`. Advanced: **229 passed**, без пропусков. Research: **241 passed + 1 failure из 242**, без пропусков. Падает точное равенство повторно интегрированных чисел архивному `archive_comparison`. Node, legacy-concave и браузерный шаг не запускались после этой ошибки; HTML preflight и реальный API этим запуском не проверены. Установка Chromium прошла успешно. Артефакт с названием browser-evidence содержит только два unittest-журнала.

**Контролируемый опыт:** три независимых subprocess, одинаковые данные и версии Python/NumPy/SciPy, OpenBLAS 0.3.30, один поток. Менялся только выбор допустимого ядра OpenBLAS; поддержка CPU и фактическое ядро проверены. SkylakeX даёт точное совпадение с архивом; Nehalem меняет 3 поля; Haswell — 6. Все изменения ограничены итоговыми метриками: исходные интегральные значения меняются максимум на **1 ULP**, затем меняются вычисленные из них разности и проценты. Все поля вне `metrics` совпадают точно; проверены 384 числовых и 68 остальных скалярных полей.

Haswell воспроизводит обе показанные в CI величины O₃:

| Поле | Архив | Haswell / показанное CI |
|---|---:|---:|
| Refined O₃ column, m⁻² | `1.0089572096255521e23` | `1.0089572096255523e23` |
| O₃ difference, m⁻² | `-1.6423778102225666e19` | `-1.6423778102208889e19` |

Сдвиг столба равен 1 ULP, относительное отличие — `1.662827307e-16`. После вычитания близких больших столбов та же абсолютная поправка составляет 8192 ULP разности. Это объясняет масштаб ошибки строгого побитового сравнения; научные критерии не изменяются.

**Граница вывода:** ядро CI не было записано, полный CI diff обрезан. Поэтому полный набор из шести изменившихся полей установлен для контролируемого Haswell-прогона; совпадение показанных CI величин проверено отдельно. Новых coupled-atmosphere solves нет, guards решателя имеют ноль вызовов. Дополнительные `*-portability-tests.log` и `portability-tests.json` относятся к последующей test-only правке: по 21 тесту прошли на Haswell и Nehalem. Они не заменяют исходный failure.

## English

This append-only evidence package retains the failed CI attempt and a controlled OpenBLAS rounding reproduction. Original bytes are preserved. CI executed **229 passing advanced tests** and **241 passing research tests plus one failure out of 242**, with no skips in either unittest suite. The later Node, legacy-concave and browser steps did not run; this attempt provides no HTML-preflight or live-API result.

Three independent single-thread subprocesses used identical source and archive bytes. The actual kernels were SkylakeX, Nehalem and Haswell. Haswell reproduced the exact displayed CI ozone values above. Primitive refined metrics moved by at most one ULP; cancellation amplified the ULP count of derived differences. All non-metric fields matched exactly. Archive integrity, report digest and input/source hashes remained valid; solver guards recorded zero calls.

The CI kernel was not logged and its full assertion diff was truncated. The complete six-field difference set is proven for the controlled Haswell run, while the two displayed CI ozone values match exactly. Subsequent targeted test-only checks passed 21/21 on both Haswell and Nehalem. This package preserves the initial failure and establishes the arithmetic-portability mechanism; the frozen scientific reports and convergence criteria remain authoritative.

## Files and reproduction / Файлы и повторение

- `initial/`: decoded full job log, initial/final API metadata, actual unittest logs, original artifact ZIP, its GitHub digest and the failed-run summary.
- `dot-roundoff/`: executed probe snapshot, CPU/configuration/runtime evidence, full scalar/ULP comparisons, subprocess logs, summary and subsequent targeted test logs.
- `integrity-manifest.json`: SHA-256 and byte count of every package file except the manifest itself; copied files also identify their original build paths. Original credentials are not redacted here: GitHub's existing masking remains unchanged, and the focused credential review found no recognizable unmasked credentials.

`probe.py` is an exact snapshot of a script executed from its build location. To repeat it, copy it into a **new empty directory** at the same build depth; exclusive output creation protects previous results:

```bash
mkdir -p build/vertical-followup-validation/dot-roundoff-recheck
cp data/atmosphere_vertical_followup_2026-12-09/ci-portability/dot-roundoff/probe.py build/vertical-followup-validation/dot-roundoff-recheck/probe.py
python build/vertical-followup-validation/dot-roundoff-recheck/probe.py
```

## Последующая локальная проверка исправления

[Отдельная сводка](fix-validation/summary.json) сохраняет 21/21 targeted tests для каждого из трёх ядер, 247/247 полного research suite, строгую проверку 11 сохранённых результатов без новых решателей и успешную сборку MkDocs strict. Наблюдение среды после тестов отмечено явно. Удалённый повтор CI публикуется отдельно в PR; исходный неуспех выше остаётся сохранённым. Общие научные критерии остаются отрицательными.
