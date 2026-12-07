# Preserved CI evidence — PR #7, 6 December 2026

These are observed outputs of the first PR #7 validation runs. They belong to
head `552de37a0c26fb2d666c5a82ea12a2b01dc13461` and the GitHub pull-request merge
checkout `db5835d2ae7b5b757222ac5d8c4de5deb87ce9bd`. Later commits do not inherit
these results automatically. This directory is an immutable historical snapshot.

## Actual model inference

| Suite | Raw exact / completed model responses | Pipeline exact / all cases | Role |
| --- | ---: | ---: | --- |
| Bilingual 60-question regression | 52/60 | 52/60 | Exposed regression |
| Established fixture | 32/32 | 32/32 | Exposed fixture |
| Former holdout | 26/28 | 27/28 | Exposed regression |
| Exposed challenge | 33/35 | 35/36 | Exposed regression |

All original gates of these runs passed. The bilingual regression had 3/40 false
abstentions and 19/20 correct abstentions. There were no invalid responses,
unavailable requests or fallback answers in these four evaluations. The challenge
has one case with no retrieved context and no model call; it is not counted as a
completed model response. The former holdout and challenge each contain one
deterministic policy correction. Their raw and pipeline counts remain distinct.

Observed model: `qwen2.5:3b`, digest
`357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b`.
The original failed 41/60 evaluation is still preserved in its earlier directory
and inside the complete bilingual regression archive. None of these exposed
suites is a new independent holdout or an independent human assessment.

## Browser and proof runs

The actual browser/WebGL run passed 12 WebXR scenarios, 5 offline-archive checks
and 6 editorial workflow checks. Chromium was `151.0.7922.34`; WebXR used IWER
`2.9.1`, `metaQuest3`, stereo enabled. The two exact downloaded diagnostic JSON
files retain `hardware_identity_attested=false`, `physical_headset_tested=false`
and empty manual device declarations. No physical headset test is claimed.

The archived Lean run checked 53 declarations with Lean 4.28.0 and the pinned
Mathlib commit. Its coverage was 10 complete and 4 partial registered statements.
The recorded axiom audit allows only `propext`, `Classical.choice`, `Quot.sound`.
This historical kernel result is not a new local kernel execution or empirical
validation, and it does not cover later edits to the formalization.

## Original upstream sources

| Group | Run | Artifact | Retention here |
| --- | --- | --- | --- |
| Exposed RAG | [47668525094](https://github.com/kotenev/keum-3d-vr/actions/runs/47668525094) | [15996627684](https://github.com/kotenev/keum-3d-vr/actions/runs/47668525094/artifacts/15996627684) | Complete original ZIP, exact reports, complete decoded job log in gzip |
| Integration | [47668524935](https://github.com/kotenev/keum-3d-vr/actions/runs/47668524935) | [15997425747](https://github.com/kotenev/keum-3d-vr/actions/runs/47668524935/artifacts/15997425747) | Complete original ZIP, exact reports, complete decoded job log in gzip |
| Offline / WebXR | [47668524948](https://github.com/kotenev/keum-3d-vr/actions/runs/47668524948) | [15995479353](https://github.com/kotenev/keum-3d-vr/actions/runs/47668524948/artifacts/15995479353) | Six exact members: distributable ZIP, three reports, two captures; complete decoded offline job log in gzip |
| Lean | [47668525105](https://github.com/kotenev/keum-3d-vr/actions/runs/47668525105) | [15995334808](https://github.com/kotenev/keum-3d-vr/actions/runs/47668525105/artifacts/15995334808) | Complete original ZIP, exact proof report/build log/axiom records |

All four original downloads matched the GitHub-reported byte length and SHA-256,
and every ZIP member passed CRC validation. The 10.47 MB offline artifact was
inspected completely, but its screenshots and generated editorial packets are
omitted here to avoid duplicating large reproducible assets. Its complete member
inventory and SHA-256 remain recorded. A subsequent local audit verifies only
its retained members; it cannot reverify omitted original bytes. The separately
retained `offline-webxr/keum-offline.zip` is the exact 1.67 MB distributable built
by that run, not the complete GitHub artifact container.

`github-run.json`, `github-artifacts.json` and `github-jobs.json` preserve observed
upstream metadata. `artifact-inventory.json` records per-member size, SHA-256,
CRC32, and exact retained-member mappings. These records bind downloaded bytes;
they do not independently authenticate scientific claims, human identities, or
the physical device named in an emulated user-agent string.

## Reproduce the local evidence audit

```bash
python -m validation.ci_evidence --output build/ci-evidence/audit.json
python -m unittest validation.test_ci_evidence -v
```

The audit verifies original artifact anchors, ZIP safety/CRC, all retained file
hashes, source run/commit metadata, recorded model selections against archived
gold, separate raw/pipeline denominators, and emulator/human-review boundaries.
It makes no network requests and performs no new model, browser or Lean run.
The new isolated-author dataset is never opened by this audit.
