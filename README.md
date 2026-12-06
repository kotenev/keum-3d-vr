# KEUM · интерактивный 3D/VR-атлас Kathara–Eckasha

**Что это:** исследовательский симулятор и атлас с каталогом **581 концепции**, **613 библиографическими записями** и воспроизводимыми математическими моделями. Это **не научная теория о реальной Вселенной**.

## Текущее дополнение — 06.12.2026

[Продолжение реализации](mkdocs/implementation-update-2026-12-06.md) расширяет проверенный Lean-пакет до **87 деклараций** с точным покрытием 14 исходных математических утверждений: **10 полностью, 4 частично**. Новые доказательства охватывают ядро и ранг взвешенного лапласиана, компонентную массу, граничные случаи Эйлера, производные Kuramoto и частоты конечного кольца. [Матрица доказательств и недоказанные обязательства](mkdocs/formal-proofs.md) фиксируют границы каждого результата.

[Двуязычный RAG](mkdocs/rag-update-2026-12-06.md) использует BM25, нормализацию русских и английских запросов и восемь записей видимого контекста. Исходный неуспешный запуск 41/60 сохранён; улучшения оцениваются отдельно. [Новые чтения и DOI alias](mkdocs/source-review-2026-12-06.md) дают 11 дополнительных атрибуций, а [анализ опубликованного филлотаксиса](mkdocs/published-phyllotaxis-2026-12-06.md) воспроизводит таблицы, 15 выбранных примеров и три открытых замечания к источнику.

[Текущее состояние](mkdocs/current-status.md): **613 записей**, **526 нормализованных DOI**, **7329 тематических пар**, **93 атрибуции** для **88 пар**; **7241 пара** ещё требует отрывка. Для будущего испытания гарнитуры доступен [локальный экспорт WebXR-диагностики](mkdocs/webxr-validation.md). Числа предыдущего этапа ниже сохранены как исторический срез.

[Сохранённые CI и полные свидетельства](mkdocs/ci-evidence-2026-12-06.md) подтверждают реальный Qwen2.5:3b-прогон **52/60** на первом раскрытом двуязычном наборе, **12/12 WebXR-сценариев** в IWER и работу Neo4j/Qdrant на commit `552de37`. Второй набор из **60 вопросов с 48 разными положительными целями**, составленный отдельным ИИ-автором после фиксации кода, дал **45/60 raw и 46/60 pipeline** и не прошёл два исходных порога. Его первый результат сохранён полностью. После разбора ошибок оба набора проверяются как раскрытая регрессия; новый поиск обеспечивает **40/40** полных положительных контекстов в каждом. Для аппаратной проверки VR добавлены аудитор диагностических JSON и пакет из **18 незаполненных ручных сценариев** для двух сцен; эмуляция не выдаётся за испытание физической гарнитуры.

## Предыдущее дополнение — 04.12.2026

Реализованы [офлайн-атлас, единая очередь проверки и дальнейшие инструменты](mkdocs/deferred-implementation-2026-12-04.md). [Текущее состояние](mkdocs/current-status.md) генерируется из канонических файлов: **612 записей**, **525 нормализованных DOI**, **7328 тематических пар**, **82 атрибуции** для **79 пар**; ещё **7249 пар** требуют локализации отрывка. Это разные единицы учёта. Число самостоятельных произведений после полной проверки тождества пока не установлено.

Исследовательский реестр содержит **14 математических утверждений с изложенными доказательствами**, **2 эмпирические гипотезы без выполненных опытов** и **33 записи чтения с точным объёмом**. Новые четыре фрагмента Prusinkiewicz относятся к страницам 303, 311, 312 и 313; полный текст и универсальность модели независимо не подтверждены. Исправление года *Electromagnetic Field Theory* на 2012 сохраняет прежнюю редакцию и противоречащий депозит Crossref 2013. [Материалы и границы нового исследования](mkdocs/deferred-source-review-2026-12-04.md).

[Редакторский интерфейс](mkdocs/editorial-review.md) поддерживает черновики, сравнение версий, проверяемый журнал решений и подготовку предложений. [Локальный кеш источников](mkdocs/private-source-cache.md) проверяет байты и локаторы без повышения научного статуса. [Реконструкция](mkdocs/manual-review-v2.md) поддерживает раздельные точки подгонки и проверки, настраиваемые лимиты и необработанные OCR-кандидаты. [Протокол эксперимента](mkdocs/empirical-execution.md) сохраняет границу реальных и синтетических данных.

Предыдущие этапы: [восстановление исходных изображений](mkdocs/source-recovery-2026-12-04.md), [метаданные и филлотаксис](mkdocs/bibliography-primary-review-2026-12-04.md), [история RAG](mkdocs/rag-regression-update-2026-12-04.md). Разделы версий ниже сохраняют исторические числа своего этапа.

## Запуск

1. Установите Python 3 и распакуйте репозиторий или архив `keum-offline.zip` из GitHub Actions **KEUM offline atlas**.
2. Из каталога проекта выполните `python serve.py` (в некоторых системах команда называется `python3`).
3. Откройте `http://localhost:8000` в современном браузере с WebGL.
4. Выберите атлас, граф знаний, математические модели или очередь проверки по ссылкам в интерфейсе.

Three.js **0.170.0** и необходимые дополнения включены локально с лицензией MIT и проверяемым манифестом. Для этих страниц установка npm/pip-пакетов и интернет не нужны. Снимки графа и очереди привязаны к данным архива; полный checkout строит их из текущих реестров.

Для WebXR нужны совместимые гарнитура и браузер; удалённый доступ требует HTTPS. Проверка настольного WebGL не является испытанием VR-гарнитуры. Локальный сервер слушает только loopback; другой порт задаётся `python serve.py --port 8001`.

```bash
python -m web_support.offline verify
python -m web_support.offline bundle --output build/offline/keum-offline.zip
python -m concept_engine.editorial_server
```

Редактор решений запускается отдельно и печатает свой локальный адрес. Он доступен из полного checkout; статический офлайн-архив содержит только просмотр очереди. Сервисы поиска Qdrant/Neo4j/Ollama устанавливаются отдельно по [инструкции платформы](knowledge_service/README.md).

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
