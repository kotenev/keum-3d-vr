# Немодельные CI опубликованной версии a6c42eb

Снимок завершённых GitHub Actions для [`a6c42eb650904e10a2b7c97e2cde182e401503d5`](https://github.com/kotenev/keum-3d-vr/commit/a6c42eb650904e10a2b7c97e2cde182e401503d5). Все три workflow завершились `success`. Полные run/jobs/artifact metadata и журналы в gzip сохранены здесь; [summary.json](summary.json) содержит машинную сводку, [manifest.json](manifest.json) — SHA256 и размеры файлов.

| Проверка | Реальный запуск | Наблюдаемый результат |
| --- | --- | --- |
| Concept engine | [47681068257](https://github.com/kotenev/keum-3d-vr/actions/runs/47681068257) | 627 тестов за 58,293 с; 581 provenance record; экспорт и проверка 581 × 3 файлов SVG / JSON / glTF |
| Reconstruction | [47681068206](https://github.com/kotenev/keum-3d-vr/actions/runs/47681068206) | 65 тестов и дополнительный набор из 5 тестов; браузерный workbench smoke, calibration / OCR integrity, traceability и проверки изображений завершились успешно |
| Документация | [47681068127](https://github.com/kotenev/keum-3d-vr/actions/runs/47681068127) | `mkdocs build --strict` прошёл; `mkdocs gh-deploy --force` штатно пропущен для pull request |

CI выполнял merge checkout `a9b4181e5d83055958719bc3f31e28854d0f6f92`. Сохранённая GitHub запись commit и журналы подтверждают checkout; его tree `bac795bb25bd528462fa3857c288a1fd695dfb8a` совпадает с деревом опубликованного head.

Для этих трёх запусков сохранены metadata экспортных artifact, но их ZIP не скачивались и локальная проверка CRC их содержимого не заявляется. Числа тестов и экспорта подтверждаются исходными полными журналами, а не новым локальным запуском. Каждый gzip сохраняет точные UTF-8 байты строки, возвращённой GitHub connector, включая окончания строк; [job-log-inventory.json](job-log-inventory.json) связывает сжатую и распакованную форму.

Это свидетельства тестов, экспорта и документации. Оценки качества модели в этом пакете нет. Отдельный [offline/WebXR пакет](../offline-webxr/README.md) содержит полный оригинальный браузерный artifact и повторный аудит записанных диагностик.
