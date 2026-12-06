# KEUM publication

Implementation and source evidence are published in
[PR #7](https://github.com/kotenev/keum-3d-vr/pull/7), based on the separate
[PR #6](https://github.com/kotenev/keum-3d-vr/pull/6) branch.

The evaluated selector-v5 source is commit
`a6c42eb650904e10a2b7c97e2cde182e401503d5`.
Its complete two-suite Qwen2.5:3b regression finished successfully with
57/60 and 54/60 raw and pipeline exact matches. The same source passed
627 concept-engine tests, 87 Lean declarations and all 12 WebXR,
5 offline and 6 editorial browser scenarios.

The separate integration run failed its original challenge false-abstention
gate (6/24, 25%, maximum 10%). Its complete original artifact and failure
remain preserved. Passing two regression suites is not full integration
acceptance.

The [current validation report](mkdocs/ci-validation-v5-2026-12-06.md)
identifies each evaluated commit and workflow, retained artifacts, remaining
errors and exact replay commands. Earlier failures are retained unchanged.
Publication does not imply a merge to `main`, independent human review,
physical-headset qualification, or empirical scientific validation.
