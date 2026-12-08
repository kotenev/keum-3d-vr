# Повторный расчёт после исправления проверки атмосферных артефактов

Все **13 независимых задач действительно выполнены один раз**: семь сохранённых сценариев (`clear`, `overcast`, `sunset`, `twilight`, `night`, `airglow`, `chemistry`), пакет пространственных/ионосферных компонентов и пять вариантов исторического исследования (`baseline`, `time_step_half`, `spectral_step_half`, `angular_double`, `vertical_double`). Дополнительный последовательный прогон пяти вариантов не выполнялся.

Точные входные параметры взяты из Git-объекта **`b8234a9a9bb6e467ebdedf3ec10027947ec8ec6e:demos/atmosphere-gallery.json`**, SHA-256 исходной галереи `e352fc5be0a3bf8bcba76575f9f50f3f88b9397185091caaaa490ceda7c30a56`. Новая привязка всех 67 исходных файлов — **`69d4d0721b4c16ab76c6c8f83c5ee4110c6a96cf8e93b15caedef873995a0408`**. SHA-256 [runner](../recompute.py): **`c38da8ff93e390d9a10c78cdbc7e36928f80cc7bdbccad68808fceee6f0d4a7e`**.

Расчёт шёл **8 декабря 2026 года, 18:41:29–18:56:12 UTC**, занял **883,444 секунды** с четырьмя рабочими процессами при `OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1`. Процесс вернул код `0`; все 13 задач завершились без ошибок. Привязка исходников и hash runner проверены до и после каждой задачи и всего прогона. Расчёт выполнен до финального коммита публикации; идентичность рабочей копии задают именно сохранённые привязки файлов и runner, а не только родительский `checkout_sha`.

## Результат проверки

[physical-comparison.json](physical-comparison.json) подтверждает точное совпадение канонического JSON физических результатов с исходными для всех семи сценариев, компонентов, исследования уточнений и полной галереи. Исключены только ключи **`source_binding`**, **`elapsed_wall_s`**, **`wall_seconds`** на любой глубине. Другие поля и числа не исключались и не изменялись ради совпадения.

Новые результаты прошли текущие `validate_experiment`, `validate_components`, `validate_refinement`, `validate_gallery` и экспорт автономного HTML через `render_viewer`. Исследование `keum.atmosphere-refinement.v1` сохраняет прежние `purpose`, `limitations` и формулу относительного изменения:

```text
(value - baseline) / max(abs(value), abs(baseline), 1e-30)
```

Это повтор исторического короткого опыта на независимых осях разрешения. Он не устанавливает порядок сходимости, совместную границу погрешности или наблюдательную достоверность атмосферной модели. Новые адресные исследования имеют собственные планы и пороги и публикуются отдельно.

Вложенное сравнение с **PythonicDISORT 1.9** сохранено как точное историческое свидетельство. Его исходный файл имеет SHA-256 `aee73921a194b3e508e279fa28b4d62500a58cfe525125d8e80fb2bb981a0eb7`; новый DISORT-прогон не выполнялся и не заявляется.

## Состав публикационного набора

- [manifest.json](manifest.json) — исходный завершённый манифест расчёта: входы, UTC, PID, времена, hashes, исходы всех задач и полный инвентарь файлов исходного `build/`.
- [convergence.json](convergence.json), [components.json](components.json), [viewer-manifest.json](viewer-manifest.json), [physical-comparison.json](physical-comparison.json) — точные копии сформированных результатов и проверок.
- [recompute.log](recompute.log) — исходный журнал завершения задач и общего результата.
- [full-results.zip](full-results.zip) — 28 членов: 13 полных результатов, 13 progress JSONL и два исходных входа. Размер ZIP **6 238 176 байт**, SHA-256 **`ecaacac8bd8bff17fefe606b879cad4ff4bbd33a7e99607ca02395640e49159d`**.
- [full-results-members.json](full-results-members.json) — размер и SHA-256 каждого члена ZIP.
- [restoration-verification.json](restoration-verification.json) — фактическое восстановление всех 28 членов в отдельный новый каталог `build/`: CRC прошла, **24 585 249 байт** совпали с завершённым расчётом побайтно и по SHA-256.
- [inventory.json](inventory.json) — hashes и размеры всех файлов этого публикационного набора, кроме самого inventory.

Галерея и HTML публикуются в штатных [demos/atmosphere-gallery.json](../../../demos/atmosphere-gallery.json) и [mkdocs/labs/atmosphere.html](../../../mkdocs/labs/atmosphere.html), без дополнительной копии в этом каталоге. Их ожидаемые hashes из завершённого прогона:

| Файл | SHA-256 |
|---|---|
| Галерея | `56b3fc6b25d73de746d9793158a6dc097d825123ea2b289ae62c27195dd956d4` |
| Автономный HTML | `705ad5caea8b6d87bf3515b5a2210aff38e465b480c6bba19d47c989467f854b` |

Исходный `manifest.json` перечисляет также файлы `build/`, представленные внутри ZIP или в штатных путях репозитория. Это исходная запись исполнения; полный инвентарь именно данного каталога находится в `inventory.json`.

## Воспроизведение

Нужны зависимости из `labs/concave/advanced/requirements.txt`, Git-история с указанным исходным коммитом и рабочая копия с точной привязкой исходников выше. Из корня репозитория:

```bash
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 \
python data/atmosphere_completion_2026-12-08/recompute.py \
  --expected-source-sha256 69d4d0721b4c16ab76c6c8f83c5ee4110c6a96cf8e93b15caedef873995a0408 \
  --workers 4 \
  --output build/atmosphere-completion-recompute-reproduction
```

Runner требует новый каталог внутри `build/`, сохраняет каждый полный результат и журнал, отказывается продолжать при изменении исходников и сохраняет диагностику при неуспехе. Для просмотра уже вычисленных данных достаточно восстановить архив:

```bash
python -m zipfile -t data/atmosphere_completion_2026-12-08/recalculation/full-results.zip
python -m zipfile -e data/atmosphere_completion_2026-12-08/recalculation/full-results.zip \
  build/atmosphere-completion-results-review
```

Повторное вычисление на другой численной платформе может обнаружить отличия; тогда runner сохраняет сравнение и завершает выполнение ошибкой, сохраняя исходные критерии.
