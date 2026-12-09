# Four-level height study: executed evidence and retained negative gates

This package contains **four new coupled atmospheric calculations**, planned
before execution at altitude refinement factors 1, 2, 4 and 8. Every checkpoint,
the plan and the original study report are retained as exact archive bytes.
The source binding is
`fde956c5dc9885509cb7ec94978f7a565cbc7c8de175040d6a6b291a53a6b7df`.
The plan digest is
`c40a18521ee69f6052b02b2d4045a793127e12d5d958242c0109857d3221a3b3`.

**The original 5% sensitivity gate and the overall four-level conditional
convergence gate both failed.** Those outcomes are preserved. Three of five
metrics satisfy the stricter conditional order/GCI criteria individually.

## Design and thresholds

The baseline is the `source_02` configuration in the separate
[spectral campaign](../spectral-campaign/README.md): clear atmosphere, exterior
spherical direct geometry, solar elevation 35 degrees, 20 seconds, one 20-second
coupling step, 2 streams, 5 nm UV seed spacing, 25 nm visible spacing,
`source_adaptive` with 2% source reconstruction tolerance, and no external upper
screen. All four runs use the same 1,201 wavelength nodes. Only vertical
refinement changes, giving 19, 38, 76 and 152 layers over the same coarse grid.
[parameters.json](parameters.json), [variants.json](variants.json) and
[plan.json](plan.json) preserve the full configuration.

The unchanged sensitivity rule compares each variant with the baseline using
`abs(refined-baseline)/max(abs(refined),abs(baseline)) <= 0.05` for every metric.
The independent four-level analysis uses the existing implementation of
Richardson extrapolation and GCI, with a 1.25 safety factor and a 5% GCI threshold.
Its leading-term model is `f(h) = f(0) + C*h**p`, with
`h = 1 / vertical_refinement`. The two observed orders from the overlapping
three-level sets must also agree within 25% of their larger order. That last
criterion is a declared project diagnostic, not a NASA acceptance standard.
The [NASA grid-convergence tutorial](https://www.grc.nasa.gov/www/wind/valid/tutorial/spatconv.html)
describes the underlying conditional extrapolation method. None of these
numerical diagnostics establishes agreement with physical observations.

## Executed results

The following values come from the retained raw-field reintegration in
[convergence.json](convergence.json). The original study report is retained
separately as [study-report.json](study-report.json).

| Refinement | Direct flux, W/m² | Diffuse flux, W/m² | O3 column, 10²³/m² | O(1D) column, 10¹³/m² | 630.0 nm emission, R |
|---:|---:|---:|---:|---:|---:|
| 1 | 315.877397807 | 72.916207346 | 1.008986309 | 2.107667453 | 11.866167758 |
| 2 | 315.484926038 | 73.021309909 | 1.017100429 | 2.264552570 | 12.749430969 |
| 4 | 315.399884541 | 73.070396264 | 1.014956154 | 2.320147207 | 13.062428776 |
| 8 | 315.373670079 | 73.083171900 | 1.014644363 | 2.339834913 | 13.173270562 |

O(1D) and the red emission exceed the original baseline sensitivity limit at
every refinement: 6.9278638%, 9.1580290% and 9.9223864%. The emission diagnostic
is proportional to the excited-oxygen column here; these two results are not
independent physical validations.

| Metric | Order from 1/2/4 | Order from 2/4/8 | Fine-grid GCI | Conditional result |
|---|---:|---:|---:|---|
| Direct flux | 2.206350 | 1.697804 | 0.0046301% | Criteria satisfied |
| Diffuse flux | 1.098404 | 1.941927 | 0.0076882% | Insufficient evidence: orders inconsistent |
| O3 column | — | — | — | Insufficient evidence: oscillatory sequence |
| O(1D) column | 1.496691 | 1.497651 | 0.5766825% | Criteria satisfied |
| 630.0 nm emission | 1.496691 | 1.497651 | 0.5766825% | Criteria satisfied |

The small fitted diffuse GCI does not override its inconsistent observed
orders. The O3 sequence is rejected before fitting a leading-order model.
For all metrics, `asymptotic_convergence_established`,
`observational_validation` and `rigorous_error_bound` remain `false`.
The baseline's `source_02` tolerance was chosen before these height results;
no parameter, threshold or source file was adjusted to improve their status.

## Actual repeated execution

The baseline was recomputed in a separate worker; it was not copied from the
spectral campaign. [repeat-verification.json](repeat-verification.json) compares
both actual executions. After excluding only `diagnostics.elapsed_wall_s`, all
scientific payload bytes under canonical JSON normalization are exactly equal:
`a8b23b72634644e5d8d549b73ad58e6b87a6d22e5ff12426fa9421abdb4ceea9`.
This is repeatability on the same implementation and environment, not an
independent implementation check. It does not empirically bound errors from
chemistry tolerances or other solver choices.

## Archive verification and reconstruction

The unchanged logical `study.zip` is **40,059,316 bytes**, SHA-256
`02d2a223b8f54f0224a6b5732950aff1da9b773b10fad8b6dbde5b46b0265cfb`.
Repository storage uses six parts no larger than 8,000,000 bytes so each part
fits the publication transport. [archive-parts.json](archive-parts.json)
fixes their order, sizes and SHA-256 values. Concatenation reconstructs the
original archive exactly; no checkpoint serialization was changed.
[archive-manifest.json](archive-manifest.json) retains all six logical ZIP
members, their exact bytes and SHA-256, CRC verification and packager hash.

From the repository root:

```bash
python -m research_tools.atmosphere_v22_archive_parts verify \
  --manifest data/atmosphere_v22_2026-12-09/height-study/archive-parts.json \
  --output build/height-study-reconstructed.zip
python -m zipfile -e build/height-study-reconstructed.zip build/height-study-reconstructed
python -m research_tools.atmosphere_convergence analyze \
  --study build/height-study-reconstructed \
  --output build/height-study-reconstructed-convergence.json
```

The analyzer checks the retained source binding and raw fields. Run it from the
matching source checkout. Keep extra analysis outputs outside the extracted
study directory, because the resumable study format checks its exact file set.
Packaging also reran completed-study validation with a guard that would raise
on any new solver call. The guard recorded zero calls.

To execute an independent new study from the same configuration:

```bash
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m labs.concave.advanced.study plan \
  --input data/atmosphere_v22_2026-12-09/height-study/parameters.json \
  --variants data/atmosphere_v22_2026-12-09/height-study/variants.json \
  --relative-tolerance 0.05 --output build/height-study-repeat-plan.json
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m labs.concave.advanced.study run \
  --plan build/height-study-repeat-plan.json --output build/height-study-repeat --workers 2
python -m research_tools.atmosphere_convergence analyze \
  --study build/height-study-repeat --output build/height-study-repeat-convergence.json
```

Time, angular and residual spectral errors, prescribed background profiles,
unresolved molecular lines, missing chemistry and external observational
agreement remain separate from this vertical refinement experiment.
