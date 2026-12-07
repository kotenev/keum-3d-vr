# Воспроизведение проверки v10

Пакет относится к опубликованной реализации `9cc4f8b27161720d45e0638bfa0546e776990767`, checkpoint SHA-256 `c86bbb90c97acccfec4cf3db0d824319d1f5f7b322ad5ddb0f4d6766e7286eee`. Сценарии сбора здесь сохранены как исходные вспомогательные инструменты сеанса; их значения путей по умолчанию описывают рабочую среду сбора. Для переносимого повторного анализа передавайте явные пути, как ниже.

Из корня клонированного репозитория:

```bash
python -m validation.current_rag verify
python -m evidence_tools.bundle \
  --package data/selector_v10_ci_2026-12-07 \
  --output build/selector-v10-replay.json --require-model-quality
python data/selector_v10_reproduction_2026-12-07/compare_live_v9_v10.py \
  --repository . \
  --before-package data/selector_v9_ci_2026-12-07 \
  --after-package data/selector_v10_ci_2026-12-07 \
  --output build/selector-v9-v10-comparison
```

Последний каталог должен быть новым: сохранённые результаты не перезаписываются. Анализ использует исходные live-отчёты и их ZIP, проверяет привязку к Git, исходным вопросам, gold, runtime, параметрам и порогам. Он не вызывает модель повторно. Raw знаменатель включает завершённые ответы модели; случай без вызова учитывается отдельно.

`collect_ci_v10.py`, `preload_api_v10.py` и `prepare_requests.py` сохраняют происхождение фактического сбора. Конфигурация содержит реальные head/checkout и run IDs; токенов, временных ссылок загрузки и credential-файлов здесь нет. Повторный аудит опубликованных ZIP не зависит от срока хранения Actions artifacts.
