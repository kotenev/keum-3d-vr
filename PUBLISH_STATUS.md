# KEUM publication

Implementation and evidence are published in
[PR #7](https://github.com/kotenev/keum-3d-vr/pull/7), based on the separate
[PR #6](https://github.com/kotenev/keum-3d-vr/pull/6) branch.

## Last completely retained live evaluation: v7

Evaluated head `edde252a3b9002fc144b61bb2d6ec9536f06fac6` and GitHub merge
checkout `80d4f195711365d3a331f036579a1d178b2a8f6e` have the same source tree.
Integration passed its original gates: fixture raw 32/32 and pipeline 32/32,
former holdout raw 27/28 and pipeline 28/28, challenge raw 34/35 and pipeline
36/36. The challenge has one no-context case without a model call.

Both exposed 60-case regressions failed the original correct raw-abstention
gate: bilingual 13/20 (65%), isolated 15/20 (75%), minimum 85%. Their raw exact
scores were 52/60 and 50/60, and pipeline exact scores were 54/60 and 55/60.
All five suites had zero false abstentions, invalid or unavailable responses,
fallbacks and budget exhaustion. These are quality failures, not execution
failures, and policy corrections are not counted as correct model responses.

The same commit passed 639 concept-engine tests, 87 Lean declarations,
12 WebXR, 5 offline and 6 editorial scenarios, and strict documentation build.
Nine of ten workflows and eleven of thirteen jobs succeeded. The complete
original v7 package contains 216 bound files, 12 original ZIP archives and
13 full job logs. Exact-source replay verifies its integrity while retaining
`model_quality_status=failed`. See the
[v7 report](mkdocs/ci-validation-v7-2026-12-06.md) and its complete 216-case
analysis in `data/selector_v7_error_analysis_2026-12-06/`.

## Current implementation: v8

Final prepublication validation passed **926/926 tests**, with no skips,
including 656 concept-engine tests. All 151 implementation files and the
checkpoint remained unchanged. Both offline suites retain all 40/40 positive
contexts, and the strict documentation build passed. Full logs and the
separate no-inference policy replay are in
`data/selector_v8_validation_2026-12-06/`.

[v8](mkdocs/selector-v8-2026-12-06.md) preserves factual requirements across
concessive caveats, limits missing-field negation to the relevant clause,
retains named subjects in compact model hints and scopes missing-field hints
to the requested subjects. The prompt requires actual subject-specific facts
before selecting stored text. Synthetic examples cover neighbor-field
borrowing without adding benchmark answers to the prompt.

Model acceptance binds the original runtime JSON, observed model metadata,
inference configuration and response replay. Integration rejects changed
temperature, output limits, format, retries and time budgets. The retained
runtime evidence records an observed pinned environment; it does not establish
continuous attestation throughout inference.

A separate WebXR scenario loads all 1400 canonical graph nodes and 22,113
edges, checks native rendering and raycast selection, search, session reentry
and portable diagnostics. It supplements the existing controlled 12-check
fixture. A real Chromium/IWER run of this new scenario is required in CI;
its local tests do not establish browser or physical-headset qualification.

Checkpoint v8 retains the full v7, v6 and earlier history with every bound
failure. Model weights, questions, labels, inference limits and quality
thresholds are unchanged. New live results belong to the new source commit
and are reported in the PR and its GitHub Actions artifacts. Recorded model
responses from v7 cannot establish that v8 passes.

Publication does not imply a merge to `main`, independent human review,
physical-headset qualification, or empirical scientific validation.
