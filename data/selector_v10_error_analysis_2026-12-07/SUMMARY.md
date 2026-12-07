# Фактические live-ответы v9 → v10

Исходные SHA: `f0eee2609c56789bb31114daee69a0426ca10fe1` → `9cc4f8b27161720d45e0638bfa0546e776990767`.

Сравниваются первоначальные ответы двух разных CI runs, извлечённые из их исходных ZIP. Этот анализ не вызывает модель и не использует policy-only replay в качестве нового результата.

## Точность и исходные quality gates

| Набор | v9 raw exact / completed | v10 raw exact / completed | v9 pipeline / все | v10 pipeline / все | Gates до → после |
| --- | ---: | ---: | ---: | ---: | --- |
| bilingual_2026_12_04 | 58/60 | 58/60 | 59/60 | 58/60 | passed → passed |
| isolated_2026_12_06 | 53/60 | 54/60 | 53/60 | 55/60 | passed → passed |
| fixture | 32/32 | 32/32 | 32/32 | 32/32 | passed → passed |
| holdout | 26/28 | 26/28 | 28/28 | 28/28 | passed → passed |
| challenge | 35/35 | 35/35 | 36/36 | 36/36 | passed → passed |
| **Всего** | **204/215** | **205/215** | **208/216** | **209/216** | |

Raw denominator включает завершённые ответы, включая invalid output с нулевой оценкой. Случай без вызова модели не получает raw credit. Недоступные ответы и исчерпание бюджета отражены отдельно в JSON.

## Парные изменения

| Набор | Raw общие completed | Raw улучшения / ухудшения / прежняя точность | Pipeline улучшения / ухудшения / прежняя точность |
| --- | ---: | ---: | ---: |
| bilingual_2026_12_04 | 60 | 1 / 1 / 58 | 0 / 1 / 59 |
| isolated_2026_12_06 | 60 | 2 / 1 / 57 | 2 / 0 / 58 |
| fixture | 32 | 0 / 0 / 32 | 0 / 0 / 32 |
| holdout | 28 | 0 / 0 / 28 | 0 / 0 / 28 |
| challenge | 35 | 0 / 0 / 35 | 0 / 0 / 36 |
| **Всего** | **215** | **3 / 2 / 210** | **2 / 1 / 213** |

Изменение покрытия raw: появились completed — 0; исчезли — 0; отсутствовали с обеих сторон — 1.

Прежняя точность означает неизменную правильность exact-match, а не идентичность строки ответа. Изменения raw strings и наборов ID учитываются отдельно в JSON.

## Исходные ошибки и непройденные пороги

### v9

- **bilingual_2026_12_04 / isolated-ai-20261204-028 (raw, pipeline)**: Ищу источниковедческую карточку о распространении и отражении волн в жидкости на печатной странице 410. Какая запись соответствует? Ожидалось `['concept:520']`; raw `[]`; pipeline `[]`.
- **bilingual_2026_12_04 / isolated-ai-20261204-060 (raw)**: Какая карточка прямо сообщает номер печатной страницы цветной таблицы II Бэббита? Ожидалось `[]`; raw `['concept:509']`; pipeline `[]`.
- **isolated_2026_12_06 / isolated-20261206-019 (raw, pipeline)**: What broader author-defined framework contains the entry called Five Density Locks? Ожидалось `['concept:284']`; raw `['concept:152', 'concept:157']`; pipeline `['concept:152', 'concept:157']`.
- **isolated_2026_12_06 / isolated-20261206-021 (raw, pipeline)**: How does the catalog qualify the scientific status of Babbitt’s Plate III on magnetic color emissions? Ожидалось `['concept:514']`; raw `[]`; pipeline `[]`.
- **isolated_2026_12_06 / isolated-20261206-027 (raw, pipeline)**: In the catalog, what broad cosmological subject does the Embedded Density entry belong to? Ожидалось `['concept:156']`; raw `['concept:152', 'concept:153', 'concept:156', 'concept:232', 'concept:237', 'concept:4']`; pipeline `['concept:152', 'concept:153', 'concept:156', 'concept:232', 'concept:237', 'concept:4']`.
- **isolated_2026_12_06 / isolated-20261206-028 (raw, pipeline)**: What sort of proposed currents does the catalog associate with the entry titled Actual versus Virtual Vortex? Ожидалось `['concept:365']`; raw `['concept:362', 'concept:363', 'concept:361', 'concept:360']`; pipeline `['concept:362', 'concept:363', 'concept:361', 'concept:360']`.
- **isolated_2026_12_06 / isolated-20261206-034 (raw, pipeline)**: К какой общей области отнесены два шпиндельных столпа, Staff Spindle Pillar и Rod Spindle Pillar? Нужны обе записи. Ожидалось `['concept:190', 'concept:191']`; raw `['concept:189', 'concept:190', 'concept:191']`; pipeline `['concept:189', 'concept:190', 'concept:191']`.
- **isolated_2026_12_06 / isolated-20261206-040 (raw, pipeline)**: For a comparison of body imagery, which records describe the body–cosmos analogy and seed atoms within the Ecka-Veca Crystal Body model? Ожидалось `['concept:476', 'concept:441']`; raw `['concept:476', 'concept:26', 'concept:441']`; pipeline `['concept:476', 'concept:26', 'concept:441']`.
- **isolated_2026_12_06 / isolated-20261206-043 (raw, pipeline)**: Какую скорость вращения в оборотах в минуту установили для Ethos-Eiros Etheric Merkaba с помощью измерительного прибора? Ожидалось `[]`; raw `['concept:334']`; pipeline `['concept:334']`.
- **holdout / h17 (raw)**: Compare the registry descriptions of Tri-polar 45-Charge and Bi-polar 45 Charge. Ожидалось `['concept:434', 'concept:435']`; raw `['concept:434']`; pipeline `['concept:434', 'concept:435']`.
- **holdout / h25 (raw)**: Rosicrucian seal ring and inscription: give the original engraver and the exact book page number. Ожидалось `[]`; raw `['concept:500']`; pipeline `[]`.

### v10

- **bilingual_2026_12_04 / isolated-ai-20261204-003 (raw, pipeline)**: Где находится карточка по спектральной химии и линиям Фраунгофера, привязанная к печатной странице 220? Ожидалось `['concept:544']`; raw `['concept:543', 'concept:544']`; pipeline `['concept:543', 'concept:544']`.
- **bilingual_2026_12_04 / isolated-ai-20261204-028 (raw, pipeline)**: Ищу источниковедческую карточку о распространении и отражении волн в жидкости на печатной странице 410. Какая запись соответствует? Ожидалось `['concept:520']`; raw `[]`; pipeline `[]`.
- **isolated_2026_12_06 / isolated-20261206-019 (raw, pipeline)**: What broader author-defined framework contains the entry called Five Density Locks? Ожидалось `['concept:284']`; raw `['concept:152']`; pipeline `['concept:152']`.
- **isolated_2026_12_06 / isolated-20261206-021 (raw, pipeline)**: How does the catalog qualify the scientific status of Babbitt’s Plate III on magnetic color emissions? Ожидалось `['concept:514']`; raw `[]`; pipeline `[]`.
- **isolated_2026_12_06 / isolated-20261206-027 (raw, pipeline)**: In the catalog, what broad cosmological subject does the Embedded Density entry belong to? Ожидалось `['concept:156']`; raw `['concept:152', 'concept:153', 'concept:156', 'concept:232', 'concept:237', 'concept:4']`; pipeline `['concept:152', 'concept:153', 'concept:156', 'concept:232', 'concept:237', 'concept:4']`.
- **isolated_2026_12_06 / isolated-20261206-028 (raw, pipeline)**: What sort of proposed currents does the catalog associate with the entry titled Actual versus Virtual Vortex? Ожидалось `['concept:365']`; raw `['concept:362', 'concept:363', 'concept:361', 'concept:360']`; pipeline `['concept:362', 'concept:363', 'concept:361', 'concept:360']`.
- **isolated_2026_12_06 / isolated-20261206-040 (raw, pipeline)**: For a comparison of body imagery, which records describe the body–cosmos analogy and seed atoms within the Ecka-Veca Crystal Body model? Ожидалось `['concept:476', 'concept:441']`; raw `['concept:476', 'concept:26', 'concept:441']`; pipeline `['concept:476', 'concept:26', 'concept:441']`.
- **isolated_2026_12_06 / isolated-20261206-057 (raw)**: What is the exact angle, in degrees, at which the primary Amoraea radiation chamber axes intersect? Ожидалось `[]`; raw `['concept:439']`; pipeline `[]`.
- **holdout / h17 (raw)**: Compare the registry descriptions of Tri-polar 45-Charge and Bi-polar 45 Charge. Ожидалось `['concept:434', 'concept:435']`; raw `['concept:434']`; pipeline `['concept:434', 'concept:435']`.
- **holdout / h25 (raw)**: Rosicrucian seal ring and inscription: give the original engraver and the exact book page number. Ожидалось `[]`; raw `['concept:500']`; pipeline `[]`.

## Границы

Проверены неизменность всех вопросов, эталонных ID, retrieval/visible context, модели/digest, параметров и исходных порогов. Все 216 пар, ошибки обоих запусков, raw strings, effective IDs, availability, исходные политики и контексты ошибок сохранены в `analysis.json`.

Контроль целостности и provenance исходных пакетов выполнен. Полный replay замороженного исходника остаётся отдельным `evidence_tools.bundle` audit. Сравнение описательное; независимая человеческая оценка, научная истинность и причинный эффект одной правки не устанавливаются.
