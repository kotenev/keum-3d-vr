# KEUM v11 — локальные доказательства проверки

Окончательный результат: 1070 тестов прошли без пропусков. Политика v11 на всех 216 исходных контекстах и ответах v10 даёт 216/216 вместо 209/216; raw остаётся 205/215. Все прежние gates сохранены. Новых модельных вызовов не было.

`validation-summary.json` — итог по всем проверкам. `policy-replay-final.json` — все 216 сравнений, исходные raw, причины исправлений и hashes; `full-suite-final/` — полные журналы и проверка неизменности 163 файлов до/после. `checkpoint-verify-after-artifacts.json` связывает финальные артефакты с freeze.

`history-recount/` и `v10-original-source-audit.json` сохраняют отдельный пересчёт и проверку исходного v10. Первоначальные ограничения окружения, отказ аудитора на старом лимите размера, неуспешный промежуточный запуск при параллельной правке исходников и все стадии adversarial review сохранены отдельно. Они не переименованы в успешные прогоны. Финальная проверка использует стабильные байты.

Новый holdout: 60 вопросов, только статическая проверка; gold не подтверждён человеком. Актуальные пустые review-пакеты находятся в `data/selector_v11_review_2026-12-08/*-final/`. План 60 новых модельных попыток находится в `data/selector_v11_experiments_2026-12-08/`; выполнено 0 попыток.

Воспроизведение из корня репозитория (каждый раз новый путь вывода):

```bash
python -m validation.current_rag verify
python -m evidence_tools.selector_policy_replay --require-frozen --require-seven-fixes --out build/v11-recheck/replay.json --reports-dir build/v11-recheck/preflights
PYTHONPATH=concept_engine:. python -m unittest discover -s concept_engine -p 'test_*.py' -v
PYTHONPATH=concept_engine:. python -m unittest discover -s knowledge_service -p 'test_*.py' -v
python -m unittest discover -s validation -p 'test_*.py' -v
python -m unittest discover -s evidence_tools -p 'test_*.py' -v
python -m mkdocs build --strict
```

Версии установленных тестовых зависимостей приведены в `test-environment.json`; для реконструкции требуется `reconstruction/requirements.txt`, для документации — `requirements-docs.txt`. Статические holdout-проверки уже входят в 1070 тестов. 43 синтетических сценария и 216 replay-случаев не прибавляются повторно к числу unit-тестов.

Полные промежуточные policy replay и offline-отчёты сохранены как `.json.gz`; gzip восстанавливает их исходные байты без изменений. Финальный policy replay и все пять candidate preflight сохранены обычным JSON для непосредственного чтения и повторной проверки плана.
