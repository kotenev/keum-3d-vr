# Review-evidence verification

Four non-unit-test checks from the `review-evidence` job in
`.github/workflows/research-evidence-2026-12-11.yml` completed with exit code 0.
Exact commands, UTC timestamps, durations, stdout/stderr paths and SHA-256 values
are recorded in `run-summary.json`. The separate 140-test run in the parent
directory was not repeated. The two source-composition documents were copied
unchanged into `composition/` and their byte hashes are recorded in the summary.

| Check | Reproduced outcome | Meaning of the gate |
| --- | --- | --- |
| `scope-transition` | 390 previous sources; 438 current sources; 389 previous sources unchanged; the declared replacement is `completion_tools/scope.py`. | Confirms the recorded source composition and explicit transition from the previous publication. |
| `external-review` | `reproduced_with_external_work_remaining`; 7,211 unlocalized pairs, 601 source-reading groups, 93 image slots. | Reproduces work inventories and retained evidence. It does not complete the underlying source reading or human reviews. |
| `strict-candidate` | `development_only_with_recorded_accuracy_regressions`; 1 regression in the 216-case cohort and 2 in the 1,296-case cohort; 35/35 exposed synthetic contrasts. | Verifies that the retained unsuccessful policy and its regressions remain reproducible. |
| `referent-adapter` | `opt_in_candidate_with_qualified_answers`; exact matches 216/216, 1296/1296, 216/216 and 96/96; 62/62 exposed synthetic contrasts. | Reproduces the optional adapter's behavior on retained, already exposed responses. |

All checks here are evidence-integrity or replay gates. A zero exit code does
not promote the optional selector adapter into production, erase the strict
candidate's regressions, or confer independent human/scientific acceptance.
The recorded adapter has five improvements and no regressions relative to its
retained baselines, but the cohorts are development evidence, not an independent
holdout. No new model inference was performed.

The external-review result explicitly retains
`independent_human_validation=false` and
`physical_headset_qualification=false`. The audit imports zero completed manual
image reviews. Work-queue generation does not establish source-reading,
physical-device, observational or human validation.

All four stderr logs are empty. No implementation or frozen scientific source
was changed during these checks.
