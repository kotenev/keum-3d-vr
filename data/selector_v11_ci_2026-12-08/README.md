# Фактический CI selector v11 — PR #10

Пакет сохраняет оригинальные результаты первого запуска CI для [PR #10](https://github.com/kotenev/keum-3d-vr/pull/10) на source commit `2c006819d2adb93c87b1c84e4ff1c40c4566c1c9`. Фактический synthetic merge checkout: `bf0ca44e012a93ed2c7c60c318ce71e450ff9bf0`; его родители — baseline main `e90c0a56e6daa9a2fa85a425b5a1e7f2262c0936` и этот source head. Оба дерева совпадают: `3db73cfa386279a8bec07f582da6627d51cac0be`.

Публикация через GitHub API создала иной commit ID, чем локальный `66a35438f71181ada5f589bf0285faf5a0d1e6a2`, при одинаковом Git tree. В CI-аудите используется фактически запущенный удалённый head. Точные head/merge commit bytes и полные ответы GitHub Git API находятся в `metadata/`; `source-tree-files-sha256.json` сохраняет SHA-256 всех 2 825 файлов дерева коммита, включая исторические данные. Полная временная копия исходного дерева не включена в этот пакет.

`metadata/workflow-run-inventory.json` и `workflow-summary.json` задают полный состав действительно наблюдавшихся workflows, attempts, jobs и skipped/failed/successful step outcomes. Для каждого workflow сохранены полные run/jobs/artifacts API payloads, декодированные оригинальные job logs в детерминированном gzip и **все исходные artifact ZIP без изменения байтов**. Size и SHA-256 ZIP сверены с GitHub metadata.

Каждый `member-inventory.json` перечисляет **все** члены соответствующего ZIP, их размеры и SHA-256. У всех членов проверены CRC, ограничения размеров, path traversal, duplicate names, symlinks и строгий JSON. Полная информация остаётся в оригинальном ZIP; отдельные `members/` содержат удобные для просмотра и semantic replay текстовые reports/runtime evidence. Большие браузерные изображения, вложенный offline distribution и сгенерированные модели не дублируются в Git: их можно извлечь из соответствующего ZIP и сверить с полным member inventory.

`bundle.json` связывает полный состав пакета с файлами, исходными run/artifact IDs и точными Git objects. Основной semantic replay охватывает все пять прежних раскрытых model suites: bilingual, isolated, fixture, прежний holdout и challenge. Остальные workflows полностью сохранены с их исходными outcomes; дополнительный аудит браузерных и historical replay reports находится в отдельном отчёте. Запись об отсутствии раскрытой копии binary member не означает утрату этого member.

Проверка из корня репозитория (выходной файл должен быть новым и находиться снаружи пакета):

```bash
python -m evidence_tools.bundle \
  --package data/selector_v11_ci_2026-12-08 \
  --repository . \
  --output build/selector-v11-evidence-recomputed.json \
  --require-model-quality
```

Итоговый аудит сохранён отдельно в `data/selector_v11_bundle_audit_2026-12-08.json`; полный raw/pipeline пересчёт, исходные gates, все прежние семь residual outcomes и вновь наблюдавшиеся ошибки — в `data/selector_v11_error_analysis_2026-12-08/`. Сохранность доказательств, прохождение исходных gates и отсутствие ошибок — разные результаты. Исторический offline replay `216/216` не подставляется вместо фактического нового model inference.

Аудит повторно обрабатывает исходные model responses кодом точного evaluated commit; новых model calls, браузерных запусков или Lean kernel запусков он не выполняет. Старые v5–v10 данные, gold и thresholds не переписаны. Новый prospective bilingual holdout не оценивается этим CI. Пакет не утверждает независимую человеческую разметку, тест физической гарнитуры или научную валидность содержания карточек. Повторные контролируемые эксперименты и дальнейший v11.1 являются отдельными пакетами и версиями.
