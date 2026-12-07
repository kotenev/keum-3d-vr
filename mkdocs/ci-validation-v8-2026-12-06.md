# Фактический CI v8: полный граф прошёл, качество модели не принято

Проверенный head: [`fb2082980ea4b4bccb9fab50098f627ae4582d57`](https://github.com/kotenev/keum-3d-vr/commit/fb2082980ea4b4bccb9fab50098f627ae4582d57).
GitHub выполнял merge checkout `fafbdbeff99daad8172dd5dbb806eefe3df45afe`;
его дерево совпадает с head: `84b3748c8ba3f4b80686273af070cce51196f954`.
Все десять запусков относятся к первым попыткам от 6 декабря 2026 года.

**8 из 10 workflows успешны; 11 из 14 jobs успешны. RAG и integration
завершились неуспешно. Три набора не прошли исходные пороги правильных
отказов raw-модели: bilingual — 80% при минимуме 85%, isolated — 75%
при минимуме 85%, former holdout — 37,5% при минимуме 75%.**

Все 215 запланированных обращений к модели завершились. Один из 216 случаев
имел пустой поисковый контекст и корректно завершился без вызова модели.
Суммарно raw exact составляет **196/215**, итоговый pipeline — **209/216**.
Полнота исполнения и сохранность свидетельств не означают принятия качества.

## Фактические ответы модели

| Набор и исходная сводка | Raw exact / завершённые ответы | Pipeline exact / все случаи | Правильные raw-отказы | Ложные raw-отказы | Исходные quality gates |
| --- | ---: | ---: | ---: | ---: | --- |
| [bilingual_2026_12_04](https://github.com/kotenev/keum-3d-vr/blob/d22a451aaba63bea36d895c58edbc96d7a83fa9e/data/selector_v8_ci_2026-12-06/rag/16007294474/members/build/current-rag/inference/summary.json) | 55/60 | 59/60 | 16/20 = 80% | 0/40 | **Failure:** требуется не менее 85% правильных отказов |
| [isolated_2026_12_06](https://github.com/kotenev/keum-3d-vr/blob/d22a451aaba63bea36d895c58edbc96d7a83fa9e/data/selector_v8_ci_2026-12-06/rag/16008147339/members/build/current-rag/inference/summary.json) | 53/60 | 58/60 | 15/20 = 75% | 0/40 | **Failure:** требуется не менее 85% правильных отказов |
| [Integration fixture](https://github.com/kotenev/keum-3d-vr/blob/d22a451aaba63bea36d895c58edbc96d7a83fa9e/data/selector_v8_ci_2026-12-06/integration/16009191085/members/home/runner/work/keum-3d-vr/keum-3d-vr/build/rag-evaluation/live.json) | 32/32 | 32/32 | 8/8 = 100% | 0/24 | Passed |
| [Integration former holdout](https://github.com/kotenev/keum-3d-vr/blob/d22a451aaba63bea36d895c58edbc96d7a83fa9e/data/selector_v8_ci_2026-12-06/integration/16009191085/members/home/runner/work/keum-3d-vr/keum-3d-vr/build/rag-evaluation/holdout-live.json) | 23/28 | 26/28 | 3/8 = 37,5% | 0/20 | **Failure:** требуется не менее 75% правильных отказов |
| [Integration challenge](https://github.com/kotenev/keum-3d-vr/blob/d22a451aaba63bea36d895c58edbc96d7a83fa9e/data/selector_v8_ci_2026-12-06/integration/16009191085/members/home/runner/work/keum-3d-vr/keum-3d-vr/build/rag-evaluation/challenge-live.json) | 33/35 | 34/36 | 9/11 ≈ 81,82% | 0/24 | Passed |
| **Всего** | **196/215** | **209/216** | **51/67** | **0/148** | **Три набора не приняты** |

В challenge один отрицательный случай не имел поискового контекста: модель
не вызывалась, pipeline корректно отказал. Этот случай не включён в raw-знаменатели.
Во всех пяти наборах ошибки формата, недоступные ответы, fallback, ложные
raw-отказы и исчерпание общего бюджета равны нулю. Исправления deterministic
policy не прибавляются к числу правильных raw-ответов.

В 19 ошибочных raw-ответах — 16 выборов записи при отсутствии требуемых данных
и три ошибки предмета или состава выбранных ID. Policy исправляет 12 ответов;
семь ошибок остаются в pipeline: три в двух RAG наборах, две в former holdout
и две в challenge. В обоих отдельных RAG наборах все девять отрицательных
raw-ошибок содержат непустые `missing_literal_fields`; policy исправляет их,
но исходные raw gates остаются неуспешными.

Сохранённая [интеграционная приёмка](https://github.com/kotenev/keum-3d-vr/blob/d22a451aaba63bea36d895c58edbc96d7a83fa9e/data/selector_v8_ci_2026-12-06/integration/16009191085/members/home/runner/work/keum-3d-vr/keum-3d-vr/build/rag-evaluation/acceptance.json)
имеет `status=diagnostic_failure`, `accepted=false` и `execution_failures=[]`.
Её единственный diagnostic failure — порог правильных отказов former holdout.
Workflow сохранил весь пакет диагностики до шага, принудительно завершившего
приёмку с ошибкой. Успешные шаги исполнения отдельных наборов не подменяют
итоговую quality acceptance.

### Сопоставление с сохранённой v7

В отдельных RAG наборах наблюдается улучшение: bilingual изменился с 52/60
до 55/60 raw и с 54/60 до 59/60 pipeline; isolated — с 50/60 до 53/60 raw
и с 55/60 до 58/60 pipeline. Однако former holdout ухудшился с 27/28 до 23/28
raw и с 28/28 до 26/28 pipeline, а challenge — с 34/35 до 33/35 raw и с 36/36
до 34/36 pipeline. Интеграционная приёмка v7 была успешной, v8 — неуспешна.
Эти наблюдения не позволяют объявить v8 полным улучшением качества.

Вопросы, эталоны, исходные пороги, модель и бюджеты не изменялись. Все пять
наборов уже раскрыты и служат регрессионными проверками. Они не являются
новым независимым holdout и не имеют независимой человеческой валидации.

## Фактический runtime и привязка исходников

Все три runtime-пакета наблюдают Qwen2.5:3b с digest
`357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b`.
Наблюдавшаяся версия Ollama — **0.40.20**. Container, inspected image и
repository digest связаны с образом
`ollama/ollama@sha256:41533952898761147bfd18506b99c9a0481121ac9a2d9c006c9c53a8e9153535`.
Сохранены исходные Docker container/image JSON, `/api/version`, runtime audit
и metadata установленной модели. Проверка повторно читает исходные байты;
одного сохранённого булева флага успешной проверки недостаточно.

Фактические параметры всех пяти отчётов: `temperature=0`, `max_tokens=96`,
`response_format=json_schema`, `retries=0`, timeout отдельного запроса — 60 секунд.
Общий бюджет отдельного RAG набора — 1 800 секунд, каждого интеграционного
набора — 720 секунд. Эти параметры совпадают с исходными контрактами проверки.

RAG execution завершился с 20:17:29 до 20:39:38 UTC для isolated и с 20:17:31
до 20:40:38 UTC для bilingual. Длительность не сопровождалась пропущенными
ответами или исчерпанием общего бюджета. Это наблюдение не устанавливает
аппаратную причину времени исполнения.

Freeze v8 имеет SHA-256
`053b5fdcfcefa36fa7da7ef8573467f3b10108d49c036abed997b73c505da4f6`,
implementation digest —
`901c1ed21546c20178e6c60de6058a0bf8ba3f14a5e3c2b30d9bd851cae71e06`.
Повторный подсчёт извлекает точные Git blobs проверенного head, воспроизводит
контекст и подсказки для каждого случая и проверяет исходную конфигурацию
inference, runtime receipts, полные ответы, gates и acceptance.
Покейсовый повторный подсчёт исходным кодом `fb208298` подтвердил все
216/216 пар context/hint SHA и сохранённые raw/pipeline поля, метрики и пороги.

## Браузер, полный граф, Lean и другие проверки

- **Полный production graph WebXR:** [7/7 checks](https://github.com/kotenev/keum-3d-vr/blob/d22a451aaba63bea36d895c58edbc96d7a83fa9e/data/selector_v8_ci_2026-12-06/offline-webxr/16007582986/members/webxr-production-graph/report.json)
  успешны; 1 400 узлов, 22 113 рёбер, все 581 каноническое понятие. Проверены
  настоящее стереорисование WebGL, выбор понятия контроллером, поиск без
  уменьшения полного графа, выход и повторный вход, экспорт диагностик,
  отсутствие browser errors и удалённых запросов. Исходные PNG, диагностики
  и self-audit сохранены рядом с отчётом и связаны с исходным ZIP.
- **WebXR lifecycle:** [12/12 checks](https://github.com/kotenev/keum-3d-vr/blob/d22a451aaba63bea36d895c58edbc96d7a83fa9e/data/selector_v8_ci_2026-12-06/offline-webxr/16007582986/members/webxr-smoke/report.json)
  в Chromium 151.0.7922.34 и IWER 2.9.1 с профилем Meta Quest 3. Проверены
  отказ разрешения и повторный вход, два глаза, контроллеры, visibility,
  отключение и восстановление контроллера, возврат камеры и desktop fallback.
  Эти сценарии включают контролируемую knowledge fixture; полный production
  graph проверяется отдельным сценарием выше. Физическая гарнитура не испытывалась.
- **Offline archive:** [5/5 checks](https://github.com/kotenev/keum-3d-vr/blob/d22a451aaba63bea36d895c58edbc96d7a83fa9e/data/selector_v8_ci_2026-12-06/offline-webxr/16007582986/members/offline-smoke/report.json)
  с заблокированными внешними запросами. Сохранён также готовый
  [офлайн-архив](https://github.com/kotenev/keum-3d-vr/blob/d22a451aaba63bea36d895c58edbc96d7a83fa9e/data/selector_v8_ci_2026-12-06/offline-webxr/16007582986/members/offline/keum-offline.zip).
- **Editorial UI:** [6/6 checks](https://github.com/kotenev/keum-3d-vr/blob/d22a451aaba63bea36d895c58edbc96d7a83fa9e/data/selector_v8_ci_2026-12-06/offline-webxr/16007582986/members/editorial-ui-smoke/report.json);
  решений и человеческих рецензий не добавлено. Отдельный Windows job проверил
  ledger locking, concurrent append, HTTP gates и точное воспроизведение
  исторических и текущих канонических байтов.
- **Lean:** 87 деклараций проверены ядром; 10 зарегистрированных утверждений
  покрыты полностью, четыре — частично. Формальная проверка этих утверждений
  не является эмпирическим подтверждением физических заявлений.
- **Concept engine:** 656 unit tests, экспорт и валидация всех 581 SVG/JSON/glTF
  успешны. Reconstruction и MkDocs workflows также завершились успешно.
- **Сохранённые свидетельства:** отдельные matrix jobs v5, v6 и v7 повторили
  полный аудит прежних комплектов. Их исторические quality failures остаются
  failures; успешный replay не является новым обращением к модели.

## Окончательные статусы всех запусков

| Workflow | Исходный run | Конечный результат | Jobs |
| --- | --- | --- | --- |
| RAG | [47696536942](https://github.com/kotenev/keum-3d-vr/actions/runs/47696536942) | **Failure** | 2 failure |
| Integration | [47696536929](https://github.com/kotenev/keum-3d-vr/actions/runs/47696536929) | **Failure** | 1 failure |
| Lean | [47696536928](https://github.com/kotenev/keum-3d-vr/actions/runs/47696536928) | Success | 1 success |
| Offline / WebXR / Windows | [47696537007](https://github.com/kotenev/keum-3d-vr/actions/runs/47696537007) | Success | 2 success |
| Concept engine | [47696536934](https://github.com/kotenev/keum-3d-vr/actions/runs/47696536934) | Success | 1 success |
| Reconstruction | [47696536933](https://github.com/kotenev/keum-3d-vr/actions/runs/47696536933) | Success | 1 success |
| MkDocs | [47696537026](https://github.com/kotenev/keum-3d-vr/actions/runs/47696537026) | Success | 1 success |
| First isolated replay | [47696536864](https://github.com/kotenev/keum-3d-vr/actions/runs/47696536864) | Success | 1 success |
| Evidence audit | [47696536913](https://github.com/kotenev/keum-3d-vr/actions/runs/47696536913) | Success | 1 success |
| Complete preserved evidence | [47696537110](https://github.com/kotenev/keum-3d-vr/actions/runs/47696537110) | Success | 3 success: v5, v6, v7 |

Неуспешные jobs: [bilingual](https://github.com/kotenev/keum-3d-vr/actions/runs/47696536942/job/146230683473),
[isolated](https://github.com/kotenev/keum-3d-vr/actions/runs/47696536942/job/146230683726)
и [integration](https://github.com/kotenev/keum-3d-vr/actions/runs/47696536929/job/146230683311).
Запуски не отменялись и не перезапускались ради получения другого результата.

## Что сохранено и как воспроизвести проверку

Комплект включает **13 оригинальных ZIP-артефактов, 14 полных декодированных
журналов jobs в gzip, полные API-ответы о десяти runs, всех jobs и artifacts**.
Размеры и SHA-256 ZIP сверены с наблюдёнными GitHub digest. Более ранние
промежуточные API-наблюдения сохранены в `observations/`; основные
`github-run.json` и `github-jobs.json` содержат конечные результаты.
163 извлечённых члена отчётных архивов побайтно связаны с оригинальными ZIP;
concept/reconstruction payload остаётся полностью доступным в исходных архивах.

[bundle.json](https://github.com/kotenev/keum-3d-vr/blob/d22a451aaba63bea36d895c58edbc96d7a83fa9e/data/selector_v8_ci_2026-12-06/bundle.json) связывает весь перечень файлов, каждый полный job
log, все оригинальные ZIP и **13 групп отчётов**, включая portable runtime
evidence и отдельный `webxr_graph`. `metadata/checkout-commit.raw` содержит
точные байты временного merge commit: проверка воспроизводит его Git object ID,
дерево и связь с проверенным head без обращения к временной remote ref.

Из корня репозитория, содержащего исходные Git objects head `fb208298`:

```bash
python -m evidence_tools.bundle \
  --package data/selector_v8_ci_2026-12-06 \
  --output build/selector-v8-bundle-audit.json
```

Команда проверяет целостность и точное воспроизведение исходными Git blobs.
`status=retained_evidence_verified` означает проверку сохранённых свидетельств;
`model_quality_status=failed` сохраняет фактический неуспех качества. Полный
отчёт аудита сохраняется вне неизменяемого комплекта. При replay модель,
браузер и Lean заново не запускаются.

```bash
python -m evidence_tools.bundle \
  --package data/selector_v8_ci_2026-12-06 --require-model-quality
```

Строгая команда должна вернуть ненулевой код из-за трёх исходных quality
failures. Удаление неуспешного набора или замена его успешным результатом не
является допустимым исправлением этого комплекта. Хеши подтверждают
целостность и согласованность с сохранёнными наблюдениями; они не являются
независимой аутентификацией GitHub, экспертной рецензией или научным доказательством.

## Следующее исправление

Разбор всех исходных ответов привёл к отдельной [версии v9](selector-v9-2026-12-06.md).
Её результаты должны подтверждаться новым inference; исторический пакет v8
сохраняет исходные неуспехи. [Покейсовый анализ](https://github.com/kotenev/keum-3d-vr/blob/d22a451aaba63bea36d895c58edbc96d7a83fa9e/data/selector_v8_error_analysis_2026-12-06/README.md)
и [визуальная проверка полного графа](https://github.com/kotenev/keum-3d-vr/blob/d22a451aaba63bea36d895c58edbc96d7a83fa9e/data/selector_v8_browser_review_2026-12-06.json)
сохранены отдельно от неизменяемого комплекта.
