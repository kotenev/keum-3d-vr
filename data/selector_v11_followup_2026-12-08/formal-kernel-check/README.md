# Дополнительная фактическая проверка Lean, 2026-12-08

## Результат

Установлен и фактически выполнен официальный Lean 4.28.0. Существующий
`validation.formal_proofs` завершился со статусом `kernel_checked`.
Скомпилированы **87 теорем**, проверены все **87 наборов транзитивных аксиом**.
Разрешённый набор остался прежним: `propext`, `Classical.choice`, `Quot.sound`.
Все три команды kernel-аудита завершились кодом 0, stderr пуст.

Повторно выполнены 11 существующих тестов формального аудита. Это часть ранее
существовавшего набора тестов, а не 11 новых тестов селектора.

Релиз загружен по URL из существующего CI workflow; размер 520948633 байта и
SHA256 `ceb3a3f844f7aebf63245e2b51c28d5b0ed38942c19f93cf3febd520302160bd`
проверены до распаковки. Mathlib и все зависимости соответствуют закреплённым
Git revision. Загружен только целевой набор кэша из workflow: 3198 файлов.

Начало установки/проверок: 2026-12-08T09:22:06.047471+00:00.
Завершение: 2026-12-08T09:25:43.636704+00:00.
Проверено неизменность 20 связанных исходных файлов до и после исполнения.

## Область результата

В существующем реестре 14 математических утверждений: **10 полностью** и
**4 частично** формализованных. Соответствие текста утверждения теоремам остаётся
ИИ-рецензированным. Это математическая проверка, без утверждения о физической
или эмпирической валидности концепций; результат не является модельным прогоном
селектора и не изменяет gold, критерии RAG-приёмки или научные статусы карточек.

Оставшиеся обязательства сохранены в исходном `formalization/coverage.json`:

- **MATH-KURAMOTO-N2**: Global existence/uniqueness for nonzero coupling, full nonlinear local exponential stability, instability of the other branch and boundary semistability have not been formalized. Derivative signs alone do not close these ODE obligations.
- **MATH-PHYLLOTAXIS-FINITE-RING**: The discrete Fourier eigenvalue derivation and completeness from the original periodic linearized operator are not formalized. The checked threshold takes the eigenvalue expression in equation (25) as its specified modal expression, and does not by itself identify all eigenvalues of that operator.
- **MATH-GRAPH-DIFFUSION**: The nonnegative matrix-exponential flow, its identification with the solution of the initial-value problem, and long-time convergence to component means are not yet formalized.
- **MATH-EULER-POSITIVITY**: General convergence to component means for every finite weighted graph at 0<h<1/dmax is not yet included in the Lean theorem set.

## Доказательства

- `report.json`: полный исходный отчёт kernel-аудита.
- `report.build.log`: вывод компиляции.
- `report.axioms.jsonl`: исходный вывод проверки аксиом.
- `execution-summary.json`: последовательность команд, времена и коды возврата.
- `download-receipt.json`, `runtime-receipt.json`: фактически полученные версии, хеши и Git revision зависимостей.
- `source-bindings-before.json`, `source-bindings-after.json`: неизменность исходников.
- `source-tests.log`, `source-preflight.log`, `mathlib-cache.log` и прочие логи: полный ход проверки.
- `prepare_and_run.py`: использованный вспомогательный запуск; он не менял замороженную реализацию.

Бинарники, архив релиза, `.lake` и кэш зависимостей находятся в рабочих каталогах
и не включаются в патч или доказательный пакет.
