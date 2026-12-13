# Источники синхронной проверки

`python3 -m labs.concave.joint_check --check` воспроизводит сводку из локальных таблиц на Python 3.12 с NumPy и SciPy. Контрольные суммы SHA-256 в `hashes.json` относятся к распакованным CSV. Повторная загрузка нужна только при восстановлении этих таблиц.

* `bou.csv.gz` содержит минутные F (нТ) и поля для средних E-E, E-N, числа пар секундных значений. [Обсерватория Boulder](https://www.usgs.gov/programs/geomagnetism/science/boulder-bou), [Geomagnetism Program, USGS](https://www.usgs.gov/tools/web-service-geomagnetism-data). Благодарим сотрудников Boulder и INTERMAGNET за работу сети и доступ к наблюдениям. URL и SHA-256 исходных IAGA-2002 находятся в `fields.json`. Для F использован adjusted за полные даты UTC, для геоэлектрических компонент variation на участках 00–04 и 23–24 UTC. 15 июня 2025 года поздний запрос завершён на 23:59:58 из-за ошибки архива на полном окне. Значения 99999 и отсутствующие данные исключены. Ни одной пары E не получено. Пустое поле не означает отсутствие электрического поля в природе.
* `zenith.csv.gz` содержит направление Z+ (каждая шестая строка с первой) из листов sunny360_780 и cloudy360_780. [Cehao Yu (2022), Spectral dataset of natural light fields measured in the Netherlands](https://doi.org/10.5281/zenodo.7328594), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). 421 канал в Вт/(м²·нм), нумерация сканов с нуля, сохранён исходный порядок. [Дополнение к набору](https://zenodo.org/records/7328594/files/Supplemental%20Document.docx). Измерения из Делфта не синхронизированы с Колорадо.
* `de421.csv.gz` содержит две расчётные задержки в секундах для [нормальных точек APOLLO](../lunar/README.md). Ключ utc сохраняет исходные столбцы 3–23 формата JPL, номера отражателей 0–4. [Координаты отражателей, Murphy et al., Icarus 211, табл. 4](https://tmurphy.physics.ucsd.edu/papers/Icarus-211-1103.pdf) в осях MOON_PA_DE421. [Apache Point](https://www.apo.nmsu.edu/mainpage/apollo/apolloguide/) задана фиксированными [округлёнными координатами](https://chinarxiv.org/items/chinaxiv-202503.00091) 32,7804° с. ш., 105,8204° з. д., высота 2 786,55 м. Использованы DE421 из skyfield-data и [ориентация Луны NAIF](https://rhodesmill.org/skyfield/planetary.html). Это геометрический расчёт в системе солнечного барицентра, с часовой шкалой Skyfield, без явной поправки на релятивистскую задержку луча и тропосферу.
* [NOAA SURFRAD](https://gml.noaa.gov/grad/surfrad/overview.html) в `data/concavity_2026-12-12` и `holdout`. Архивы, таблицы и описания проверяются по исходному манифесту. У сравнения с эфемеридами и внутренней орбитой одинаковые измеренные прямые потоки и минутные веса.

## Полная подготовка

Из корня проекта в окружении с NumPy и SciPy выполните

```sh
python3 -m pip install skyfield==1.55 jplephem==2.24 skyfield-data==7.0.0 openpyxl==3.1.5
python3 -m labs.concave.acquire_fields
curl -fLsS https://naif.jpl.nasa.gov/pub/naif/generic_kernels/pck/moon_pa_de421_1900-2050.bpc -o build/observations/moon.bpc
curl -fLsS https://naif.jpl.nasa.gov/pub/naif/generic_kernels/fk/satellites/moon_080317.tf -o build/observations/moon.tf
curl -fLsS 'https://zenodo.org/records/7328594/files/spectra_si.xlsx?download=1' -o build/observations/spectra_si.xlsx
python3 -m labs.concave.prepare_observations
python3 -m labs.concave.joint_check --check
python3 -m unittest labs.concave.test_joint_check
```

Команда подготовки перезаписывает CSV и их контрольные суммы. Изменения исходных данных USGS возможны при последующих ревизиях. Перед обновлением сводки сравните манифесты с исходной версией.
