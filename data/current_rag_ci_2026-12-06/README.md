# Два exposed-прогона текущей реализации: оба завершились неуспехом

Сохранён полный [GitHub Actions run 47676281535](https://github.com/kotenev/keum-3d-vr/actions/runs/47676281535), attempt 1, для опубликованного commit `134ce24b72a0ab1aff68c0ca59d4c3d244d73653`. Workflow и оба matrix jobs завершились `failure`. Целостность обоих артефактов и точное воспроизведение записанных ответов подтверждены; это не меняет неуспешный результат проверки качества.

Оба набора уже были известны разработчикам. Их роль — `exposed_regression_after_two_isolated_failures`, `independent_holdout=false`, `independent_human_validation=false`. Вопросы, gold, пороги, lexical k=8 и модель Qwen2.5:3b с digest `357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b` не изменялись. Два исходных изолированных неуспеха сохранены отдельно и не заменяются этими прогонами.

## Фактические результаты

| Показатель | bilingual_2026_12_04 | isolated_2026_12_06 |
|---|---:|---:|
| Cases в полном отчёте | 60 | 60 |
| Попытки запросов к модели | 52 | 60 |
| Завершённые валидные ответы модели | 50 | 60 |
| Raw exact среди завершённых ответов | **39/50 = 78%** | **39/60 = 65%** |
| Pipeline exact среди всех cases | **41/60 = 68,33%** | **45/60 = 75%** |
| Correct abstention среди завершённых отрицательных cases | 13/18 = 72,22% | 10/20 = 50% |
| False abstention среди завершённых положительных cases | 0/32 | 0/40 |
| Полный видимый контекст для положительных cases | 40/40 | 40/40 |
| Недоступные ответы | 2 | 0 |
| Cases после исчерпания общего бюджета | 8 | 0 |
| Fallback | 10 | 0 |
| Невалидные ответы | 0 | 0 |
| Статус evaluator | `budget_exhausted` | `evaluated` |
| Exit code процесса inference | 2 | 1 |

Для bilingual нельзя использовать знаменатель 60 в raw model accuracy: восемь случаев не получили запроса после исчерпания бюджета, ещё два запроса завершились недоступностью модели. Pipeline использует все 60 cases. Полные исходные записи находятся в [bilingual live.json](bilingual_2026_12_04/live.json) и [isolated live.json](isolated_2026_12_06/live.json).

В bilingual не выполнены исходные требования к fallback, unavailable, correct abstention и pipeline exact. В isolated не выполнены исходные требования к raw exact, correct abstention и pipeline exact. Порог raw exact остаётся 0,75, pipeline exact и correct abstention — 0,85; допустимые unavailable и fallback — 0. Бюджет 1800 секунд и request timeout 60 секунд сохранены.

## Runtime: наблюдения без предположений о причинах

Оба runner использовали закреплённый контейнер `ollama/ollama@sha256:41533952898761147bfd18506b99c9a0481121ac9a2d9c006c9c53a8e9153535`, фактический Ollama 0.40.20, CPU backend и два inference threads. В bilingual журнал сообщает AMD EPYC 7763, в isolated — Intel Xeon 6975P-C. Наблюдаемые model latency p50/max составляют 32,0169/60,0458 секунды и 13,1924/25,0282 секунды соответственно.

В обоих журналах фактический context slot — 4096 токенов. Максимальные наблюдаемые prompts — 2323 и 2317 токенов; каждый зарегистрированный release имеет `truncated = 0`, явных предупреждений о truncation/overflow не обнаружено. Это не подтверждает гипотезу об усечении контекста в этих прогонах. Различие CPU и задержек наблюдалось непосредственно; долю его причинного влияния на ошибки или время этот архив не устанавливает. Полные серверные журналы находятся внутри неизменённых ZIP; извлечённые показатели и точные строки конфигурации — в `runtime-observations.json` каждого набора.

## Сохранение и проверка

| Набор | Artifact ID | ZIP bytes | SHA-256 |
|---|---:|---:|---|
| bilingual | 15999909618 | 164714 | `cc76f3279616dfd499b198aaadce488e423f8fdd5291bde42b4dd4f070565592` |
| isolated | 15999029182 | 166280 | `7d3d065ef87dab6dd20cd793916281c48258c81760c2e3df04014795729f0807` |

Каждый ZIP сохранён целиком, содержит 26 файлов и прошёл проверку размера, SHA-256 и CRC всех членов. Внутри сохранены оба sealed набора, исходный freeze manifest, offline report, полные raw ответы, runtime/container/model metadata, warmup и Ollama log. Читаемые копии inference reports сопоставлены с исходными ZIP побайтово; полные GitHub job logs сохранены в `github-job.log.gz` с проверкой распаковки.

Freeze manifest `data/rag_selection_policy_freeze_2026-12-06-evidence.json` имеет SHA-256 `9c8dd737a384114e6c516fca9e0f3cfebc3a2ebfe49d15be0beb00486e52f591`; implementation digest — `3ecf3d20c27b53001c0c9171d34d97f93e09d76d0ad0f856b8c2a99c25415965`. GitHub выполнял merge checkout `3eac89ef2a09421aa7cdb93f9063c26236577aee`, чей tree `a21652504f15540c120cb3f0ca4e33ad283f39c3` совпадает с опубликованной реализацией; его parents сохранены в `source-merge.json`.

Оба отчёта повторно проверены старым `validation.current_rag.audit_report` в отдельном Python `-I` subprocess из свежего `git --no-replace-objects archive 134ce24…`. Запрет сети и запуска дочерних процессов внутри replay исключал новый inference. Входные suite bytes, manifest, model identity, исходные gates, raw и pipeline результаты совпали с исходными CI summaries. `baseline-replay.json` фиксирует эту проверку; новые изменения selector не использовались для переоценки исторических результатов. Сводные локальные hashes и исходные GitHub metadata перечислены в `manifest.json`.
