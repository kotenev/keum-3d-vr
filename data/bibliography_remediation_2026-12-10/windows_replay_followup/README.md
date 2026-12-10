# Windows source replay follow-up — 2026-12-10

PR #16 at `652c1d255a6fc31e4b6059380c34eef22648fe36` passed the bibliography browser and online-source workflow, but [Windows job 149402933907](https://github.com/kotenev/keum-3d-vr/actions/runs/48616553145/job/149402933907) still called the historical-only `concept_engine.replay_source_review` against the expanded current registry. Its 24 editorial tests passed; the subsequent replay correctly rejected the difference between the historical 93 rows and current 126 rows. The original job log and provenance are retained here.

The current Windows step now calls `bibliography_tools.replay`, as the Linux concept and integration checks already do. This adapter verifies the exact historical checkpoint and its 33 explicit additions, then compares the full result with the current canonical registry. No records, failure thresholds or assertions are removed.

The original offline workflow is preserved under `baseline/predecessor/.github/workflows/offline-atlas.yml` with its frozen SHA-256. The CI extension declares exactly this command substitution and reconstructs the original workflow for historical verification. A regression test rejects accidentally restoring the historical-only current check.

The separately retained `../mobile_layout_followup/ci-652c1d2/` evidence belongs specifically to the preceding commit: real Chromium checks passed all 12 combinations of packet, viewport and details state; all 126 source attributions matched. The final Windows correction still requires fresh CI for its own published head.
