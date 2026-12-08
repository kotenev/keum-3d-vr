# Фактический selector v11: полный разбор PR #10

Все семь прежних pipeline-ошибок исправлены на новых сохранённых ответах модели. Фактический итог этого запуска — **raw 209/215** и **pipeline 215/216**. Все пять исходных наборов проходят прежние gates. При этом сохранена **одна новая pipeline-ошибка**: `isolated-ai-20261204-050`. Это не результат `216/216` и не оценка нового независимого holdout.

## Источник и полнота

- PR: [#10](https://github.com/kotenev/keum-3d-vr/pull/10). Оцениваемый source head: `2c006819d2adb93c87b1c84e4ff1c40c4566c1c9`.
- Фактический merge checkout: `bf0ca44e012a93ed2c7c60c318ce71e450ff9bf0`. Git tree обоих коммитов: `3db73cfa386279a8bec07f582da6627d51cac0be`.
- Сохранены все **7 workflows**, **14 jobs**, **13 оригинальных artifact ZIP**, полные job logs и API payloads. Все workflows и jobs завершились `success`; среди steps — **172 success и 1 skipped**. Все workflows выполнялись с `run_attempt=1`.
- Пакет `data/selector_v11_ci_2026-12-08/` запечатан: **178 файлов, 30 998 722 байта**. ZIP сохранены без перепаковки; у каждого имеется полный member inventory с размерами и SHA-256. Все members прошли CRC/path/strict-JSON проверки.
- SHA-256 `bundle.json`: `d71ab02894fea831b8b6dd638597d884292ab61de877cdcf4a799a17e17c5624`. SHA-256 полного source audit: `25e61902d0143a910189ae747fd2679c63a627847865b54325804e7165db39f3`.

Контрольная сумма полного дерева фиксирует 2 825 файлов, включая предыдущую историю и данные, общим объёмом 404 235 221 байт. Аудитор экспортировал их из проверенных Git blobs и выполнил повторную обработку исходными функциями именно этого коммита. Полная временная копия дерева не добавлена в evidence-пакет. Source audit завершился с `retained_evidence_verified`, `complete_model_report_coverage=true`, `model_quality_status=passed`; команда с `--require-model-quality` вернула 0.

## Все пять исходных наборов

Raw считается по исходному JSON ответа модели. Pipeline считается по итоговому `effective_selected_ids` после зарегистрированной политики. Знаменатели различаются: `challenge/n30` имеет пустой видимый контекст, корректный отказ и не вызывает модель.

| Набор | Кейсов | Raw v10 | Raw v11 | Pipeline v10 | Pipeline v11 | Исходные gates v11 |
|---|---:|---:|---:|---:|---:|---|
| Bilingual 2026-12-04 | 60 | 58/60 | 58/60 | 58/60 | 59/60 | pass |
| Isolated 2026-12-06 | 60 | 54/60 | 58/60 | 55/60 | 60/60 | pass |
| Fixture | 32 | 32/32 | 32/32 | 32/32 | 32/32 | pass |
| Прежний holdout | 28 | 26/28 | 26/28 | 28/28 | 28/28 | pass |
| Challenge | 36 | 35/35 | 35/35 | 36/36 | 36/36 | pass |
| **Всего** | **216** | **205/215** | **209/215** | **209/216** | **215/216** | **5/5 pass** |

Raw exact вырос с 95,35% до 97,21%: на 4 верных ответа. Pipeline exact вырос с 96,76% до 99,54%: на 6 верных итогов. Парный разбор показывает **6 raw improvements и 2 raw regressions**, **7 pipeline improvements и 1 pipeline regression**. У 10 записей изменились bytes исходного ответа, у 9 — множество raw выбранных ID, у 8 — множество pipeline ID. Во всех сравниваемых случаях остались прежними query, gold, visible/retrieved IDs и хеш контекста.

Invalid outputs, unavailable responses, budget-exhausted cases и fallback отсутствуют. Все 215 допустимых модельных ответов завершены; единственный no-call case сохранён в pipeline-знаменателе.

У прежнего holdout raw-ошибки — `h25` и `h26`; политика исправляет обе до корректного отказа. Raw correct-abstention равен **6/8 = 0,75**, то есть ровно прежнему нижнему порогу. Поэтому прохождение gates здесь не означает запаса по этому показателю.

## Семь исходных residual cases

У всех семи в v10 raw и pipeline exact были ложными. Ни gold, ни исходные queries для этого сравнения не менялись.

| Набор / ID | Gold | Fresh raw | Fresh pipeline | Raw exact | Pipeline exact |
|---|---|---|---|---:|---:|
| Bilingual 2026-12-04 / `isolated-ai-20261204-003` | concept:544 | concept:543, concept:544 | concept:544 | 0 | 1 |
| Bilingual 2026-12-04 / `isolated-ai-20261204-028` | concept:520 | concept:520 | concept:520 | 1 | 1 |
| Isolated 2026-12-06 / `isolated-20261206-019` | concept:284 | concept:152, concept:157 | concept:284 | 0 | 1 |
| Isolated 2026-12-06 / `isolated-20261206-021` | concept:514 | concept:514 | concept:514 | 1 | 1 |
| Isolated 2026-12-06 / `isolated-20261206-027` | concept:156 | concept:156 | concept:156 | 1 | 1 |
| Isolated 2026-12-06 / `isolated-20261206-028` | concept:365 | concept:362, concept:363, concept:361, concept:360 | concept:365 | 0 | 1 |
| Isolated 2026-12-06 / `isolated-20261206-040` | concept:476, concept:441 | concept:476, concept:441 | concept:476, concept:441 | 1 | 1 |

Четыре из семи уже получили правильный новый raw ответ; ещё три исправлены политикой v11. Это отдельное наблюдение на новых ответах, а не переиспользование исторического policy-only replay.

## Новая ошибка 050 сохранена как ошибка

Запрос: «Какие две словарные позиции отдельно называют проявление и деманифестацию в разделе символических циклов?»

Неизменённый gold — `concept:68` и `concept:69`. Обе карточки присутствуют в первых двух позициях видимого контекста. Модель вернула `{"concept_ids":[]}`; pipeline также оставил пустой набор. Recorded status — `abstained`, ответ — `insufficient_evidence`, policy intent — `other`, reason — `null`. В v10 этот случай был верным.

Это наблюдаемая новая false abstention, а не пропущенная карточка retrieval и не технический сбой. Она остаётся единственной pipeline-ошибкой исходного v11 CI. Подробные исходные ответы, выбранные ID, контекстные SHA и все видимые карточки сохранены в `analysis.json` и `complete-review.json`. Исправление в последующей версии v11.1 не меняет этот snapshot и его счёт **215/216**.

## Критерии приёмки сохранены

Сравнение проверяет равенство исходных `configured_gates`, benchmark/registry/context/retrieval contracts, `k`, model digest, temperature, token limit, request timeout, retries и evaluation budget. Все пять исходных gate lists остались пустыми после exact-source replay.

| Gate | Оба RAG-набора | Fixture | Прежний holdout | Challenge |
|---|---:|---:|---:|---:|
| `min_exact_match` | 0.75 | 0.5 | 0.5 | 0.5 |
| `max_invalid_rate` | 0.02 | 0.1 | 0.1 | 0.1 |
| `max_fallback_rate` | 0.0 | 0.1 | 0.1 | 0.1 |
| `max_unavailable_rate` | 0.0 | 0.1 | 0.1 | 0.1 |
| `min_correct_abstention_rate` | 0.85 | 0.75 | 0.75 | 0.75 |
| `max_false_abstention_rate` | 0.1 | 0.1 | 0.1 | 0.1 |
| `min_end_to_end_exact_match` | 0.85 | не задан | 0.5 | 0.5 |

Два RAG-набора сохраняют лимит 1 800 секунд каждый, integration-наборы — 720 секунд каждый. Использованы зарегистрированные temperature=0, max_tokens=96, request_timeout=60 секунд и retries=0. Seeded inference не заявляется. Model metadata, фактический runtime image/container/version и их hashes прошли исходные проверки.

## Исторический replay и дополнительные проверки

Исторический policy-only replay v11 по прежним v10 ответам остаётся отдельным результатом: raw **205/215** не меняется, pipeline становится **216/216**. Фактический новый v11 inference в этом отчёте — raw **209/215**, pipeline **215/216**. Эти значения не взаимозаменяемы.

Дополнительный source audit проверил **11 nonmodel reports**: четыре browser/graph scenario reports, шесть historical replay receipts v5–v10 и receipt policy-only replay v11. Для него 19 необходимых входных файлов были временно извлечены из исходных ZIP, проверены по полному member inventory и переданы коду точного source commit. Запечатанный пакет не менялся. Browser evidence относится к эмуляции, не к физической гарнитуре.

Для следующей контролируемой серии подготовлен отдельный exact-source auditor. Его self-tests: пять настоящих исторических v10 reports проходят; изменённый pipeline, неверная source arm и попытка повысить failed attempt отвергаются. Исторический тест даёт raw 205/215, основной pipeline 209/216 и отдельный вариант 209/215 при исключении неоднозначного `040`. У secondary нет приёмочных gates. Тест отсутствующих входов оставляет все 60 slots в состоянии unverified. Эти self-tests не являются результатами запущенной контролируемой серии. Script SHA-256: `76962a7bc24561bc8f2cc26d4cd418ecbc41c9d221b331d31d2273edaf1ad81e`. Полные доказательства и журнал — `source-replay-validation/`.

## Воспроизведение

Точные Git objects source head должны присутствовать в локальном репозитории. Запускать из его корня, задавая новые output paths снаружи запечатанного capture.

```bash
python -m evidence_tools.bundle --package data/selector_v11_ci_2026-12-08 --repository . --output build/v11-ci-recomputed.json --require-model-quality
python -m evidence_tools.selector_transition --manifest data/selector_v11_error_analysis_2026-12-08/inputs.json --repository . --out build/v11-counts-recomputed.json
python data/selector_v11_error_analysis_2026-12-08/supplemental_source_replay.py --repository . --output build/v11-supplemental-recomputed.json
```

Аудит и пересчёт не запускают новую модель. Основные артефакты: `inputs.json`, `analysis.json`, `fresh-ci-review.json`, `complete-review.json`, `supplemental-source-audit.json`; workflow/job/step outcomes и все original ZIP/logs лежат в соседнем CI-пакете. Execution receipts и журналы фиксируют реальные exit codes.

## Границы выводов

Все пять наборов уже раскрыты и имеют исходную ИИ-разметку. Один CI run показывает фактический результат этого запуска; он не доказывает воспроизводимость по повторениям или причинный вклад отдельных prompt/policy changes. Контролируемая paired-block серия сохраняется отдельно. Новый двуязычный prospective holdout в этих данных не оценивался. Независимая человеческая проверка gold, научная валидность содержания и физическое VR-тестирование этим архивом не устанавливаются.
