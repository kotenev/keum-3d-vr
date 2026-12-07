# KEUM publication

Implementation and evidence are published in
[PR #7](https://github.com/kotenev/keum-3d-vr/pull/7), based on the separate
[PR #6](https://github.com/kotenev/keum-3d-vr/pull/6) branch.

## Last completely retained live evaluation: v8

Evaluated head `fb2082980ea4b4bccb9fab50098f627ae4582d57` and GitHub merge
checkout `fafbdbeff99daad8172dd5dbb806eefe3df45afe` have the same source tree.
Eight of ten workflows and eleven of fourteen jobs succeeded. RAG and
integration failed the original model-quality gates; all execution completed.

| Suite | Raw exact | Pipeline exact | Correct raw abstentions | Original gates |
| --- | ---: | ---: | ---: | --- |
| Bilingual | 55/60 | 59/60 | 16/20 | Failed: 80% below 85% |
| Isolated | 53/60 | 58/60 | 15/20 | Failed: 75% below 85% |
| Fixture | 32/32 | 32/32 | 8/8 | Passed |
| Former holdout | 23/28 | 26/28 | 3/8 | Failed: 37.5% below 75% |
| Challenge | 33/35 | 34/36 | 9/11 | Passed |

All 215 model calls completed, with zero false raw abstentions among 148
positive cases, zero invalid or unavailable responses, fallback and budget
exhaustion. One challenge case has no context and no model call; its correct
pipeline abstention does not count as a model response. Integration preserved
`accepted=false`, `execution_failures=[]`, and the former-holdout quality failure.

The complete original package contains 243 files, including 242 bound files,
13 original ZIP archives and 14 full job logs. Exact-source replay verifies
integrity while retaining `model_quality_status=failed`. See the
[v8 report](mkdocs/ci-validation-v8-2026-12-06.md),
[complete package](data/selector_v8_ci_2026-12-06/README.md), and
[216-case analysis](data/selector_v8_error_analysis_2026-12-06/README.md).
The original v7 and earlier failures remain separately retained.

The same v8 commit passed 656 concept-engine tests, 87 Lean declarations,
12 WebXR, 5 offline and 6 editorial scenarios, and strict documentation build.
The new full-production-graph WebXR scenario passed all seven checks with
1,400 nodes, 22,113 edges and all 581 concepts. Native controller selection,
search without graph reduction, session reentry and desktop restoration
passed in Chromium/IWER. Original screenshots and diagnostics are retained;
this is emulation, not physical-headset qualification or headset performance.

## Current implementation: v9

[v9](mkdocs/selector-v9-2026-12-06.md) puts the existing missing-data blockers
first in the model instruction and clarifies exact named-subject selection
for direct lookup/classification while retaining relationship questions.
It also recognizes additional requests for measured fields and experimental
evidence found in the complete v8 integration results. The model still sees
all retrieved records and the unchanged allowed-ID schema. Raw responses are
preserved before the separately measured policy correction.

Final local validation passed **963/963 tests with no skips** across all eight
groups: concept engine 688, knowledge service 63, validation 88, Web/XR 20,
reconstruction 65, vector 4, astronomy 11, evidence 24. All 152 implementation
files and the checkpoint remained unchanged. Both offline suites preserve
complete positive context 40/40. Independent synthetic matrices passed 29/29
and 5/5 after their original failures were retained. Applying v9 policy to
the 216 old v8 contexts changes pipeline exact 209/216 to 213/216, with no
new missing-data blockers among 148 positive cases. This is not new inference.
The first local full-suite attempt lacked OpenCV; its original failed logs
are retained separately from the successful run after installing the declared
reconstruction dependency. See the [complete local package](data/selector_v9_validation_2026-12-06/README.md).

Checkpoint v9 retains the complete v8, separately identified original v7,
v6 and earlier evaluations with every bound failure. The evidence workflow
replays all four full v5-v8 packages with their original quality outcomes.
Model weights, questions, labels, inference limits and quality thresholds
are unchanged. New live results belong to the new source commit and are
reported in the PR and its GitHub Actions artifacts. Replaying stored v8
responses cannot establish that the v9 model passes.

Publication does not imply a merge to `main`, independent human review,
physical-headset qualification, or empirical scientific validation.
