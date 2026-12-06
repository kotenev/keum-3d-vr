# Текущий CI: offline / WebXR

Проверен завершённый [GitHub run 47676281547](https://github.com/kotenev/keum-3d-vr/actions/runs/47676281547) для commit `134ce24b72a0ab1aff68c0ca59d4c3d244d73653`. Оба задания (`offline`, `windows-editorial`) завершились успешно. Обновление GitHub после завершения: 2026-12-06 20:00:58 MSK.

## Исходные свидетельства

`artifact.zip` — полный оригинальный GitHub artifact `15998748221` (`keum-offline-atlas`), 10,471,345 байт. SHA-256 `a425238d05ee2d785670c97f98290283e43ca4e5e512cb3b41ed4b421103410c` совпадает с опубликованным GitHub digest. CRC всех 17 файлов и вложенного offline-архива (46 файлов) проверены. Извлечённые отчёты, два capture, два исходных CI audit JSON и два PNG сохранены без изменения байтов. Все остальные материалы остаются доступны в оригинальном ZIP.

Сохранены полные JSON метаданные run/jobs/artifacts, а также сжатые полные текстовые журналы обоих jobs. Контрольные суммы исходных и сохранённых файлов находятся в `artifact-inventory.json`, `job-log-inventory.json` и `manifest.json`.

## Фактический результат

| Проверка | Результат |
|---|---:|
| WebXR browser scenarios | 12 / 12 |
| Offline browser checks | 5 / 5 |
| Editorial browser checks | 6 / 6 |
| Python web_support tests в Linux job | 14 / 14 |
| Editorial locking / append / HTTP tests в Windows job | 24 / 24 |

Ошибок страниц и внешних запросов в отчётах нет. Канонические записи не изменялись, решения и человеческие рецензии не создавались. Windows job также подтвердил `verified_exact_replay` для исторических и текущих данных источников.

Оба capture независимо повторно проверены против файлов указанного immutable commit: исходные CI audits воспроизводятся точно по всем полям проверки. В отдельных `atlas-commit-audit.json` и `knowledge-commit-audit.json` добавлена привязка к commit вместо исходного `working_files`; оригинальные CI audit JSON сохранены отдельно. Atlas содержит 24, knowledge — 22 retained samples; потерь samples нет. В обеих сценах наблюдаются два входа, два завершённых сеанса, stereo pose, два контроллера, приостановка выбора и восстановление desktop controls.

GitHub использовал PR merge checkout `3eac89ef2a09421aa7cdb93f9063c26236577aee`. Это записано отдельно от PR head SHA. Все семь source fingerprints из WebXR report совпали с файлами commit `134ce24b72a0ab1aff68c0ca59d4c3d244d73653`.

## Визуальный обзор и пределы проверки

`atlas-vr.png` показывает оба stereo viewport, атлас, лучи контроллеров и выбранную запись 171. `knowledge-vr.png` показывает оба viewport и контролируемую цель `test:a`: harness сначала проверяет загрузку полного графа, затем намеренно загружает двухузловую тестовую схему для воспроизводимого picking. Это не снимок полного графа.

Использовались Chromium 151.0.7922.34 и IWER 2.9.1 с профилем `metaQuest3`. `physical_headset_tested`, `hardware_identity_attested`, `hardware_qualified` и `manual_scenarios_verified` остаются `false`. Захваты и снимки не подтверждают физическую гарнитуру, оптическую читаемость, комфорт, аппаратную задержку или точность tracking. Четыре source bindings capture подтверждают совпадение полученных файлов, а не идентичность всего исполненного браузером кода.

Ни старые архивы, ни исходный код, ни workflow в процессе сохранения этого пакета не изменялись.
