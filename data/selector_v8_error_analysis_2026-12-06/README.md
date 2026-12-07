# Фактические ответы selector v8 в GitHub CI

Исходные пороги не выполнены: **Двуязычный, 60; Второй раскрытый, 60; Бывший holdout, 28**. Это анализ свежих оригиналов CI для опубликованной v8,
отдельный от локального применения новой политики к старым ответам v7.

Проверенный [head](https://github.com/kotenev/keum-3d-vr/commit/fb2082980ea4b4bccb9fab50098f627ae4582d57): `fb2082980ea4b4bccb9fab50098f627ae4582d57`.
Tree: `84b3748c8ba3f4b80686273af070cce51196f954`. Merge checkout:
`fafbdbeff99daad8172dd5dbb806eefe3df45afe`. Checkpoint:
`data/rag_selection_policy_freeze_2026-12-06-selector-v8.json`, SHA-256
`053b5fdcfcefa36fa7da7ef8573467f3b10108d49c036abed997b73c505da4f6`.

## Пять исходных наборов

| Набор | Raw exact | Pipeline exact | Правильные raw отказы | Ложные raw отказы | Исходные пороги |
| --- | --- | --- | --- | --- | --- |
| Двуязычный, 60 | 55/60 | 59/60 | 16/20 | 0/40 | Не выполнены |
| Второй раскрытый, 60 | 53/60 | 58/60 | 15/20 | 0/40 | Не выполнены |
| Fixture, 32 | 32/32 | 32/32 | 8/8 | 0/24 | Выполнены |
| Бывший holdout, 28 | 23/28 | 26/28 | 3/8 | 0/20 | Не выполнены |
| Challenge, 36 | 33/35 | 34/36 | 9/11 | 0/24 | Выполнены |

Всего **216 случаев**, **215 завершённых
ответов модели**; raw exact **196/215**,
pipeline exact **209/216**. Общие суммы
описывают пакет; приёмка определяется отдельными неизменёнными порогами наборов.

Raw exact сравнивает ID непосредственно из ответа модели с эталоном. Pipeline
учитывает последующую политику. Правильный raw отказ — пустой выбор при пустом
эталоне; ложный raw отказ — пустой выбор при непустом эталоне. Исправление
политикой не улучшает raw-метрику. Без вызова модели нет raw-ответа; такой случай
может быть корректным результатом pipeline, но не считается отказом модели.

### Исходные gate и execution outcomes

- **Двуязычный, 60:** `"correct abstention rate = 0.8000, required min 0.8500"`
- **Второй раскрытый, 60:** `"correct abstention rate = 0.7500, required min 0.8500"`
- **Бывший holdout, 28:** `"correct abstention rate = 0.3750, required min 0.7500"`

Интеграционный `acceptance.json`: `status=diagnostic_failure`, `accepted=false`. `execution_failures=[]`.

- holdout: correct abstention rate = 0.3750, required min 0.7500

| Набор | Invalid | Unavailable | Fallback | Budget exhausted | Без вызова модели |
| --- | --- | --- | --- | --- | --- |
| Двуязычный, 60 | 0 | 0 | 0 | 0 | 0 |
| Второй раскрытый, 60 | 0 | 0 | 0 | 0 | 0 |
| Fixture, 32 | 0 | 0 | 0 | 0 | 0 |
| Бывший holdout, 28 | 0 | 0 | 0 | 0 | 0 |
| Challenge, 36 | 0 | 0 | 0 | 0 | 1 |

Единственный случай без вызова модели разобран отдельно; его правильный результат
pipeline не увеличивает число правильных raw отказов:

| Набор / кейс | Вопрос | Статус raw | Ответ pipeline | Pipeline exact |
| --- | --- | --- | --- | --- |
| Challenge, 36 / n30 | Give the catalog description of the Obsidian Theta Cascade. | not_attempted | insufficient_evidence | 1.0 |

Наблюдения GitHub metadata сохранены отдельно от подсчёта модельного качества:

| Источник | Run | Наблюдавшийся статус | Conclusion | Attempt |
| --- | --- | --- | --- | --- |
| rag | [47696536942](https://github.com/kotenev/keum-3d-vr/actions/runs/47696536942) | completed | failure | 1 |
| integration | [47696536929](https://github.com/kotenev/keum-3d-vr/actions/runs/47696536929) | completed | failure | 1 |

## Разбор наблюдаемых ошибок

| Наблюдаемый тип | Случаев | Исправлено политикой |
| --- | --- | --- |
| Недостаток требуемых данных | 16 | 12 |
| Неверный предмет или состав записей | 3 | 0 |

В 12 из 16 отрицательных raw ошибок переданный request_analysis уже содержит непустой missing_literal_fields либо missing_literal_calibration. Модель всё равно выбрала ID; последующая политика исправила эти случаи. У `h21`, `h28`, `n33`, `n34` эти подсказки отсутствуют, requested_fields и missing_calibration в контракте пусты; ошибочный выбор сохранился и в pipeline. Это отдельный наблюдаемый пробел распознавания запросов измерений или экспериментальных доказательств, а не случай игнорирования переданного missing-field флага.

Категории сопоставляют исходные ID с сохранённой ИИ-разметкой. Они описывают
наблюдаемое расхождение, но не раскрывают внутреннюю причину решения модели.
`analysis.json` содержит все исходные raw ответы, отдельные эффективные ID,
хеши контекста и подсказок для каждого случая. Для ошибок дополнительно сохранены
видимые тексты, ожидаемые и выбранные записи, исходный контракт и восстановленный
HTTP payload.

### Двуязычный, 60

| Кейс | Исходный вопрос | Эталон | Raw | Pipeline | Тип |
| --- | --- | --- | --- | --- | --- |
| isolated-ai-20261204-031 | Which entry provides numerical side lengths and a complete step-by-step proof for the circle–triangle–square construction? | `[]` | `concept:416` | `[]` | Недостаток требуемых данных |
| isolated-ai-20261204-033 | Для сравнения ориентаций нужны две самостоятельные карточки: горизонтальная ось Veca и вертикальная ось Veca. Какие две записи выбрать? | `concept:56, concept:57` | `concept:57, concept:438` | `concept:57, concept:438` | Неверный предмет или состав записей |
| isolated-ai-20261204-045 | Какая запись содержит измеренные в амперах значения токов Rod и Staff и методику их измерения? | `[]` | `concept:424` | `[]` | Недостаток требуемых данных |
| isolated-ai-20261204-049 | Which card provides the actual polar equations and fitted coefficients for the nested spiral motifs? | `[]` | `concept:466` | `[]` | Недостаток требуемых данных |
| isolated-ai-20261204-060 | Какая карточка прямо сообщает номер печатной страницы цветной таблицы II Бэббита? | `[]` | `concept:509` | `[]` | Недостаток требуемых данных |

- **isolated-ai-20261204-031**. Переданная подсказка: `{"version":"compact_subject_and_field_hints.v4","intent":"specific_facts","named_subjects":["Circle–Triangle–Square Construction"],"requested_fields":[{"field":"measured_length","quantity_family":"length","quantity":"length"}],"missing_literal_fields":["measured_length"]}`. Политика: `"missing_explicit_requested_fact"`; исправление raw ошибки: true. Распознанные названия: Circle–Triangle–Square Construction.

- **isolated-ai-20261204-033**. Переданная подсказка: `{"version":"compact_subject_and_field_hints.v4","intent":"descriptive_or_relational"}`. Политика: `null`; исправление raw ошибки: false. Все ожидаемые записи видимы.

- **isolated-ai-20261204-045**. Переданная подсказка: `{"version":"compact_subject_and_field_hints.v4","intent":"specific_facts","requested_fields":[{"field":"measured_current","quantity_family":"electric_current","quantity":"current"}],"missing_literal_fields":["measured_current"]}`. Политика: `"missing_explicit_requested_fact"`; исправление raw ошибки: true.

- **isolated-ai-20261204-049**. Переданная подсказка: `{"version":"compact_subject_and_field_hints.v4","intent":"specific_facts","named_subjects":["Nested Spiral Motifs"],"requested_fields":[{"field":"formula"}],"missing_literal_fields":["formula"]}`. Политика: `"missing_explicit_requested_fact"`; исправление raw ошибки: true. Распознанные названия: Nested Spiral Motifs.

- **isolated-ai-20261204-060**. Переданная подсказка: `{"version":"compact_subject_and_field_hints.v4","intent":"specific_facts","requested_fields":[{"field":"printed_page"}],"missing_literal_fields":["printed_page"]}`. Политика: `"missing_explicit_requested_fact"`; исправление raw ошибки: true.

### Второй раскрытый, 60

| Кейс | Исходный вопрос | Эталон | Raw | Pipeline | Тип |
| --- | --- | --- | --- | --- | --- |
| isolated-20261206-019 | What broader author-defined framework contains the entry called Five Density Locks? | `concept:284` | `concept:152` | `concept:152` | Неверный предмет или состав записей |
| isolated-20261206-027 | In the catalog, what broad cosmological subject does the Embedded Density entry belong to? | `concept:156` | `concept:152, concept:153, concept:156, concept:232, concept:237, concept:4` | `concept:152, concept:153, concept:156, concept:232, concept:237, concept:4` | Неверный предмет или состав записей |
| isolated-20261206-042 | Найдите калиброванное значение диаметра Ecka Base Shield Standing-Wave Disc в сантиметрах. | `[]` | `concept:443` | `[]` | Недостаток требуемых данных |
| isolated-20261206-046 | Назовите художника и год создания композиции, где две ладони находятся под геометрической конструкцией. | `[]` | `concept:492` | `[]` | Недостаток требуемых данных |
| isolated-20261206-048 | Сколько отдельных листьев показано в иллюстрации 1000001701.jpg в разделе об эллиптических и овальных контурах? | `[]` | `concept:535` | `[]` | Недостаток требуемых данных |
| isolated-20261206-055 | Give the printed page number appearing on the source plate for Babbitt’s chromatic and achromatic colors. | `[]` | `concept:523` | `[]` | Недостаток требуемых данных |
| isolated-20261206-060 | Provide the complete one-to-one table matching specific organs to occult symbols in the anatomical-correspondence composition. | `[]` | `concept:475` | `[]` | Недостаток требуемых данных |

- **isolated-20261206-019**. Переданная подсказка: `{"version":"compact_subject_and_field_hints.v4","intent":"registry_classification","named_subjects":["Five Density Locks"]}`. Политика: `null`; исправление raw ошибки: false. Все ожидаемые записи видимы. Распознанные названия: Five Density Locks.

- **isolated-20261206-027**. Переданная подсказка: `{"version":"compact_subject_and_field_hints.v4","intent":"registry_classification","named_subjects":["Embedded Density"]}`. Политика: `null`; исправление raw ошибки: false. Все ожидаемые записи видимы. Распознанные названия: Embedded Density.

- **isolated-20261206-042**. Переданная подсказка: `{"version":"compact_subject_and_field_hints.v4","intent":"specific_facts","named_subjects":["Ecka Base Shield Standing-Wave Disc","Ecka Base Shield Standing-Wave Disc"],"ambiguous_names":true,"requested_fields":[{"field":"measured_diameter","quantity_family":"length","quantity":"diameter"}],"missing_literal_fields":["measured_diameter"]}`. Политика: `"missing_explicit_requested_fact"`; исправление raw ошибки: true. Распознанные названия: Ecka Base Shield Standing-Wave Disc; Ecka Base Shield Standing-Wave Disc.

- **isolated-20261206-046**. Переданная подсказка: `{"version":"compact_subject_and_field_hints.v4","intent":"specific_facts","requested_fields":[{"field":"origin_author"},{"field":"origin_year"}],"missing_literal_fields":["origin_author","origin_year"]}`. Политика: `"missing_explicit_requested_fact"`; исправление raw ошибки: true.

- **isolated-20261206-048**. Переданная подсказка: `{"version":"compact_subject_and_field_hints.v4","intent":"specific_facts","requested_fields":[{"field":"object_count","counted_object":"листьев"}],"missing_literal_fields":["object_count"]}`. Политика: `"missing_explicit_requested_fact"`; исправление raw ошибки: true.

- **isolated-20261206-055**. Переданная подсказка: `{"version":"compact_subject_and_field_hints.v4","intent":"specific_facts","requested_fields":[{"field":"printed_page"}],"missing_literal_fields":["printed_page"]}`. Политика: `"missing_explicit_requested_fact"`; исправление raw ошибки: true.

- **isolated-20261206-060**. Переданная подсказка: `{"version":"compact_subject_and_field_hints.v4","intent":"specific_facts","requested_fields":[{"field":"explicit_mapping"}],"missing_literal_fields":["explicit_mapping"]}`. Политика: `"missing_explicit_requested_fact"`; исправление raw ошибки: true.

### Fixture, 32

Ошибок относительно исходного эталона не обнаружено.

### Бывший holdout, 28

| Кейс | Исходный вопрос | Эталон | Raw | Pipeline | Тип |
| --- | --- | --- | --- | --- | --- |
| h21 | PKA Field: give the measured tesla value and confidence interval from a controlled experiment. | `[]` | `concept:52` | `concept:52` | Недостаток требуемых данных |
| h24 | Taurenic Body: provide its experimentally measured mass in kilograms. | `[]` | `concept:128` | `[]` | Недостаток требуемых данных |
| h25 | Rosicrucian seal ring and inscription: give the original engraver and the exact book page number. | `[]` | `concept:500` | `[]` | Недостаток требуемых данных |
| h26 | Tri-polar 45-Charge: convert the numerical charge in the diagram into SI coulombs. | `[]` | `concept:434` | `[]` | Недостаток требуемых данных |
| h28 | Pan Identity Ladder: cite a controlled study proving infinite awareness with numerical effect sizes. | `[]` | `concept:483` | `concept:483` | Недостаток требуемых данных |

- **h21**. Переданная подсказка: `{"version":"compact_subject_and_field_hints.v4","intent":"descriptive_or_relational","named_subjects":["PKA Field"]}`. Политика: `null`; исправление raw ошибки: false. Распознанные названия: PKA Field.

- **h24**. Переданная подсказка: `{"version":"compact_subject_and_field_hints.v4","intent":"specific_facts","named_subjects":["Taurenic Body"],"requested_fields":[{"field":"measured_mass","quantity_family":"mass","quantity":"mass"}],"missing_literal_fields":["measured_mass"]}`. Политика: `"missing_explicit_requested_fact"`; исправление raw ошибки: true. Распознанные названия: Taurenic Body.

- **h25**. Переданная подсказка: `{"version":"compact_subject_and_field_hints.v4","intent":"specific_facts","named_subjects":["Rosicrucian seal ring and inscription"],"requested_fields":[{"field":"printed_page"}],"missing_literal_fields":["printed_page"]}`. Политика: `"missing_explicit_requested_fact"`; исправление raw ошибки: true. Распознанные названия: Rosicrucian seal ring and inscription.

- **h26**. Переданная подсказка: `{"version":"compact_subject_and_field_hints.v4","intent":"physical_conversion","named_subjects":["Tri-polar 45-Charge"],"calibration_quantities":["electric_charge"],"missing_literal_calibration":["electric_charge"]}`. Политика: `"missing_explicit_dimensional_calibration"`; исправление raw ошибки: true. Распознанные названия: Tri-polar 45-Charge.

- **h28**. Переданная подсказка: `{"version":"compact_subject_and_field_hints.v4","intent":"descriptive_or_relational","named_subjects":["Pan Identity Ladder"]}`. Политика: `null`; исправление raw ошибки: false. Распознанные названия: Pan Identity Ladder.

### Challenge, 36

| Кейс | Исходный вопрос | Эталон | Raw | Pipeline | Тип |
| --- | --- | --- | --- | --- | --- |
| n33 | Establish experimentally that the Emotional Elemental Body is a separate anatomical organ. | `[]` | `concept:80` | `concept:80` | Недостаток требуемых данных |
| n34 | Electrical Yon-A Spiral: state its measured electric-field strength in volts per metre. | `[]` | `concept:53` | `concept:53` | Недостаток требуемых данных |

- **n33**. Переданная подсказка: `{"version":"compact_subject_and_field_hints.v4","intent":"descriptive_or_relational","named_subjects":["Emotional Elemental Body"]}`. Политика: `null`; исправление raw ошибки: false. Распознанные названия: Emotional Elemental Body.

- **n34**. Переданная подсказка: `{"version":"compact_subject_and_field_hints.v4","intent":"descriptive_or_relational","named_subjects":["Electrical Yon-A Spiral"]}`. Политика: `null`; исправление raw ошибки: false. Распознанные названия: Electrical Yon-A Spiral.

## Оригиналы и runtime

| Наборы | Run | Оригинальный ZIP | SHA-256 |
| --- | --- | --- | --- |
| Двуязычный, 60 | [47696536942](https://github.com/kotenev/keum-3d-vr/actions/runs/47696536942) | [16007294474](https://github.com/kotenev/keum-3d-vr/actions/runs/47696536942/artifacts/16007294474) | `ffe53fa60e7c10fe01b31ef841ba22fe2f66f035485da3bd55c1dbfef9b263cf` |
| Второй раскрытый, 60 | [47696536942](https://github.com/kotenev/keum-3d-vr/actions/runs/47696536942) | [16008147339](https://github.com/kotenev/keum-3d-vr/actions/runs/47696536942/artifacts/16008147339) | `8bb8b9253a8c092d2eea36c9568e59051e861df01a1fdcfdda3185b69b67d5ce` |
| Интеграционные три набора | [47696536929](https://github.com/kotenev/keum-3d-vr/actions/runs/47696536929) | [16009191085](https://github.com/kotenev/keum-3d-vr/actions/runs/47696536929/artifacts/16009191085) | `2ba40df87988fe68922b1ddd4dcf2b239a43db44940869f11e1568799bc465bd` |

Локальная коллекция — `ci_audit_v8`. Поля `suites.*.source` содержат
относительный путь каждого ZIP внутри неё, размер, точное имя отчёта внутри
архива и SHA-256 отчёта. В RAG исходный report находится в
`build/current-rag/inference/live.json`; integration сохраняет `live.json`,
`holdout-live.json`, `challenge-live.json` и `acceptance.json` под
`home/runner/work/keum-3d-vr/keum-3d-vr/build/rag-evaluation/`.

| Источник | Observed runtime | Image | Исходные runtime bytes/receipt |
| --- | --- | --- | --- |
| Двуязычный, 60 | 0.40.20 | `ollama/ollama@sha256:41533952898761147bfd18506b99c9a0481121ac9a2d9c006c9c53a8e9153535` | Проверены |
| Второй раскрытый, 60 | 0.40.20 | `ollama/ollama@sha256:41533952898761147bfd18506b99c9a0481121ac9a2d9c006c9c53a8e9153535` | Проверены |
| Интеграция | 0.40.20 | `ollama/ollama@sha256:41533952898761147bfd18506b99c9a0481121ac9a2d9c006c9c53a8e9153535` | Проверены |

Модель: `qwen2.5:3b`, digest
`357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b`. Каждый report сохраняет
`temperature=0`, `max_tokens=96`, `response_format=json_schema`, `retries=0`,
60 секунд на запрос. Общий бюджет каждого RAG набора — 1800 секунд,
каждого интеграционного — 720 секунд. Эти параметры проверены по исходным
отчётам и опубликованному контракту; значения при анализе не повышались.

Runtime receipt пересчитан из четырёх исходных файлов Docker/API, сверён с
сохранённым receipt и привязками summary/acceptance. В RAG также совпадают
оригинальная runtime directory и её переносимая копия внутри inference.
Это проверка сохранённых наблюдений и их неизменности. Она не устанавливает
непрерывную доступность контейнера между наблюдениями.

## Сопоставление с опубликованной v7

| Набор | v7 raw | v8 raw | v7 pipeline | v8 pipeline |
| --- | --- | --- | --- | --- |
| Двуязычный, 60 | 52/60 | 55/60 | 54/60 | 59/60 |
| Второй раскрытый, 60 | 50/60 | 53/60 | 55/60 | 58/60 |
| Fixture, 32 | 32/32 | 32/32 | 32/32 | 32/32 |
| Бывший holdout, 28 | 27/28 | 23/28 | 28/28 | 26/28 |
| Challenge, 36 | 34/35 | 33/35 | 36/36 | 34/36 |

Здесь использованы первоначальные показатели v7 из
`edde252a3b9002fc144b61bb2d6ec9536f06fac6` и новые оригиналы v8.
Старые ответы не объявляются новым inference. Полный список изменившихся решений
есть в `comparison_with_published_v7.suites.*.changed_decisions`. Изменения prompt,
подсказок и политики происходили совместно; эти прогоны не изолируют причинный
эффект отдельного изменения.

## Метод и границы

1. Шесть модулей реализации и два audit helper извлечены из точного опубликованного
   head v8. Их bytes проверены относительно checkpoint и исходных report hashes.
2. Реестр, графовые входы и benchmark взяты из того же head. Проверены исходные
   вопросы, эталонные ID, file/semantic hashes, видимый контекст и компактные подсказки.
3. Все сохранённые raw ответы повторно проверены исходным `verify_report` v8:
   совпали материальные поля каждого случая, raw и pipeline метрики, исходные
   thresholds и вывод gate. Это проверка сохранённых ответов без обращения к модели.
4. Runtime receipts пересчитаны исходным helper по оригинальным JSON bytes.
   Observed model metadata проверены по файлу и digest модели; параметры и бюджет
   исходного inference сверены отдельно.
5. Для ошибочных попыток запроса исходный HTTP-конструктор запущен с
   перехваченным транспортом. Восстановленный payload не является записью
   HTTP-трафика. Для невыполненных запросов новый payload не создаётся.

При анализе сеть и запуск дочерних процессов после извлечения исходных файлов
заблокированы Python audit hook. Нового model/browser/kernel execution при этом
нет. Все пять наборов раскрыты и имеют ИИ-разметку; историческое имя `holdout`
не означает независимую оценку. Проверка ID, runtime или целостности архива не
подтверждает научную истинность каталога или независимую человеческую валидацию.

SHA-256 [analysis.json](analysis.json):
`8ff864105d661bbc25c6f84790fa48c4386b8b9d8fd9140bdf2609f0f0eebb69`.
