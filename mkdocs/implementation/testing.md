# Верификация, тесты и критерии приёмки

## Локальная проверка

```bash
python3 -m unittest discover -s vector_engine -p 'test_*.py'
python3 -m unittest discover -s concept_engine -p 'test_*.py'
PYTHONPATH=concept_engine python3 -m unittest discover -s knowledge_service -p 'test_*.py'
python3 -m unittest discover -s reconstruction -p 'test_*.py'
python3 -m unittest discover -s web_support -p 'test_*.py'
python3 -m concept_engine.replay_deferred_followup
python3 -m concept_engine.review_backlog docs --output mkdocs/current-status.md --check
python3 vector_engine/graph_engine.py --preset all --output /tmp/keum_exports
python3 -m pip install -r requirements-docs.txt
mkdocs build --strict
```

Сервис знаний использует прежний module path `concept_engine`; Docker и integration CI устанавливают его сами. Для ручного запуска в PowerShell предварительно задайте `$env:PYTHONPATH = "concept_engine"`.

## Инварианты

| ID | Проверка | Ожидаемое |
|---|---|---|
| INV-01 | Уникальность ID | $|V|=|\mathrm{unique}(V)|$ |
| INV-02 | Ссылочная целостность | $\forall e=(u,v),\;u,v\in V$ |
| INV-03 | Конечность координат | $\forall x,\;|x|<\infty$ |
| INV-04 | Схема JSON | `keum.graph.v1` |
| INV-05 | XML | SVG успешно парсится |
| INV-06 | glTF | валидная структура буферов/аксессоров |
| INV-07 | Детерминизм | идентичные байты при одинаковых входах |
| INV-08 | Размерность | координаты имеют длину 3 |
| INV-09 | Поток (будущий солвер) | $\|\dot q-Bf-s\|\le\varepsilon$ |
| INV-10 | Фаза (будущий солвер) | $r(t)\in[0,1]$ |

## Геометрическая точность

Для каждой исходной схемы нужны: контрольные точки, восстановленные примитивы, масштаб, поворот, топологические признаки, RMSE и отметка ручной проверки. Пока этих измерений для всех 49 изображений нет.

## Контроль документации

`mkdocs build --strict` выявляет многие битые ссылки и предупреждения сборки. Проверку реального MathJax/MathML в браузере нужно проводить отдельно: наличие TeX-формулы в Markdown не гарантирует правильную отрисовку на всех устройствах.

## Статус

Тесты проверяют генераторы, метаданные и источниковые локаторы, цепочки повторяемых импортов, блокировки журнала, инструменты реконструкции, разделение эмпирических данных, модели и сервисные контракты. Отдельные браузерные проверки используют реальные локальные интерфейсы и экспортируемые файлы. Ни один результат тестов не удостоверяет физическую теорию, личность рецензента или точность всех изображений.

GitHub Actions запускает Windows-тест конкурентного редакторского журнала, браузерные проверки офлайн-архива и разметчика, а также настоящий Docker integration с Qdrant, Neo4j и Ollama. Последний сохраняет метрики, ответы и исходы диагностики до обязательного финального gate. Его успешный execution не может скрыть неуспешный diagnostic status. Прежние holdout/challenge после использования при разработке считаются известными регрессионными наборами; независимый новый holdout требует отдельного автора и слепого intake.
