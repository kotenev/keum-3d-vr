# Воспроизведение проверки v10

Пакет относится к опубликованной реализации `9cc4f8b27161720d45e0638bfa0546e776990767`, checkpoint SHA-256 `c86bbb90c97acccfec4cf3db0d824319d1f5f7b322ad5ddb0f4d6766e7286eee`. Сценарии сбора здесь сохранены как исходные вспомогательные инструменты сеанса; их значения путей по умолчанию описывают рабочую среду сбора. Для переносимого повторного анализа передавайте явные пути, как ниже.

Из корня клонированного репозитория:

```bash
python -m validation.current_rag verify
python data/selector_v10_reproduction_2026-12-07/audit_v10_bundle.py \
  --repository . \
  --package data/selector_v10_ci_2026-12-07 \
  --output build/selector-v10-replay.json \
  --provenance-output build/selector-v10-capacity-replay.json \
  --snapshot-max-mib 384 --require-model-quality
python data/selector_v10_reproduction_2026-12-07/compare_live_v9_v10.py \
  --repository . \
  --before-package data/selector_v9_ci_2026-12-07 \
  --after-package data/selector_v10_ci_2026-12-07 \
  --output build/selector-v9-v10-comparison
python data/selector_v10_residual_review_2026-12-07/full_review.py \
  --repository . --output build/selector-v10-independent-review
```

Последний каталог должен быть новым: сохранённые результаты не перезаписываются. Анализ использует исходные live-отчёты и их ZIP, проверяет привязку к Git, исходным вопросам, gold, runtime, параметрам и порогам. Он не вызывает модель повторно. Raw знаменатель включает завершённые ответы модели; случай без вызова учитывается отдельно.

`collect_ci_v10.py`, `preload_api_v10.py` и `prepare_requests.py` сохраняют происхождение фактического сбора. Конфигурация содержит реальные head/checkout и run IDs; токенов, временных ссылок загрузки и credential-файлов здесь нет. Повторный аудит опубликованных ZIP не зависит от срока хранения Actions artifacts.

## Ограничение штатной команды и выполненный аудит

Штатный `python -m evidence_tools.bundle` остановился на лимите полного Git-снимка 256 MiB: дерево проверяемого `9cc4f8b` содержит 2337 blobs общим размером 338 830 400 байт. Точный traceback сохранён в `original-bundle-replay-failure.log`, условия — в соседнем JSON. README внутри исходного CI-пакета и `collection-checkpoint/` сохраняют инструкции, составленные до обнаружения этого ограничения. Для v10 следует использовать команду адаптера выше.

`audit_v10_bundle.py` проверяет SHA-256 исходного модуля и функции, сверяет модуль с точным Git blob и заменяет только выражение предельного размера снимка. По умолчанию разрешены 384 MiB, жёсткий максимум — 512 MiB. Все файлы исходного Git-дерева сохраняются; проверки путей, modes, размеров, Git hashes, происхождения, исходные evaluators и quality gates не меняются. Запись результатов внутрь sealed CI-пакета и перезапись существующих результатов запрещены.

Полный адаптированный replay завершился с кодом 0: `retained_evidence_verified`, `ci_workflow_status=passed`, `model_quality_status=passed`, `complete_model_report_coverage=true`. Воспроизведены все 15 отчётов из 10 CI-источников. Итог находится в `../selector_v10_bundle_audit_2026-12-07.json`, provenance — в `capacity-adapter-run.json`; там явно сохранено `original_cli_passed=false`. Восемь проверок адаптера прошли и учтены отдельно от 994 тестов реализации.

`full_review.py` выполняет дополнительный независимый пересчёт стандартной библиотекой Python, без импорта оценщика KEUM. Он проверяет ZIP и исходные JSON и воспроизводит все 216 пар: 205/215 raw, 209/216 pipeline, 10 raw-ошибок и семь итоговых ошибок. Сохранённые результаты находятся в `../selector_v10_residual_review_2026-12-07/complete-review.*`.

Архивный replay требует клонированного Git-репозитория с доступными объектами исходных коммитов и объявленных Python-зависимостей проекта. Скачанный ZIP дерева не содержит Git-историю. Команды повторного анализа не выполняют новый inference, запуск браузера или Lean kernel.
