# Independent conservative projection review

## Scope and result

Reviewed `column_profiles.py`, its opt-in integration through `photodata.py`,
`settings.py`, and `coupled.py`, the unchanged convergence policy, and the new
`research_tools/atmosphere_vertical_followup.py` runner. No atmospheric source
files were edited by this reviewer. No coupled solves were started.

No critical mathematical or archive-schema defect was found in the reviewed
implementation. This result is limited to the projection and reproducibility
mechanisms; it is not acceptance of any not-yet-executed coupled experiment.

## Independent numerical probes

Run with `python build/independent-conservative-review/review_probes.py`.
The adjacent `probe-results.json` records exact reviewed source hashes.

All nine probe groups passed. The reference uses 70-digit Decimal
antiderivatives of the declared piecewise log-linear interpolant, rather than
the production logarithmic-mean formula. It checks:

- Constant and nearly constant profiles, including densities near 1e25.
- Increasing and decreasing contrasts from 1e-200 to 1e200.
- Nonmonotone native profiles with multiple knots inside a target cell and
  target boundaries that are not native knots.
- Local coarse-cell integrals against sums of refined-cell integrals at
  refinement factors 2, 4, 8, and 13.
- Analytic aerosol partial columns, normalization, and coordinate offsets.
- Rejection of nonpositive densities, invalid grids, and extrapolation.
- Actual AFGL air/species columns on refinements 1, 2, 4, and 8, including
  closure of the residual N2 mixture.
- Positive and negative counterexamples for the unchanged convergence gate.

Largest AFGL column relative error against Decimal: 1.565e-15.
Largest local coarse/fine integral discrepancy: 6.493e-16.
Largest analytic aerosol partial-column discrepancy: 2.038e-16.
The extreme synthetic contrast case remains within 6.777e-14 relative error.

These are relative fractions, not percentages. They concern exact integration
of the specified interpolants; they do not measure error in the original
climatology or error in the full evolving atmosphere.

## Mathematical interpretation

The implementation integrates number density in height, preserving the
column integral on the specified domain. N2 is the residual of cell-mean air
and the explicitly initialized species; linearity therefore preserves its
column as well. This is compatible with the existing column model. It does
not claim global spherical-shell volume conservation.

Temperature and diagnostic pressure remain center samples. The new
diagnostics explicitly distinguish them from cell-mean number density. Thus
`pressure_vs_nkT_relative` is not a pointwise equation-of-state closure test
under the conservative policy. Nonlinear chemical rates and temperature
dependent absorption still require refinement.

The aerosol policy normalizes exactly over the same requested lower and
upper boundaries. It preserves the configured optical depth while removing
grid-dependent redistribution caused by midpoint sampling and subsequent
normalization.

## Criteria and proposed controls

The original policy remains unchanged: 5 percent finest-grid conditional GCI,
25 percent spread of consecutive orders divided by their maximum, and at
least four levels. The original coarse-relative 5 percent sensitivity test is
a different diagnostic and must remain separately reported. The policy's
`relative_difference_noise_floor` is a declared numerical scale; it is not an
empirically proved solver-error bound.

The planned r4/r8 controls at chemistry rtol 1e-7 and coupling steps 20, 10,
and 5 seconds are useful diagnostics. Compare both the chemistry-tolerance
change at dt20 and the full dt20-to-dt5 change against the conservative
r4/r8 spatial difference. Adjacent dt10-to-dt5 changes alone do not quantify
the error of the original dt20 run. Reporting the baseline-to-tight-dt5
change also exposes cancellation between these effects. Two chemistry
tolerances measure sensitivity; they do not produce a rigorous error bound.

## Runner and historical archive review

The historical archive was reconstructed in memory and its part, complete
archive, and baseline-member hashes were verified by the runner's
`historical_baseline()` function. The actual archive has the expected
`members` dictionary and `baseline.json` checkpoint containing `result`.
`summarize()` and independently integrated `_raw_metrics()` work on that
historical result. The historical baseline contains 19 layers and 1201
spectral nodes. Its runtime versions match the current environment:
Python 3.12.16, NumPy 2.3.5, SciPy 1.17.0.

The legacy parity excludes only source binding and measured elapsed wall
time, preserving all numerical fields and diagnostics. The runner separately
reports parity, coarse sensitivity, conditional height criteria, and time/ODE
controls, and retains the original failed evidence.

One noncritical recovery limitation was identified: interruption after the
compressed result is written but before its receipt is written leaves an
orphan result. Existing logic fails closed rather than silently accepting or
overwriting it; it does not automatically regenerate that receipt. Complete
delivery therefore requires successful validation of all eleven result/receipt
pairs. No new numerical acceptance threshold is proposed by this review.

## Explicit archived reanalysis

The focused provenance tests found one additional reader omission: the frozen
runner validates the authoritative source binding inside each result, but it
does not validate the redundant `source_binding_sha256` field in the receipt.
The initial 14-pass/1-fail run is preserved in `runner-tests-initial.log`.
No running numerical or analysis source was modified to hide that finding.

The separate `research_tools/verify_atmosphere_vertical_followup.py` auditor
checks that receipt field explicitly. It also checks the frozen plan digest,
the exact eleven-task inventory reconstructed from historical parameters, all
task hashes, unchanged diagnostic policies, historical input/part hashes,
and the three archived analysis source files. Archived paths are restricted
to a whitelist, checked for containment, and rejected if they use symlinks.
The archived Python is never imported or executed.

The current receipt reader may differ from the executed reader. The current
physics binding and convergence/parser algorithms must still match the
execution, so this is not an implicit version override for a new calculation.
The auditor uses the current reader to validate result bytes, then recomputes
the original report's metrics, initial column spreads, GCI, coarse-relative
sensitivity, full time/chemistry controls, and legacy parity. It also checks
that neither inputs nor analysis sources changed during verification.

The auditor creates a new `verification-reanalysis.json` with the original
report byte hash, executed and current analysis-source hashes, all verified
input hashes, retained scientific gate outcomes, and `new_solver_calls=0`.
It uses exclusive creation; existing evidence files are not overwritten.

After all eleven tasks and the original frozen `report.json` have completed,
run from the repository root:

```bash
python -m research_tools.verify_atmosphere_vertical_followup --directory data/atmosphere_vertical_followup_2026-12-09
```

Repeat the verification without writing any file:

```bash
python -m research_tools.verify_atmosphere_vertical_followup --directory data/atmosphere_vertical_followup_2026-12-09 --check-only
```

Run the focused auditor regression tests:

```bash
python -m unittest research_tools.test_verify_atmosphere_vertical_followup -v
```

All 13 auditor tests passed. They include a deliberately nonexecutable archived
source sentinel, changed archived/current source versions, path traversal and
symlink rejection, receipt metadata forgery, missing results, modified
scientific reports, input changes during verification, exclusive output
creation, and prohibitions on solver calls or execution-path fallbacks.
The log is `auditor-tests-initial.log`.

The real frozen plan passed the new auditor's read-only preflight: eleven
tasks, three archived analysis sources, five historical input files, and six
archive parts were checked with the matching physics binding. At this review
checkpoint, the original report was not yet present; full real-data reanalysis
must be recorded after the running calculations finish.

## Portable independent probes and final source binding

The probe implementation is now available as the repository module
`research_tools.review_vertical_projection`. Its numerical tests and thresholds
are unchanged. It requires an explicit output path and creates that file
exclusively. When supplied an execution plan, it checks that plan's digest,
physics binding, convergence criteria, convergence source, and parser source.
It also verifies that the review sources, physics sources, and plan did not
change while the probes ran. No coupled solver is called.

The final replay is saved in:

`data/atmosphere_vertical_followup_2026-12-09/validation/independent/probe-results-final.json`

All nine probe groups passed, with exactly the same numerical probe results as
the initial review. The verified physics binding is
`52872aee5eab6c060ed158b4b94421138c5c1617f55876e05f18059049b28c15`.
The final report's byte SHA-256 is
`6f3e47b9fb1ca46d0bb5b298090521ff2397089669957204cc0cefb4563bdd49`.

To reproduce the probes into a new file from the repository root:

```bash
python -m research_tools.review_vertical_projection --execution-plan data/atmosphere_vertical_followup_2026-12-09/plan.json --output build/independent-probe-replay.json
```

Choose a new output filename if that replay already exists. An existing output
is rejected before the probes run. A mismatched physics binding is likewise
rejected before generating a report. These safety checks and the source/hash
comparison are recorded in `validation/independent/portability-safety.json`.

The original script, initial probe report, and initial 14-pass/1-fail runner
test log were preserved byte for byte under
`validation/independent/historical/`, with a preservation manifest. Their
original files under `build/independent-conservative-review/` are also
unchanged. The archived original script is retained as historical bytes;
the portable module above is the supported reproduction command.
