# Проверки после слияния PR #19 в main

Проверяемый коммит: `5b1e928a83274bf242adc9c9b0dc0373d9be1676`.
Слияние выполнено 11 декабря 2026 года в 23:23:54 МСК обычным merge с проверкой ожидаемого HEAD. Дерево `0178b2ae0d71c310e865806706d9898da50b6022` точно совпадает с проверенным исходным HEAD `677b42a32a7fc2d414eba67e219a8dec7b1d3207`. Исходный `d4f5cdbf92504511c0870f4ddb8da3a4c6bd594c` сохранён в истории без изменения SHA.

## Статус

Все девять workflow завершены: **8/9 workflow и 17/18 jobs успешны**. Интеграционная приёмка имеет **`status: accepted`, `accepted: true`**; обязательный шаг `Enforce acceptance after preserving diagnostics` завершился success. Последний job закончен **11 декабря 2026 года в 23:59:51 МСК**. Единственный failed job — строгая свежая проверка внешних источников, описанная ниже. Полный CI не объявляется зелёным.

| Workflow | Запуск | Итог |
| --- | --- | --- |
| Publish MkDocs | [48868370733](https://github.com/kotenev/keum-3d-vr/actions/runs/48868370733) | success |
| Concept engine | [48868370683](https://github.com/kotenev/keum-3d-vr/actions/runs/48868370683) | success |
| Offline atlas / Windows | [48868370654](https://github.com/kotenev/keum-3d-vr/actions/runs/48868370654) | success, 2/2 jobs |
| Atmosphere laboratory | [48868370867](https://github.com/kotenev/keum-3d-vr/actions/runs/48868370867) | success |
| Ozone and research continuation | [48868370650](https://github.com/kotenev/keum-3d-vr/actions/runs/48868370650) | success, 5/5 jobs |
| Completion evidence | [48868370824](https://github.com/kotenev/keum-3d-vr/actions/runs/48868370824) | success, 5/5 jobs |
| Bibliography online | [48868370750](https://github.com/kotenev/keum-3d-vr/actions/runs/48868370750) | success |
| Bibliography remediation | [48868370625](https://github.com/kotenev/keum-3d-vr/actions/runs/48868370625) | failure: 8 source checks blocked; тот же домен с ранее подтверждённым DNS-сбоем |
| Knowledge integration | [48868370618](https://github.com/kotenev/keum-3d-vr/actions/runs/48868370618) | success; strict acceptance true |

В PR на исходном HEAD завершились 10/11 workflow и 20/21 jobs успешно. Набор push-workflow для main содержит 9 workflow и 18 jobs; это другой набор триггеров. Главные рабочие исходники, научные критерии и зафиксированные входы при публикации CI-доказательств не изменяются.

## Свежая библиографическая проверка

| Показатель | PR: 48861802874 | Main: 48868370750 |
| --- | ---: | ---: |
| Кандидаты discovery | 4023 | 4025 |
| Новые сетевые попытки / успешные ответы | 0 / 0 | 96 / 96 |
| Checkpoint hits | 96 | 0 |
| Ошибки сетевых попыток discovery | 0 | 0 |
| Открытые находки после решений | 734 | 733 |
| Открытые противоречия | 3 | 3 |
| Устаревшие решения / ошибки входа | 0 / 0 | 0 / 0 |

Все 96 main HTTP receipts имеют статус 200 и происхождение `network`. Набор логических URL запросов PR и main совпадает. Разница 734 → 733 относится к изменению ответов провайдеров: четыре unresolved ID исчезли и три появились, у общих ID переходов статуса нет. Она не означает ручного закрытия одной находки. Полные снимки discovery и metadata-after обоих запусков сохранены в gzip без потери исходных байтов; manifest содержит SHA-256 и размеры сжатого файла и исходного JSON.

Архивный replay в research workflow сохраняет прежний результат 734/3/0/0. Ещё более ранний followup 734 → 587 относится к отдельному историческому checkpoint. Эти числа не заменяют результат свежего main-запуска.

## Внешний отказ источников

Оба main source receipt содержат 126 уникальных review IDs: 118 matched и 8 blocked. Успешны 105 PDF-фрагментов, 11 HTML-разделов и две таблицы JATS; получены 24 из 27 представлений. В 116 проверках совпали закреплённые SHA-256 исходных представлений; ещё два HTML-раздела исходно обозначены как unpinned.

Восемь blocked точно совпадают с обеими попытками PR и относятся к трём PDF на `algorithmicbotany.org`. Main receipts фиксируют `source_network_error` без сохранённого вложенного исключения; DNS-причина подтверждена отдельной предшествующей диагностикой тех же трёх URL. Она установила `socket.gaierror(-3, 'Temporary failure in name resolution')`, независимые публичные DNS дали SERVFAIL. [Неизменяемые исходные доказательства DNS](https://github.com/kotenev/keum-3d-vr/tree/d2596fa43f25a651967f0efc33feed57a642f9cb/publication-evidence/pr19).

Online workflow оставляет source failures диагностическими. Строгий remediation workflow завершился failure; его критерий не ослаблен, URL и проверяющий код не заменены. Main вручную повторно не запускался. Обычное разрешённое слияние не означало успешную свежую проверку восьми недоступных фрагментов.

## Проверки модели и сохранённых результатов

В новом main-запуске модельные регрессии получили следующие результаты:

| Набор | Точные исходные ответы модели | Точный итог pipeline | Ложные отказы модели | Корректные отказы модели |
| --- | ---: | ---: | ---: | ---: |
| Fixture | 32/32 | 32/32 | 0% | 100% |
| Раскрытый former holdout | 26/28 | 28/28 | 0% | 75%, ровно исходный порог |
| Раскрытый challenge | 34/35 | 36/36 | 1/24 = 4,1667%, порог 10% | 100% |

В одном challenge-случае пустой контекст привёл к корректному системному отказу без обращения к LLM; поэтому знаменатели raw и pipeline различаются. Во всех трёх наборах invalid outputs, unavailable и fallback равны нулю. `execution_failures` и `diagnostic_failures` пусты. Результат pipeline включает применение политики отбора и не означает безошибочные исходные ответы модели. Это раскрытые регрессионные наборы, а не новый независимый holdout.

Полный [acceptance.json](integration/evidence/acceptance.json) сохранён с отчётами ответов и runtime-файлами. Все его файловые привязки совпали с извлечёнными байтами. Для ZIP артефакта `16567189785` проверены SHA-256 `2454733594a5c4d97d8f92d2386a8dd18d56008f865bfae1b881f9c4574368c5` и CRC всех 63 members. Сам аудит acceptance воспроизводит уже сохранённые ответы без новых вызовов модели; он не представлен дополнительным экспериментом.

Два research/completion workflow прошли 10/10 jobs и 108/108 steps с точным checkout main. Архивный replay проверил 60 отчётов, 2592 наблюдения случаев и 2580 завершённых ответов; нового модельного inference в этом replay нет. GitHub artifact digests этих двух workflow сохранены как metadata API; их ZIP в этой фазе повторно не скачивались. Для двух библиографических ZIP выполнены независимые SHA-256 и CRC проверки.

Технический успех не изменяет научных результатов. Исходный критерий полного столба O₃ остаётся непройденным; три формальных контрпримера опционального V4 открыты. Независимая человеческая разметка, полная наблюдательная валидация атмосферы и испытания на физической XR-гарнитуре данными этого пакета не подтверждены.

## Документация и состав доказательств

[Опубликованный отчёт](https://kotenev.github.io/keum-3d-vr/research-failures-2026-12-11/) открыт в браузере после успешного build/deploy. В живой странице видны восемь завершённых расчётов O₃, независимый аудит полных полей, исходный отрицательный критерий и ограничения V4. Коммит gh-pages: `53b5240ba95f1cad055ee1cc4055860770d61437`.

- [Root manifest](root/manifest.json): MkDocs, concept engine, offline/Windows и атмосфера; API digests не представлены независимо пересчитанными ZIP-хешами.
- [Research manifest](research/manifest.json): два новых main-запуска, проверяющих сохранённые результаты; checkout, метрики replay и GitHub artifact metadata.
- [Bibliography manifest](bibliography/manifest.json): свежая сеть, полные снимки, source receipts, конкретные различия и проверенные ZIP digests.
- [Integration manifest](integration/manifest.json): окончательная строгая приёмка, все её входные привязки, отчёты ответов, runtime metadata и независимая проверка ZIP.

Журналы root сохранены как декодированный текст с нормализованными LF; это не исходные HTTP wire-body. Наблюдение страницы также является наблюдением браузера, без записи сетевого тела ответа или screenshot. Файл публикационной описи отдельно связывает имена, размеры, SHA-256 и Git blob SHA всех файлов данного дополнения.
