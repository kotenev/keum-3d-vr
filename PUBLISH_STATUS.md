# KEUM publication

Implementation and evidence are published in
[PR #7](https://github.com/kotenev/keum-3d-vr/pull/7), based on the separate
[PR #6](https://github.com/kotenev/keum-3d-vr/pull/6) branch.

## Last completely retained live evaluation: v6

Evaluated head `d534d4f095e4681945528d794307e7bf3229bb17` and GitHub merge
checkout `b41759840ab6cb1c1e993b678b2af89489ab2925` have the same source tree.
Both exposed 60-case regressions passed: raw 58/60 and 51/60, pipeline 58/60
and 53/60. Integration failed its original false-abstention gates: fixture
4/24 and challenge 7/24, both above the 10% limit. No invalid, unavailable,
fallback or execution error explains those integration quality failures.

The same commit passed 633 concept-engine tests, 87 Lean declarations,
12 WebXR, 5 offline and 6 editorial scenarios, and strict documentation build.
Nine of ten workflows succeeded. The complete original v6 package contains
201 bound files, 11 original ZIP archives and 12 full job logs. Exact-source
replay verifies its integrity while retaining `model_quality_status=failed`.
See the [v6 report](mkdocs/ci-validation-v6-2026-12-06.md).

## Current implementation: v7

[v7](mkdocs/selector-v7-2026-12-06.md) repairs mixed limitation/value requests
and record-comparison framing, clarifies text selection versus extra facts,
and binds both inference paths to the same immutable Ollama image. The v6
integration used runtime 0.40.21 through `latest`, while both regression jobs
used pinned 0.40.20. The difference is observed; it is not proven to have caused
the quality failures. Runtime identity is now checked before inference using
container inspection, image ID, RepoDigests and the API version response.

Checkpoint v7 retains the full v6 history and every earlier bound failure.
Model weights, questions, labels, inference limits and quality thresholds are
unchanged. New live results belong to the new source commit and are reported
in the PR and its GitHub Actions artifacts; the old model responses cannot
establish that v7 passes.

Publication does not imply a merge to `main`, independent human review,
physical-headset qualification, or empirical scientific validation.
