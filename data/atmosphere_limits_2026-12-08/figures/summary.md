# Четыре уровня высотного уточнения

![Изменение результатов относительно рассчитанного уровня 4](height-refinement.png)

График сравнивает вычисленные значения. Нулевое отличие уровня 4 следует из нормировки и не является оценкой его ошибки.

Условный GCI ниже относится к наиболее подробному уровню 4; галерея использует уровень 2. Порог 5% и правило согласованности порядков 25% зафиксированы заранее.

| Сценарий | Метрика | Порядки на тройках 1/2/3 и 2/3/4 | GCI уровня 4, % | Условный критерий | Причина |
|---|---|---|---:|---|---|
| clear | Прямой поток | 2.06733; 3.25269 | 0.00401552 | False | `observed_orders_inconsistent` |
| clear | Рассеянный поток | 0.455004; 4.91327 | 0.00291991 | False | `observed_orders_inconsistent` |
| clear | Столб O₃ | — | — | False | `oscillatory_sequence` |
| clear | Столб O(¹D) | 2.42081; 1.57336 | 0.484025 | False | `observed_orders_inconsistent` |
| clear | Свечение 630 нм | 2.42081; 1.57336 | 0.484025 | False | `observed_orders_inconsistent` |
| overcast | Прямой поток | 1.99746; 3.32222 | 0.00411073 | False | `observed_orders_inconsistent` |
| overcast | Рассеянный поток | 6.60482; — | — | False | `no_positive_observed_order` |
| overcast | Столб O₃ | — | — | False | `oscillatory_sequence` |
| overcast | Столб O(¹D) | 2.42003; 1.58461 | 0.478405 | False | `observed_orders_inconsistent` |
| overcast | Свечение 630 нм | 2.42003; 1.58461 | 0.478405 | False | `observed_orders_inconsistent` |
