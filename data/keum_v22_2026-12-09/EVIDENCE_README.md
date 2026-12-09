# KEUM 2.2: воспроизводимая проверка RAG и очередь библиографии

Срез 2026-12-09. Проверены сохранённые CI-артефакты PR #13 и последующий postmerge аудит библиографии. Новых LLM-ответов в этом пакете нет. Исходные ZIP, вопросы, gold-разметка, старые engine-модули и workflow сохранены без изменений.

## Результат RAG

Отдельный opt-in адаптер `research_tools.keum_v22_selector` улучшает результат объединённого конвейера **с 208/216 до 215/216** на прежних 216 вопросах. Сырые ответы модели остаются **203/215**; один случай с пустым контекстом оценивается только как результат конвейера. Исправлено 7 из 8 исходных ошибок; регрессий нет.

| Набор | Случаи | Raw LLM, exact | Старый pipeline, exact | Новый opt-in pipeline, exact | Регрессии |
|---|---:|---:|---:|---:|---:|
| bilingual | 60 | 58/60 | 59/60 | 60/60 | 0 |
| isolated | 60 | 53/60 | 54/60 | 59/60 | 0 |
| challenge | 36 | 34/35 | 35/36 | 36/36 | 0 |
| holdout | 28 | 26/28 | 28/28 | 28/28 | 0 |
| standard | 32 | 32/32 | 32/32 | 32/32 | 0 |

Исправления применяются только после валидного JSON-ответа модели: точные именованные предметы классификации, уникальное совпадение полного описания предмета со страницей, две отдельные карточки с указанными страницами, буквальная оговорка о научной достоверности и отказ при отсутствии запрошенного DOI. Номера случаев, gold ID и ранжировочные баллы в выборе не используются. Русские формы существительных на `-ение` нормализуются перед применением существующих явных RU/EN соответствий.

**Осталась ошибка `isolated-20261206-002`.** Вопрос про глаз внутри центрального треугольника требует семантического сопоставления отношения. Модель выбрала `concept:416` вместо `concept:465`; узкие текстовые правила не дают оснований переопределять этот выбор. Полный текст случая и обе оценки сохранены в `evidence/isolated-candidate.json`. Флаг `all_historical_failures_corrected` остаётся `false`.

Эти вопросы ранее доступны разработчику, разметка AI-authored. Replay служит регрессионной проверкой и не является новым слепым тестом, новой модельной инференцией, независимой человеческой проверкой или научной валидацией содержания каталога. Старые raw gates не изменены. Новый адаптер вызывается явно; существующий сервис и старые CI workflow продолжают использовать замороженный v10.

## Как воспроизвести

Из корня репозитория запустить в новый каталог:

```bash
python -m research_tools.keum_v22_evidence_bundle \
  --manifest data/keum_v22_2026-12-09/evidence-inputs/manifest.json \
  --output build/keum-v22-evidence-reproduction
python -m unittest research_tools.test_keum_v22_evidence research_tools.test_keum_v22_selector research_tools.test_keum_v22_evidence_bundle -v
```

Входной manifest фиксирует SHA-256 всех четырёх исходных ZIP, каждого читаемого члена ZIP и каждого benchmark. Три RAG ZIP сохранены целиком. Только bibliography ZIP `16223347620.zip` хранится двумя последовательными частями: 8 000 000 и 4 625 229 байт, поскольку исходный ZIP в base64 превышает ограничение 16 MiB одного запроса публикации. Manifest сохраняет исходные имя, размер 12 625 229 байт, SHA-256 и CI URL, а также порядок, размеры и SHA-256 обеих частей. Загрузчик проверяет каждую часть, соединяет их в памяти и проверяет хеш/размер исходного ZIP перед чтением его членов. ZIP читаются без распаковки путей. Новый output manifest фиксирует хеши всех результатов и новых исходников. Повторный запуск в непустой/существующий выходной каталог отклоняется. Полная очередь хранится в JSON gzip; сжатие детерминировано.

При необходимости точный исходный bibliography ZIP можно восстановить отдельно; существующий выходной файл не перезаписывается:

```bash
python - <<'PYZIP'
import json
from pathlib import Path
from research_tools.keum_v22_evidence_bundle import load_archive
inputs = Path("data/keum_v22_2026-12-09/evidence-inputs")
manifest = json.loads((inputs / "manifest.json").read_text())
artifact = next(row for row in manifest["artifacts"] if row["artifact_id"] == "16223347620")
payload = load_archive(inputs, artifact)
target = Path("build/16223347620.zip")
target.parent.mkdir(parents=True, exist_ok=True)
with target.open("xb") as handle:
    handle.write(payload)
print(artifact["sha256"], target)
PYZIP
```

Ожидаемый SHA-256 восстановленного ZIP: `a972a95342a4b5ba0b023b384538ea396b0de70248decbbb1a2d0248f4d20a23`. Такое хранение не меняет ни одного байта исходного архива и не меняет содержимое или смысл результатов.

Рабочий запрос с уже записанным ответом:

```bash
python -m research_tools.keum_v22_selector query \
  --query "Find the record about propagation and reflection of liquid waves on printed page 410." \
  --response '{"concept_ids": []}' \
  --output build/keum-v22-selector-answer.json
```

При отсутствии `--response` команда `query` использует существующие `KEUM_LLM_BASE_URL` и `KEUM_LLM_MODEL`. Для реального полного прогона команда `live` принимает `--benchmark`, `--model-metadata` (с именем и digest реальной модели), `--timeout`, `--request-timeout` и новый `--output`. Она сохраняет весь исходный live report вместе с отдельной оценкой новой политики; недоступный endpoint и невалидный ответ не считаются исправленными отказами. В этом срезе такой новый live прогон не проводился.

## Библиография: точное состояние

Все **2516** исходных находок учтены: **1572** имеют состояние `documented_variant`, **29** — `resolved`, **915** — `unresolved`. В открытой очереди **23** противоречия (`conflict`), **143** проверки DOI-идентичности (`identity_review`) и **749** возможных вариантов (`possible_variant`). Новых решений по метаданным: **0**; изменений канонических записей и повышения научного статуса утверждений: **0**.

| Поле | Открытые находки | Следующее проверяемое действие |
|---|---:|---|
| author | 750 | Прочитать авторскую строку на странице/в PDF издателя; отдельно рассмотреть инициалы, аффилиации, написание и идентичность людей. |
| doi | 143 | Проверить обе DOI-цели и издания; не объединять записи по близости названий. |
| year | 15 | Сохранить явно названные роли online/print/copyright; разные годы с одной и той же ролью остаются противоречием. |
| title | 5 | Проверить буквальное название конкретного издания с этой DOI. |
| type | 2 | Проверить тип публикации у издателя; dataset и reference-entry не эквивалентны. |

Полная очередь `evidence/bibliography-review-queue.json.gz` сохраняет каждое исходное наблюдение, URL, qualifier, статус и хеш. Пакет `evidence/bibliography-contradictions.json` содержит 23 приоритетных противоречия. Статус каждой строки ниже — **unresolved / awaiting source-specific publisher evidence**. Указанные DOI — локаторы для проверки, а не утверждение о доступности издательской страницы или подлинности научных результатов.

| DOI | Поле | Наблюдаемые значения | Следующий документ |
|---|---|---|---|
| 10.1007/bf01000168 | author | ["M. W. Buckalew", "Casey McDonagh"] / ["M. W. Buckalew Jr.", "Casey McDonagh"] | Авторская строка издателя |
| 10.1016/j.ijcrp.2023.200232 | author | ["Piyush Garg", "Ayushi Mendiratta", "Akshat Banga", "Anna Carolina Flumignan Bucharles", "Maria Victória Ferreira Piccoli", "Balakrishnan Kamaraj", "Rakhtan K. Qasba", "Vikas Bansal", "Jayaram Thimmapuram", "Robert Pargament", "Rahul Kashyap"] / ["Piyush Garg", "Ayushi Mendiratta", "Akshat Banga", "Anna Bucharles", "Maria Victoria Ferreira Piccoli", "Balakrishnan Kamaraj", "Rakhtan K. Qasba", "Vikas Bansal", "Jayaraman Thimmapuram", "Robert Pargament", "Rahul Kashyap"] | Авторская строка издателя |
| 10.1108/07363769710166756 | author | ["Vincent‐Wayne Mitchell", "Sarah Haggett"] / ["Vincent‐Wayne Mitchell", "Sarah Hagget"] | Авторская строка издателя |
| 10.2307/44798890 | author | ["Guido Vanheeswijck"] / ["Guido Vanheeswicjk"] | Авторская строка издателя |
| 10.5840/chesterton2000261/219 | author | ["Aidan Hart", "Center for Catholic Studies, Seton Hall University"] / ["Aidan Hart"] | Авторская строка издателя |
| 10.2307/44798890 | title | R.G. Collingwood and A.N. Whitehead on Metaphysics, History, and Cosmology / Collingwood and A.N. Whitehead on Metaphysics, History, and Cosmology | Заголовок издателя/титульная страница |
| 10.1163/1873-8338_dgwe_dgwe_164 | type | reference-entry / dataset | Издательский тип публикации |
| 10.1163/2352-0272_emho_com_020884 | type | dataset / reference-entry | Издательский тип публикации |
| 10.1007/978-3-8348-2178-2 | year | 2012 / 2013 | Даты с явно указанными ролями |
| 10.1016/b978-0-443-28915-6.00015-7 | year | 2025 / 2026 | Даты с явно указанными ролями |
| 10.1016/c2017-0-03402-x | year | 2020 / 2019 | Даты с явно указанными ролями |
| 10.1016/j.cam.2015.09.004 | year | 2015 / 2016 | Даты с явно указанными ролями |
| 10.1016/j.compfluid.2012.12.003 | year | 2013 / 2012 | Даты с явно указанными ролями |
| 10.1016/j.device.2024.100646 | year | 2025 / 2024 | Даты с явно указанными ролями |
| 10.1016/j.ijcrp.2023.200232 | year | 2024 / 2023 | Даты с явно указанными ролями |
| 10.1016/j.jqsrt.2004.05.051 | year | 2005 / 2004 | Даты с явно указанными ролями |
| 10.1016/j.jqsrt.2004.05.058 | year | 2004 / 2005 | Даты с явно указанными ролями |
| 10.1163/15700682-12341464 | year | 2020 / 2019 | Даты с явно указанными ролями |
| 10.1163/9789004446458 | year | 2020 / 2021 | Даты с явно указанными ролями |
| 10.1242/dev.074740 | year | 2013 / 2012 | Даты с явно указанными ролями |
| 10.2514/1.58068 | year | 2013 / 2012 | Даты с явно указанными ролями |
| 10.5040/9781350101920.ch-003 | year | 2021 / 2020 | Даты с явно указанными ролями |
| 10.5040/9781350137721.ch-006 | year | 2022 / 2021 | Даты с явно указанными ролями |

Для закрытия находки нужен новый, привязанный хешами source-specific review в существующем `concept_engine/metadata_conflicts.py`, затем повторный аудит с его `verify_review_evidence` / `verify_resolution`. Для полученного через веб excerpt явно используется `pinned_metadata_extraction`; он не выдаётся за повторно проверенные raw HTML/PDF. Ни автоматический выбор провайдера, ни большинство одинаковых записей, ни подготовка этой очереди не закрывают противоречие.

## Происхождение

- PR: https://github.com/kotenev/keum-3d-vr/pull/13
- RAG regression run: https://github.com/kotenev/keum-3d-vr/actions/runs/48164648086
- RAG integration run: https://github.com/kotenev/keum-3d-vr/actions/runs/48164648147
- Bibliography postmerge run: https://github.com/kotenev/keum-3d-vr/actions/runs/48171638300
- Полные source head / merge checkout / archive SHA приведены в `evidence-inputs/manifest.json`; postmerge bibliography намеренно имеет собственный source head.
