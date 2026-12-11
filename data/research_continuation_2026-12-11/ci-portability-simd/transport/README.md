# Transport verifier revision: NumPy exponential dispatch and isolated fixtures

This revision resolves two concrete failures observed on published head
`3b69160e8bf91a0bc5d428de41aee2ce6289d9cd`. It changes only the independent
transport verifier and its tests. The frozen physical modules, original plan,
16 archived result files, original report and scientific thresholds are unchanged.
The earlier verifier, its evidence and its 444-source freeze remain historical
records of the preceding revision.

## Confirmed causes

The component CI run reached a strict comparison failure at
`cases.stratified_n128.continuum_relative_rms`. Independent subprocess probes
isolated NumPy exponential dispatch, separate from the OpenBLAS reduction kernel.
Disabling AVX512 changes some `np.exp` outputs. The fixed grid, widths,
normalization, exponential arguments, and sine/cosine values stay identical.
Subtracting nearby exponentials when calculating the cell-averaged background
amplifies those elementary differences: the n128 background changes by as much
as 99 ULP, and the final reference concentration by as much as 0.453125 in
18 cells. Bounding only the RMS reduction, or assigning a few ULP to the final
concentration, would omit this cancellation effect.

The finest stratified RMS changes from `3.565469446446291e-05` to
`3.565469446454175e-05`, an absolute difference of
`7.883505046685224e-17`. Two stratified case metrics, their two series copies and
two derived orders change. All original semantic decisions are unchanged.
Full comparisons, binary input hashes, primitive-level probes and runtime
information are retained in the neighbouring `diagnostics` directory.

The atmosphere-laboratory workflow independently failed its general
`research_tools` discovery because the full `advection_n256.json.gz` archive had
not been restored. Its archived log reports 495 tests and one missing-evidence
error. The new integration fixture explicitly restores the exact large payload
into a `TemporaryDirectory`; it no longer assumes another workflow step already
materialized an ignored file in the source checkout.

## Independently checked reference enclosure

The new stratified certificate uses a finite, explicit arithmetic contract:

1. A fixed fingerprint binds the binary64 grid, widths, exponential arguments,
   invariant sine/cosine values, scalar coefficients and normalization for each
   of the four declared resolutions. Exponential outputs are not pinned to one
   CPU's values. Unreviewed changes to the fixed inputs are rejected.
2. Each exponential is independently enclosed with 80-digit `Decimal.exp` and
   outward endpoints. The verifier then constructs the adjacent binary64 values
   bracketing that mathematical result and checks the actual NumPy output lies
   between them. This is a checked **faithful-rounding** contract for these
   finite arguments, not an assumption that all NumPy or libm exponentials are
   correctly rounded to the nearest value. In particular, the observed default
   error of approximately 0.586 ULP invalidates a blanket 0.5-ULP assumption.
   `exp(0)` is treated as exactly one.
3. Interval arithmetic follows the frozen source's multiplication,
   subtraction and division order. The exponential uncertainty enters before
   the density and primitive subtractions. Each binary64 arithmetic operation
   uses `u = 2^-53` and the existing operation-count rounding rule. Left and
   right slices are evaluated separately, matching the original vector calls.
   The constructed actual initial and final references must also match the
   frozen reference recipe exactly.
4. The initial reference enclosure is propagated into the initial column mass
   and mass-budget residual. The final reference enclosure enters the squared
   differences, weighted sum, weight reduction, square root and explicit
   `1e13` normalization of the stratified RMS. Interval sums use the sum of
   absolute operand bounds, so cancellation does not erase the rounding budget.
5. The corresponding error-series intervals and logarithmic order intervals
   are propagated. Saved series copies must still match their saved case
   metrics exactly, and each order must remain linked to the ratio of its own
   saved series entries. Every original scientific criterion is evaluated with
   the unchanged threshold; touching or crossing a threshold fails closed.

These intervals are derived from fixed inputs, representable binary64 neighbours
and the arithmetic operation sequence. They do not use the observed final RMS
difference as a tolerance. Once an exponential satisfies the checked contract,
its bracket does not depend on which of the two allowed neighbours that runtime
returned. The resulting forward enclosure covers both supported dispatch
variants without fitting a multiplier to their difference.

The published raw manifest and report SHA anchors remain strict. They bind the
original plan and all 16 result files. Modified and resealed evidence remains an
error. Historical intermediate exponentials were not archived; this revision
does not claim to reconstruct or certify those historical intermediates. It
checks the anchored saved diagnostics against the independent acceptance
enclosure and verifies the current finite-input arithmetic contract.

This remains an **arithmetic portability enclosure, not a strict physical-error
bound**. The historical coarse-advection order and its negative decision remain
unchanged. Full-atmosphere convergence, observational validation and external
radiative-transport validation remain false.

## Supported and rejected dispatch variants

| Actual verifier execution | Exit | Changed numerical paths |
| --- | ---: | ---: |
| Default NumPy dispatch and default OpenBLAS | 0 | 0 |
| Default NumPy dispatch and Haswell OpenBLAS | 0 | 18 |
| AVX512 disabled, default OpenBLAS | 0 | 6 |
| AVX512 disabled, Haswell OpenBLAS | 0 | 24 |

The exact environment settings and timestamps are recorded in
`verification-commands.json` and
`../diagnostics/portable-cli-dispatch-validation.json`. All four supported
executions use the same auditor source SHA-256:
`19a578feeb0c70c6c8a474097f89e8ca79f2a1f4a9411f55919dfa62ffc97916`.

Disabling FMA3 also changes otherwise exact advection diagnostics. That separate
configuration remains explicitly unsupported and fails closed. The actual
negative run reports the path and both values:
`cases.advection_n128.continuum_relative_rms`, archived
`0.05446047045948062`, recomputed `0.05446047045948061`. No general tolerance is
introduced for the three-dimensional advection references, and no scientific
threshold or semantic flag is relaxed. Unknown comparison failures now include
the archived and recomputed values in the error message.

## Self-contained integration test

The full-campaign test copies the unchanged manifest, plan, report and smaller
payloads to a temporary directory. It deliberately leaves the large payload
absent there, even when the working checkout already has a restored copy. The
published parts are checked and losslessly concatenated into that temporary
directory; the whole-file SHA must match the original manifest. The ordinary
independent verifier then checks that complete temporary campaign with production
solver entry points forbidden. Before/after source hashes and file presence
must match. The test never writes to the original archive and does not skip
verification when the large file is absent.

`unit-tests.log` records 17 passing transport tests. The additional adversarial
checks reject an exponential outside the independently determined bracket,
changed pre-exponential input or trigonometric pins, an RMS outside its reference
enclosure, and a threshold crossed by initial-reference uncertainty. The existing
byte-tampering, resealed-report, semantic-flag, exact-linkage and solver-guard
tests remain in place. `verification-commands.json` records actual command exit
codes, durations, source hashes and the unchanged original archive/source hashes.

The elementary enclosure relies on the documented correctly rounded Decimal
primitive and binary64 outward conversion, not on a general libm error claim:
[Python Decimal documentation](https://docs.python.org/3/library/decimal.html).
