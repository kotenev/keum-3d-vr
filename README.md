# KEUM · интерактивный 3D/VR-атлас Kathara–Eckasha

**Что это:** исследовательский симулятор и атлас с каталогом **581 концепции**, **612 библиографическими записями** и воспроизводимыми математическими моделями. Это **не научная теория о реальной Вселенной**.

## Текущее дополнение — 04.12.2026

Реализованы [усиленная проверка противоречий и отзыв ошибочных решений](mkdocs/metadata-audit-update-2026-12-04.md), [разделение противопоставленных утверждений и расхождений источников](mkdocs/claim-oppositions.md), [графовая диффузия, проекции и наблюдаемость](mkdocs/research-graph-dynamics.md), [доступ к доказательствам через CLI/API](mkdocs/research-access.md) и [ручная верификация изображений v2](mkdocs/manual-review-v2.md).

Исследовательский реестр содержит 14 математических утверждений с изложенными доказательствами, 2 эмпирические гипотезы без выполненных опытов и 31 запись чтения с точным объёмом. Для 77 тематических связей локализованы фрагменты: 78 записей атрибуции на 37 различных PDF-страницах и в двух HTML-разделах; ещё 7251 связь ожидает такой проверки. [Последнее дополнение: метаданные и отрывки по филлотаксису](mkdocs/bibliography-primary-review-2026-12-04.md). [Отчёт о предыдущем этапе и открытых ограничениях](mkdocs/implementation-update-2026-12-04.md). Разделы версий ниже сохраняют историю предыдущих этапов и их тогдашние числа.

Исправлены также [русские запросы цитирования в политике RAG v2](mkdocs/rag-regression-update-2026-12-04.md). Исходный провал challenge сохранён; его повторная оценка после исправления явно отмечена как регрессия на известных вопросах.

Найдены и проверены [49 исходных изображений и поздний корпус из 33 изображений](mkdocs/source-recovery-2026-12-04.md). Добавлены безопасный импорт пользовательского архива, полный повтор автоматической обработки 49 оригиналов и очередь ручного рассмотрения; экспертные статусы остаются открытыми.

## Запуск

1. Установите Python 3 (если ещё не установлен).
2. Из каталога проекта выполните `python3 serve.py`.
3. Откройте `http://localhost:8000` в Chrome, Edge или Firefox.
4. Для WebXR используйте поддерживаемую VR-гарнитуру и браузер; кнопка `ENTER VR` появится, если WebXR доступен. Для удалённого доступа нужен HTTPS.

**Важно:** библиотеки Three.js загружаются из `cdn.jsdelivr.net`, поэтому при первом запуске нужен интернет. В офлайн-среде замените import map в `index.html` на локальные файлы Three.js и addons.

## Управление

- Левая кнопка мыши — вращение камеры, колесо — приближение, правая кнопка — перемещение.
- Выпадающий список — выбор композиции, чекбоксы — слои.
- Ползунки — скорость, визуальная связь, дыхание и условная проекция 15D→3D.
- Поиск — 581 концепция, нажатие на термин показывает описание.
- Нажатие на узел сцены показывает связанную концепцию.
- Пауза, сброс камеры, координатные оси.

## Структура

- `index.html` — интерфейс
- `src.js` — процедурная 3D-сцена и взаимодействия
- `data/catalog.json` — 581 концепция
- `docs/MATHEMATICAL_MODEL.md` — математическая постановка и границы
- `docs/TRACEABILITY.md` — прослеживаемость изображений к слоям
- `serve.py` — локальный сервер

## Лицензии и источники

Текстовый каталог подготовлен из рабочего реестра пользователя. Визуализация процедурная, оригинальные сканы в проект не включены. Three.js имеет лицензию MIT. Авторские термины Keylontic Science используются исключительно для исследования и сравнительной систематизации.

## Version 2 — shared graph engine

- Open `/vector_engine/editor.html` for an interactive drag-and-edit graph studio with SVG, JSON, and glTF export.
- Run `python3 vector_engine/graph_engine.py --preset all --output vector_engine/graph_exports` to regenerate 12 graph families.
- The 3D viewer accepts `?graph=kathara` (built-in) or `?graph=custom` after opening a graph in the editor.
- Technical specification: `docs/GRAPH_ENGINE_V2.md`.
- Run tests with `python3 -m unittest discover -s vector_engine -p 'test_*.py'`.

## Документация MkDocs

Подробный математический и архитектурный справочник расположен в [`mkdocs/`](mkdocs/index.md). Конфигурация — [`mkdocs.yml`](mkdocs.yml).

```bash
python3 -m pip install -r requirements-docs.txt
mkdocs serve
# или проверить сборку:
mkdocs build --strict
```

После настройки GitHub Pages на ветку `gh-pages` сайт можно открыть по адресу https://kotenev.github.io/keum-3d-vr/ . Формулы написаны в LaTeX, а отдельная глава содержит нативные примеры MathML. Документация отличает реализованные алгоритмы от математических спецификаций и эзотерических утверждений.


## KEUM 3.1 — индивидуальные конструкции и проверка точности

Добавлены [19 специализированных геометрических представлений](mkdocs/implementation/source-aware-models.md), [количественные метрики](concept_engine/fidelity.py) (RMSE, Chamfer, топология), [реестр происхождения](concept_engine/provenance.py) всех 412 понятий и автоматические тесты. Исходные изображения пока не размечены метрологически; специализированная геометрия является интерпретацией, а не точной копией.

```bash
python3 -m unittest discover -s concept_engine -p 'test_*.py'
python3 concept_engine/export_all.py --output vector_engine/graph_exports
python3 concept_engine/provenance.py --output build/provenance_412.json
```


## KEUM 3.2 — реконструкция 49 исходных схем

Добавлен [OpenCV-пайплайн](reconstruction/pipeline.py) извлечения линий, окружностей и контуров, [интерфейс ручной проверки](reconstruction/review.html), [QA-отчёт 49 изображений](reconstruction/results/QA_REPORT.md) и [манифест с SHA-256](reconstruction/results/manifest.json). Обработаны 49 оригинальных JPG; полученные SVG являются **непроверенными кандидатами**, а не геометрически точными реконструкциями.

```bash
python3 -m pip install -r reconstruction/requirements.txt
python3 -m unittest discover -s reconstruction -p 'test_*.py'
python3 reconstruction/pipeline.py --sources /path/to/49/images --output build/reconstruction
```

Подробности: [MkDocs — реконструкция 49 изображений](mkdocs/implementation/image-reconstruction.md).


## KEUM 3.3 — ручная проверка 49 схем и привязка 412 понятий

Запустите `python3 serve.py` и откройте [инструмент разметки](reconstruction/manual_workbench.html) по адресу `http://localhost:8000/reconstruction/manual_workbench.html`. Загрузите локально оригинальный JPG и соответствующий `candidates.json`, поставьте контрольные точки и экспортируйте JSON проверки.

- [Связи всех 412 понятий с исходными изображениями](reconstruction/results/concept_image_links_412.json) — **77 конкретных подсказок**, **335 неразрешённых**, **0 подтверждённых**.
- [Валидатор ручных проверок](reconstruction/validate_reviews.py) — контроль источника, геометрических точек, статуса, RMSE/Chamfer.
- [MkDocs — методика](mkdocs/implementation/image-reconstruction.md).

Оригинальные 49 изображения и полный набор кандидатов OpenCV остаются локальными материалами и не размещены публично. Отметки `verified` могут появляться только после реальной экспертной проверки.


## KEUM 3.4 — ещё 10 оригинальных JPG (59 файлов, 58 уникальных)

В каталог [`reconstruction/sources/additional_10/`](reconstruction/sources/additional_10/) добавлены оригиналы `66261.jpg`, `66264.jpg`, `66267.jpg`, `66270.jpg`, `66273.jpg`, `66276.jpg`, `66279.jpg`, `66282.jpg`, `66285.jpg`, `66288.jpg` без изменения байтов. Сводный [манифест 59 позиций](reconstruction/results/corpus_59.json) содержит SHA-256 и размеры; дубликат старых № 2/48 сохранён как исторический факт.

[Галерея в MkDocs](mkdocs/implementation/additional-ten-images.md). Новые схемы пока не прошли геометрическую и семантическую проверку.

```bash
python3 reconstruction/process_additional.py --output build/reconstruction_50_59
```


## KEUM 3.4 — десять новых источников и 81 концепция

Основной [каталог](data/catalog.json) расширен с 412 до **493** записей (16 категорий), сохранив ID 1–412. Новые ID **413–493** связаны с десятью загруженными изображениями `66261.jpg`–`66288.jpg`.

- [10 оригинальных JPG](reconstruction/sources/additional_10/)
- [Общий манифест: 59 позиций / 58 уникальных файлов](reconstruction/results/corpus_59.json)
- [81 новая запись: формулы и статус научной проверки](data/new_concepts_mathematics.json)
- [Связи 493 концепций с изображениями](reconstruction/results/concept_image_links_493.json)
- [MkDocs: энциклопедия десяти новых изображений](mkdocs/encyclopedia/additional-ten-images.md)

```bash
python3 -m pip install -r reconstruction/requirements.txt
python3 reconstruction/process_additional.py --output build/reconstruction_50_59
python3 concept_engine/export_all.py --output build/concepts
python3 -m unittest discover -s concept_engine -p 'test_*.py'
```

Новые формулы описывают геометрические или графовые структуры и не служат доказательством эзотерических физических утверждений. Новые изображения ещё не прошли полную ручную геометрическую проверку.


## KEUM 3.5 — научная и эзотерическая библиография

Реестр из **493 концепций** дополнен классифицированными библиографическими связями с **49 фундаментальными источниками**. Для каждой записи добавлено поле `bibliography.reference_ids` и статусы проверки источника. Ссылки являются тематическими: точные страницы первоисточников пока не подтверждены.

- [База источников (JSON)](data/references.json)
- [Расширенная библиография MkDocs](mkdocs/bibliography-expanded.md)
- [Указатель литературы по 493 концепциям](mkdocs/references-by-concept.md)
- [Валидатор библиографии](concept_engine/validate_bibliography.py)

```bash
python3 concept_engine/validate_bibliography.py
```


## KEUM 3.6 — критическое издание Бэббитта

Реестр расширен с **493 до 569 концепций** (новые ID 494–569) на основании 33 предоставленных изображений: 31 страница/таблица книги Edwin D. Babbitt и 2 алхимические композиции неизвестной атрибуции *The Principles of Light and Color*, цветные таблицы и две дополнительные алхимические композиции. Добавлена [научно-критическая глава MkDocs](mkdocs/encyclopedia/babbitt-critical-edition.md) с привязкой к страницам и формулам TeX, [генератор четырёх SVG](reconstruction/babbitt_vector.py) и [тесты](reconstruction/test_babbitt_vector.py). Указаны исторические, эзотерические и современные физические объяснения отдельно. Оригинальные пользовательские JPG в текущем рабочем наборе недоступны. Отдельно проверен публичный скан второго издания 1896 года: 69 атрибуций к 30 различным страницам и таблицам, с локаторами и SHA-256; это не устанавливает тождество исходных JPG. Подробности — в [журнале атрибуций](mkdocs/page-attribution.md).

```bash
python3 reconstruction/babbitt_vector.py --output build/babbitt_svg
python3 -m unittest discover -s reconstruction -p 'test_babbitt_vector.py'
python3 concept_engine/validate_bibliography.py
```


## KEUM 3.7 — Фибоначчи и золотая спираль

Реестр расширен с 569 до **581 концепции** (ID 570–581). Добавлены математические свойства Фибоначчи, логарифмическая спираль, золотой угол, модель филлотаксиса и отдельные карточки для эзотерической символики из предоставленного текста Веданы Миллер. Научные математические свойства не смешиваются с неподтверждёнными заявлениями о денежных или энергетических эффектах.

- [Глава MkDocs с формулами TeX](mkdocs/encyclopedia/fibonacci-sacred-geometry.md)
- [SVG-генератор](reconstruction/fibonacci_vector.py)
- [Автотесты](reconstruction/test_fibonacci_vector.py)
- [Онтология 581 концепции](astronomy/ontology_581.json)
- [Прослеживаемость до 581 концепции](reconstruction/results/concept_image_links_581.json)

```bash
python3 reconstruction/fibonacci_vector.py --output build/fibonacci_svg
python3 -m unittest discover -s reconstruction -p 'test_fibonacci_vector.py'
python3 concept_engine/validate_bibliography.py
```
