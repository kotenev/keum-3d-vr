# Transport arithmetic portability audit

This audit retains the published 16-case transport campaign, its original
scientific criteria, its complete archived fields, and all semantic decisions.
It adds an independent verifier for the finite campaign. It does not rerun the
production diffusion or advection solvers, change their sources, change a
threshold, or overwrite the archived report.

The original exact-report comparison failed on the Haswell OpenBLAS kernel.
`original-haswell-failure.stderr.log` preserves that failure. Recomputing the
unchanged reference diagnostics gave the following differences from the stored
report:

| Derived values | Number of changed floating-point paths | Largest absolute difference |
| --- | ---: | ---: |
| One-dimensional mass-budget residuals | 6 | 1.9408987009943196e-16 |
| Heterogeneous semidiscrete time RMS errors | 4 | 7.887570804832045e-18 |
| Heterogeneous discrete-reference RMS errors | 1 | 1.596723635547193e-23 |
| Copies of the heterogeneous error series | 4 | 7.887570804832045e-18 |
| Heterogeneous observed orders | 3 | 5.084821452783217e-14 |

There are 18 changed numerical paths and one consequent recomputed report
digest change. Default SkylakeX OpenBLAS gives zero changed paths. The original
and portable diagnostics include the full path/value comparison; no difference
is dropped from the audit. Both final verifier commands exit successfully.

## Exact evidence and scope

The raw manifest and report bytes are anchored to published commit
[`1fea9a935df171101ee9fafe16de4fb27b245c97`](https://github.com/kotenev/keum-3d-vr/commit/1fea9a935df171101ee9fafe16de4fb27b245c97).
The manifest has exactly 18 entries: the plan, the report, and all 16 compressed
result files. Its fixed SHA-256 therefore also anchors every result byte.
`published-anchors.json` records the raw SHA-256 and Git blob identifiers. A
modified and resealed manifest or report is rejected before numerical analysis.
The verifier also checks the frozen source hashes, canonical plan digest, exact
task identities, constants, and original criteria. Recursive identity checks
distinguish booleans from numeric values.

Only the declared one-dimensional budget reductions and nine-cell heterogeneous
spectral diagnostics, together with their copied series and derived orders, may
use arithmetic enclosures. Advection diagnostics, stratified RMS errors,
minimum concentrations, step-budget diagnostics, strings, identities and flags
remain exact. An unlisted numerical difference is an error. Reference input
drift is also an error, even if a different numerical library might otherwise
produce scientifically similar values.

The ten original component checks remain true. The original coarse-advection
order remains **0.704926788517008** and its check remains **false**; the resolved
four-grid window keeps its original meaning and criteria. Full-atmosphere
convergence, observational validation, and external radiative-transport
validation remain **false**. The result establishes arithmetic portability of
this archived component verification, not new physical validation.

## How the arithmetic enclosure is obtained

For finite, normal binary64 operands, the reduction bounds use
`u = 2^-53` and `gamma(n) = n*u/(1-n*u)`. Products and sums of the actual input
floats are evaluated exactly with `Fraction`. A dot product of length `n` uses
the conservative bound `gamma(2*n) * sum(abs(a[i]*b[i]))`. This scale remains
meaningful under cancellation; it is not proportional to a nearly zero
residual. Subtraction, boundary-change sums, absolute values, maxima, and
division are propagated as intervals. The operation count covers both separate
multiply/add evaluation and fused evaluation. No factor is fitted to the
observed 18 differences or to a scientific acceptance threshold.

The spectral reference is separately checked as follows:

1. The frozen binary64 operator, transformed initial state, steady state,
   background, transform and widths have an exact input fingerprint. Default
   and Haswell fingerprints agree. This ties the certificate to the actual
   rounded inputs used by the frozen recipe; it does not pretend that a
   reduction bound certifies `sin`, square-root assembly, or arbitrary new
   library implementations.
2. The operator is formed from the reflected lower triangle consumed by
   `scipy.linalg.eigh(lower=True)`. The originally assembled opposite triangle
   differs slightly from the lower one, so exact symmetry is not assumed for
   that raw array. An exact rational tridiagonal LDL-transpose factorization of
   the negative reflected operator has positive pivots. This certifies
   dissipativity independently of the approximate eigenvalues.
3. For the actual returned eigenvectors `V` and eigenvalues `Lambda`, exact
   rational residuals bound `rho = ||A V - V Lambda||` and
   `eta = ||V V^T - I||`. Frobenius norms provide upper bounds for the needed
   operator norms. With `eta < 1` and negative eigenvalues, Duhamel's formula
   gives the state error bound
   `(eta + t*rho*sqrt(1+eta))*||x||`. Telescoping the contractive backward-Euler
   resolvents gives the same `n*h = t` coefficient for the discrete reference.
4. Ideal backward-Euler amplification is evaluated as the exact rational
   `(1-lambda*t/n)^(-n)`. Ideal continuous amplification is enclosed with
   correctly rounded 80-digit `Decimal.exp` and outward endpoints. The actual
   NumPy `exp`/`log1p` recipe is compared with those ideal amplification values;
   no unverified one-ULP assumption about those library functions is used.
5. The amplitude dot products, reconstruction, transform, steady addition and
   concentration multiplication are included in the propagation. The output
   is computed from the eigensystem that was certified, and exact comparison
   with the frozen reference execution checks the linkage. The weighted norm
   reverse-triangle inequality propagates the concentration enclosure into
   the RMS diagnostics.

On both tested kernels, the exact LDL certificate has minimum pivot
3.724833826790944. The computed eigen-residual Frobenius upper bound is about
1.02432e-13 and the orthogonality bound about 1.85637e-15. The final JSON files
record the full per-reference diagnostics rather than using these rounded
figures as constants in the acceptance calculation.

Copied error-series values must exactly match their source metrics. Every
observed order is also checked against the ratio of its own saved error-series
values and an outward high-precision logarithm enclosure. This prevents a
disconnected change to a derived order from passing merely because a broader
spectral interval contains it.

Every original acceptance decision is evaluated again with the same original
threshold. If an arithmetic interval crosses or touches a threshold, verification
fails; the exact zero allowed by the nonnegative concentration criterion is the
explicit exception. Numerical types, semantic flags, and the historical negative
coarse-advection result remain exact.

## Limits of the certificate

The historical eigensolver intermediates were not archived. The audit therefore
does **not** invent an error budget for that historical eigensystem or claim a
bound for the difference between two independently certified historical and
current executions. The historical evidence is fixed by the published byte
anchors. The current execution supplies an independent enclosure for the ideal
reference associated with the fixed binary64 inputs; both saved and regenerated
allowed diagnostics are required to lie in the resulting acceptance enclosure.
Unknown drift is rejected. Acceptance on all future machines is not promised.

This is an arithmetic portability envelope, **not a strict physical-error
bound**. It does not bound continuum modeling error, establish full-atmosphere
convergence, add observational validation, or change the scope of the existing
transport experiments.

## Reproduction and tests

Restore the complete archived `advection_n256` field before verification or the
full-campaign unit test:

```bash
python -m research_tools.large_evidence restore \
  --manifest data/atmosphere_transport_benchmarks_2026-12-11/extended-storage/advection_n256-parts.json \
  --output data/atmosphere_transport_benchmarks_2026-12-11/extended/advection_n256.json.gz

env OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 \
  python -m unittest research_tools.test_independent_transport_audit -v

env -u OPENBLAS_CORETYPE OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 \
  python -m research_tools.independent_transport_audit verify \
  --directory data/atmosphere_transport_benchmarks_2026-12-11/extended

env OPENBLAS_CORETYPE=Haswell OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 \
  python -m research_tools.independent_transport_audit verify \
  --directory data/atmosphere_transport_benchmarks_2026-12-11/extended
```

`verification-commands.json` records the final command exit codes, timestamps,
runtime versions, source hashes and output hashes. `tests.log` records 13 passing
tests, including severe cancellation, exact amplification and dissipativity,
unexplained drift, wrong types and flags, threshold touching, broken metric/order
linkage, changed concentration bytes, resealed manifest/report, and a metric
outside its independently computed enclosure. The full-campaign test guards
against production solver calls. The final CLI reports also record zero new
production solver calls.

The original failure, initial backend comparisons, and input fingerprints are
retained alongside the final default and Haswell verification reports. Only new
audit modules and evidence are added; the original campaign remains byte exact.

## Numerical references

- Nicholas J. Higham, [The Accuracy of Floating Point Summation](https://nhigham.com/wp-content/uploads/2023/10/high93s.pdf), SIAM Journal on Scientific Computing 14(4), 1993: operand-scaled rounding bounds and cancellation.
- Python, [`decimal` documentation](https://docs.python.org/3/library/decimal.html): correctly rounded elementary functions and directed endpoint operations.
- SciPy, [`scipy.linalg.eigh` documentation](https://docs.scipy.org/doc/scipy/reference/generated/scipy.linalg.eigh.html): the selected matrix triangle and symmetric eigensystem contract.
