# Selector v5: девять оставшихся ошибок

Разбор фактических ответов на commit `a6c42eb650904e10a2b7c97e2cde182e401503d5` в [GitHub Actions 47681068132](https://github.com/kotenev/keum-3d-vr/actions/runs/47681068132). Оба набора прошли исходные строгие пороги. Это анализ после раскрытия вопросов и эталонов; независимой человеческой проверки меток не было. Новый inference не выполнялся.

## Наблюдённые результаты

| Набор | Raw / pipeline exact match | Полный положительный контекст | Правильные raw отказы | Ложные raw отказы |
| --- | ---: | ---: | ---: | ---: |
| `bilingual_2026_12_04` | 57/60 / 57/60 | 40/40 | 20/20 | 2/40 |
| `isolated_2026_12_06` | 54/60 / 54/60 | 40/40 | 20/20 | 1/40 |

Суммарно 111/120 exact match. Общая сумма объединяет два разных раскрытых набора и не является новой независимой оценкой. Все девять ошибок относятся к положительным вопросам с полным видимым контекстом. В восьми случаях нужная единственная карточка находилась первой; в составном запросе две нужные карточки занимали места 2 и 5. Ни одну из девяти ошибок детерминированная политика не исправила и не создала: raw и effective IDs совпадают.

## Таксономия наблюдаемых ошибок

| Категория | Случаи |
| --- | ---: |
| Ложный отказ при доступной карточке | 3 |
| Выбор другого субъекта или соседней категории | 5 |
| Лишняя карточка в достаточном наборе | 1 |

Категории описывают ответы относительно неизменённых эталонов. Они не раскрывают внутреннюю причину решения модели.

## Покейсовый разбор

| Case ID | Эталон | Фактический выбор | Наблюдаемая ошибка |
| --- | --- | --- | --- |
| `isolated-ai-20261204-018` | concept:553 | [] — отказ | Отказ при доступной карточке и номере страницы |
| `isolated-ai-20261204-021` | concept:366 | [] — отказ | Отказ при запросе местонахождения записанного утверждения |
| `isolated-ai-20261204-040` | concept:463 | concept:461 | Выбор соседней схемы мозга |
| `isolated-20261206-013` | concept:66 | concept:10 | Замена точного субъекта общей тематикой |
| `isolated-20261206-019` | concept:284 | concept:152 | Потеря числового модификатора субъекта |
| `isolated-20261206-021` | concept:514 | [] — отказ | Отказ при запросе зафиксированного научного статуса |
| `isolated-20261206-028` | concept:365 | concept:362, concept:363, concept:361, concept:360 | Замена названной записи четырьмя соседними |
| `isolated-20261206-030` | concept:35 | concept:194 | Выбор связанного, но другого геометрического термина |
| `isolated-20261206-040` | concept:476, concept:441 | concept:476, concept:26, concept:441 | Добавлена общая модель сверх двух достаточных карточек |

### isolated-ai-20261204-018

**Вопрос:** Which source card points to the Dulong–Petit table of atomic heat on printed page 156?

Модель вернула пустой список, хотя первая видимая карточка concept:553 прямо называет таблицу Dulong–Petit и печатную страницу 156. Причина внутреннего решения модели не установлена.

**Исходные записи:** `concept:553` — Babbitt: Dulong–Petit atomic heat table.

Полный raw-ответ: `{"concept_ids":[]}`. Источник: `data/selector_v5_ci_2026-12-06/rag/bilingual_2026_12_04/live.json`. Неизменённое обоснование эталона и точные тексты записей сохранены в `analysis.json`.

### isolated-ai-20261204-021

**Вопрос:** Where is the claim about a perpetual-motion formula for eternal light recorded among the proposed vortex currents?

Вопрос просит найти запись об утверждении, а не вывести или подтвердить формулу. Первая карточка concept:366 содержит название этого утверждения. В сохранённой диагностике вопрос помечен как требующий formula; это наблюдаемое расхождение интерпретации, но причинное влияние подсказки на отказ не доказано. Физическая истинность утверждения не подтверждается.

**Исходные записи:** `concept:366` — Eternal Light Perpetual Motion Formula Claim; `concept:571` — Binet closed-form formula.

Полный raw-ответ: `{"concept_ids":[]}`. Источник: `data/selector_v5_ci_2026-12-06/rag/bilingual_2026_12_04/live.json`. Неизменённое обоснование эталона и точные тексты записей сохранены в `analysis.json`.

### isolated-ai-20261204-040

**Вопрос:** Для указателя схем нужна композиция, сопоставляющая схематические тела, электронные блоки и мозг. Какую запись выбрать?

Вместо concept:463, где буквально указано сопоставление тел, электронных блоков и мозга, выбрана concept:461 о трёх параллельных цепях. Запрошенная карточка находится на первом месте.

**Исходные записи:** `concept:463` — Human–Machine Signal Interface; `concept:461` — Three Parallel Brain Channels.

Полный raw-ответ: `{"concept_ids":["concept:461"]}`. Источник: `data/selector_v5_ci_2026-12-06/rag/bilingual_2026_12_04/live.json`. Неизменённое обоснование эталона и точные тексты записей сохранены в `analysis.json`.

### isolated-20261206-013

**Вопрос:** Какую группу символических процессов описывает карточка Out-Breath of God — «выдох Бога»?

Вместо названной Out-Breath of God (concept:66) выбрана God Worlds (concept:10). Первая карточка непосредственно описывает символические циклы вдоха и выдоха; выбранная описывает уровни мироздания.

**Исходные записи:** `concept:66` — Out-Breath of God; `concept:10` — God Worlds.

Полный raw-ответ: `{"concept_ids":["concept:10"]}`. Источник: `data/selector_v5_ci_2026-12-06/rag/isolated_2026_12_06/live.json`. Неизменённое обоснование эталона и точные тексты записей сохранены в `analysis.json`.

### isolated-20261206-019

**Вопрос:** What broader author-defined framework contains the entry called Five Density Locks?

Вместо Five Density Locks (concept:284) выбрана Density Locks (concept:152). Описания относят их к разным группам: стадии пламенного тела/Eukatharista против модели уровней мироздания. Названная карточка видима первой.

**Исходные записи:** `concept:284` — Five Density Locks; `concept:152` — Density Locks.

Полный raw-ответ: `{"concept_ids":["concept:152"]}`. Источник: `data/selector_v5_ci_2026-12-06/rag/isolated_2026_12_06/live.json`. Неизменённое обоснование эталона и точные тексты записей сохранены в `analysis.json`.

### isolated-20261206-021

**Вопрос:** How does the catalog qualify the scientific status of Babbitt’s Plate III on magnetic color emissions?

Вопрос о том, как каталог квалифицирует Plate III, допускает ответ по самой записи. Первая карточка concept:514 прямо говорит, что научная достоверность не установлена; модель отказалась. Это ошибка относительно зафиксированного эталона поиска, а не свидетельство научной достоверности схемы.

**Исходные записи:** `concept:514` — Babbitt Plate III: historical magnetic color emissions.

Полный raw-ответ: `{"concept_ids":[]}`. Источник: `data/selector_v5_ci_2026-12-06/rag/isolated_2026_12_06/live.json`. Неизменённое обоснование эталона и точные тексты записей сохранены в `analysis.json`.

### isolated-20261206-028

**Вопрос:** What sort of proposed currents does the catalog associate with the entry titled Actual versus Virtual Vortex?

Вместо Actual versus Virtual Vortex (concept:365) выбраны concept:362/363/361/360. Они повторяют общую категорию вихревых токов, но обозначают другие субъекты. Названная запись находится первой; эталон требует именно её.

**Исходные записи:** `concept:365` — Actual versus Virtual Vortex; `concept:362` — Vortex Virtual Field; `concept:363` — Vortex Virtual Deflection Field; `concept:361` — Vortex Actual Field; `concept:360` — Vortex Actual Source Shield.

Полный raw-ответ: `{"concept_ids":[ "concept:362", "concept:363", "concept:361", "concept:360"]}`. Источник: `data/selector_v5_ci_2026-12-06/rag/isolated_2026_12_06/live.json`. Неизменённое обоснование эталона и точные тексты записей сохранены в `analysis.json`.

### isolated-20261206-030

**Вопрос:** What kind of symbolic structures are the twelve-point primary lotus arc sets grouped with?

Вместо 12-Point Primary Lotus Arc Sets (concept:35) выбрана Primary Lotus Arc Formation (concept:194). Нужная карточка находится первой; выбранная описывает стадии формирования LotA/LotE и не является названным набором дуг.

**Исходные записи:** `concept:35` — 12-Point Primary Lotus Arc Sets; `concept:194` — Primary Lotus Arc Formation.

Полный raw-ответ: `{"concept_ids":["concept:194"]}`. Источник: `data/selector_v5_ci_2026-12-06/rag/isolated_2026_12_06/live.json`. Неизменённое обоснование эталона и точные тексты записей сохранены в `analysis.json`.

### isolated-20261206-040

**Вопрос:** For a comparison of body imagery, which records describe the body–cosmos analogy and seed atoms within the Ecka-Veca Crystal Body model?

Нужные concept:476 и concept:441 выбраны, но дополнительно включена concept:26 (общая Ecka-Veca Crystal Body). По неизменённому эталону две специальные карточки уже покрывают аналогию тела/космоса и seed atoms; дополнительная карточка нарушает exact match.

**Исходные записи:** `concept:476` — Body–Cosmos Correspondence; `concept:441` — Ecka-Veca Crystal Body Seed Atoms; `concept:26` — Ecka-Veca Crystal Body.

Полный raw-ответ: `{"concept_ids":[ "concept:476", "concept:26", "concept:441" ]}`. Источник: `data/selector_v5_ci_2026-12-06/rag/isolated_2026_12_06/live.json`. Неизменённое обоснование эталона и точные тексты записей сохранены в `analysis.json`.

## Время исполнения и размер контекста

| Набор | Запросы к модели | Максимальный prompt / окно | Truncation | Время summary / бюджет | p50 / max запроса |
| --- | ---: | ---: | ---: | ---: | ---: |
| `bilingual_2026_12_04` | 60 | 1492/4096 токенов | 0/61 | 1361.53/1800 с | 19.94/35.69 с |
| `isolated_2026_12_06` | 60 | 1498/4096 токенов | 0/61 | 1282.95/1800 с | 18.70/36.19 с |

Каждый runtime-журнал содержит 60 запросов `/v1/chat/completions` и 61 запись prompt/завершения с учётом прогрева. Во всех 61 записях каждого журнала `truncated = 0`. Других сообщений об усечении не обнаружено. Максимум prompt 1492/1498 токенов существенно меньше наблюдённого окна 4096. В обоих отчётах: `budget_exhausted_cases=0`, `invalid_outputs=0`, `unavailable_cases=0`, `fallback_count=0`; все 60 вызовов завершены. Самый долгий вызов укладывается в исходный лимит 60 секунд.

Эти данные не дают оснований объяснять девять ошибок отсутствием нужной карточки, наблюдённым усечением prompt или исчерпанием бюджета. Они не доказывают, какая часть инструкции вызвала каждое решение, и не являются контролируемым сравнением производительности.

## Привязка входных данных и границы анализа

`analysis.json` содержит SHA-256 и размер каждого использованного live/summary/model/log файла, обоих benchmark, канонических catalog/references и зафиксированного manifest v5. Для ошибок сохранены точные вопросы, raw JSON, исходные эталоны, позиции в видимом контексте, признаки политики, исходные описания записей и их хеши. Данные сверены с хешами исходных отчётов и аннотаций.

Код модели, prompt, политика, вопросы, эталоны, пороги и исторические неуспехи не изменялись. Перечисленные записи являются содержимым каталога; их выбор не доказывает научную истинность описываемых гипотез. Строгий аудит исходных ZIP и повторный подсчёт исходным кодом выполняется отдельно через `python -m evidence_tools.bundle`.
