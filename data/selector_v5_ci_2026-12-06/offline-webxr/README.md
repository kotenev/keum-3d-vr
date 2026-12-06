# Offline / WebXR: CI a6c42eb

Проверяемый head: [`a6c42eb650904e10a2b7c97e2cde182e401503d5`](https://github.com/kotenev/keum-3d-vr/commit/a6c42eb650904e10a2b7c97e2cde182e401503d5). Реальный [GitHub Actions run 47681068173](https://github.com/kotenev/keum-3d-vr/actions/runs/47681068173) завершился `success`; оба задания, `offline` и `windows-editorial`, успешны. Полные исходные metadata находятся в `github-run.json`, `github-jobs.json` и `github-artifacts.json`.

## Проверенные результаты

| Проверка | Результат | Первичный отчёт |
| --- | ---: | --- |
| WebXR: сессии, контроллеры, приостановка, выход и повторный вход | 12/12 | [webxr-report.json](webxr-report.json) |
| Фактический offline архив с запрещёнными внешними запросами | 5/5 | [offline-report.json](offline-report.json) |
| Editorial workbench и неподтверждённые черновики | 6/6 | [editorial-report.json](editorial-report.json) |
| Linux web_support tests | 14/14 | [github-job.log.gz](github-job.log.gz) |
| Windows editorial tests | 24/24 | [github-windows-job.log.gz](github-windows-job.log.gz) |

Ошибок страниц и внешних запросов в отчётах нет. Editorial smoke не изменил канонические записи, не добавил решения и не создал человеческие рецензии. Журнал Windows также содержит `verified_exact_replay` для исторических и текущих исходных байтов. Полная машинная сводка — [validation.json](validation.json).

## Исходные байты и точный повторный аудит

[artifact.zip](artifact.zip) — полный оригинальный GitHub artifact **16000634352**, **10 469 902 байта**. SHA256 совпал с GitHub metadata:

```text
85e186da4301cc10e0ddeced433014c3943fb07aa1a06d2917254b1e2cea206a
```

CRC всех 17 членов ZIP проверен. [artifact-inventory.json](artifact-inventory.json) содержит SHA256, размеры и CRC каждого члена и связывает извлечённые копии с исходным ZIP. Два полных job log сохранены без потерь в gzip; их сжатые и распакованные хеши записаны в [job-log-inventory.json](job-log-inventory.json).

Реальный PR checkout — `a9b4181e5d83055958719bc3f31e28854d0f6f92`. Его tree `bac795bb25bd528462fa3857c288a1fd695dfb8a` совпадает с опубликованным head. Все семь отпечатков исходников из браузерного отчёта сверены с неизменяемыми Git-объектами `a6c42eb`.

Исходные [atlas-diagnostics.json](atlas-diagnostics.json) и [knowledge-diagnostics.json](knowledge-diagnostics.json), а также CI-аудиты сохранены побайтово. Для повторного аудита выполнен точный `web_support/xr_evidence.py` из `a6c42eb`, без импорта рабочей копии; обращения Git выполнялись с отключёнными replace objects. [Atlas audit](atlas-commit-audit.json) и [knowledge audit](knowledge-commit-audit.json) полностью воспроизвели содержательную часть исходных CI-аудитов; только привязка working files заменена явным именем проверенного коммита.

Atlas содержит 24 сохранённых состояния, knowledge — 27; пропусков состояний нет. В каждой записи наблюдаются два входа и две завершённые сессии, стереопоза, два контроллера, выбор, приостановка и восстановление desktop controls. Повторный аудит проверяет записанную структуру и привязку байтов; нового браузерного запуска локально не было.

## Визуальный обзор и пределы проверки

Проверены исходные [atlas-vr.png](atlas-vr.png) и [knowledge-vr.png](knowledge-vr.png), их хеши совпадают с отчётом. На обоих изображениях видны два стереовида и подпись выбранного объекта. Knowledge screenshot относится к специально загруженной синтетической сцене из двух узлов `test:a` / `test:b`; это не снимок всего графа. Полный граф предварительно проверяется самим CI-сценарием. Наблюдения зафиксированы в [visual-review.json](visual-review.json).

Среда — Chromium 151.0.7922.34, IWER 2.9.1, профиль `metaQuest3`, stereo. Поля `physical_headset_tested`, `hardware_identity_attested`, `hardware_qualified` и `manual_scenarios_verified` остаются **false**. Проверка не устанавливает физическую модель гарнитуры, удобство ношения, результаты ручных сценариев или одобрение оператора. Научные и модельные показатели качества этим пакетом не оцениваются.

## Запуск точного offline ZIP

[keum-offline.zip](keum-offline.zip) — исходный член `offline/keum-offline.zip` внешнего artifact, извлечённый без пересборки. Его 46 членов прошли CRC; размер — **1 672 537 байт**, SHA256 — `b74530d577104ff30ed13174c7c8edfe23f9dc76cfcdcac0934665c67b045247`. [offline-distribution.json](offline-distribution.json) сохраняет эти сведения и исходный `START_HERE.txt`.

Распакуйте ZIP, перейдите в каталог с `serve.py`, выполните `python serve.py` и откройте `http://localhost:8000`. Нужны локальный Python 3 и браузер с WebGL. Атлас, graph studio и knowledge graph не требуют интернета или установки пакетов; WebXR требует совместимого оборудования. Сервисы LLM / Neo4j / Qdrant, приватные архивы и решения человеческой рецензии в статический пакет не входят.

[manifest.json](manifest.json) связывает размер и SHA256 всех файлов этого пакета, кроме самого себя. Прежние CI-архивы и исходный код при сохранении не изменялись.
