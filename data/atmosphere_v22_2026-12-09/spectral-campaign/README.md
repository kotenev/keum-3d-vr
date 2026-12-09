# Source-aware transport: completed 2.2 coupled campaign

This package retains **nine new, actually executed coupled atmospheric runs**.
The [plan](plan.json) fixed all parameters and tolerances before execution.
It contains the complete 74-file implementation/data/viewer source binding and
is separate from the archived 2.1 experiments. No old result is overwritten.

The new opt-in `spectral_grid_policy=source_adaptive` retains the ordinary transport
seed nodes and protects additional native solar knots. It greedily splits intervals
until the integral of the absolute reconstruction error is bounded separately in
each of seven UV bands. This bound concerns the pinned piecewise-linear incident
energy spectrum. It does not bound transfer or photolysis errors. Both sides of
known piecewise physics boundaries are explicit, and the optional photolysis
quadrature treats those boundaries without smearing a jump across a finite cell.

The legacy mode remains the default and retains its previous parameter dictionary.
The source-adaptive mode is available through the normal Experiment/CLI/API path.

## Design fixed before execution

All runs use the archived short-case physical settings: clear atmosphere, solar
elevation 35 degrees, 20 seconds, one 20-second coupling step, altitude refinement 1,
2 streams, visible step 25 nm, prescribed AFGL background, and no external upper O2
screen. The source ladder keeps the base UV spacing at 5 nm and changes the allowed
source reconstruction error through 8%, 4%, 2%, 1%. The transport ladder keeps that
source tolerance at 1% and changes the base UV spacing 10, 5, 2.5, 1.25 nm.
These percentages control the incident-source representation and are not estimates
of the physical error. Two new legacy 20 nm / 10 nm controls are also retained.

Acceptance for each new ladder requires **both final adjacent comparisons** to
change every declared metric by at most 1%, using
`abs(fine-coarse)/max(abs(fine),abs(coarse))`. This threshold was in the frozen plan.
Metrics are surface direct flux, surface diffuse flux, O3 column, O(1D) column and
the 630.0 nm oxygen emission line. Adaptive source tolerances are not spatial grid
sizes; no Richardson order is fitted to their ratios.

## Actual numerical results

| Sequence | From | To | Largest change across five metrics |
|---|---|---|---:|
| Source tolerance | source_08 | source_04 | 0.692639349% |
| Source tolerance | source_04 | source_02 | 0.095446684% |
| Source tolerance | source_02 | source_01 | 0.050660315% |
| Transport spacing | transport_10 | source_01 | 0.045052330% |
| Transport spacing | source_01 | transport_2p5 | 0.023694968% |
| Transport spacing | transport_2p5 | transport_1p25 | 0.024257147% |

Both preregistered sensitivity checks passed. The finest source comparison is
**0.050660315%**; the finest transport
comparison is **0.024257147%**.
Maximum atomic-column drift is `1.17010962e-15`;
maximum diffuse-volume-source energy-budget residual is
`1.96496591e-16`. Spherical illumination has a
local diffuse-volume-source budget; this is not a global 3D solar-energy claim.

The new legacy controls give **15.748746417%**.
This is a new execution with the vectorized numerical solver, not a byte-identical
reissue of the original **15.7486254465%** result. The original archive and its
15.7486254465% result remain unchanged. Tiny differences between new/old runs are
not used to alter any acceptance threshold.

## Independent incident-source diagnostic

The [separate source audit](incident-source-audit-final.json) evaluates the ozone
O(1D) photolysis integral on native-source knots plus three fine reference grids
(0.1, 0.05, 0.025 nm) at 250, 255, 265, 273 K. It applies no atmospheric attenuation,
solar-zenith cosine or fitted scaling. The reference-resolution check passed
at the previously defined 1e-5 total-integral tolerance.

| Case | Transport nodes | Difference from dense source integral at 250 K |
|---|---:|---:|
| legacy_20 | 188 | -29.348748992% |
| legacy_10 | 199 | +5.108845582% |
| source_08 | 491 | +0.350971360% |
| source_04 | 780 | -0.135770289% |
| source_02 | 1201 | +0.092856673% |
| source_01 | 1710 | -0.049512793% |
| transport_10 | 1706 | -0.008686021% |
| transport_2p5 | 1735 | -0.035437456% |
| transport_1p25 | 1784 | -0.039607548% |

The initial exploratory source-audit output is also retained in
[incident-source-audit.json](incident-source-audit.json); the final version above
adds dependency hashes and explicit reference-refinement checks. The values are
identical, and neither source audit replaces the coupled calculations.

## Stored evidence and reproduction

`results/*.json.gz` contain every complete result. `receipts/*.json` identify both
compressed and decompressed SHA-256, byte counts, exact plan hash, elapsed wall
time and independently integrated metrics. [report.json](report.json) was created
only after all nine results passed the artifact validator, exact parameter/source
binding checks and raw-field integration.
[completed-resume-verification.json](completed-resume-verification.json) verifies
all nine completed tasks with a guard that raises if a physical solver is called.
The guard recorded zero new solver calls.

To repeat from the matching source checkout, use a fresh directory:

```bash
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m research_tools.atmosphere_v22_spectral_campaign plan \
  --directory build/atmosphere-v22-repeat
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m research_tools.atmosphere_v22_spectral_campaign run \
  --directory build/atmosphere-v22-repeat --workers 2
python -m research_tools.atmosphere_v22_spectral_campaign analyze \
  --directory build/atmosphere-v22-repeat
python -m research_tools.atmosphere_v22_source_audit \
  --directory build/atmosphere-v22-repeat --output build/atmosphere-v22-repeat/source-audit.json
python -m research_tools.atmosphere_v22_resume_audit \
  --directory build/atmosphere-v22-repeat --output build/atmosphere-v22-repeat/resume-audit.json
```

Calling `run` again verifies completed receipts and executes only missing tasks.
Source changes or a modified plan/runner are rejected. This package was built
using the pinned NCAR solar and cross-section tables already in the repository;
upstream metadata and licenses remain in `labs/concave/advanced/data/`.
NCAR's independent [TUV model documentation](https://www2.acom.ucar.edu/modeling/tropospheric-ultraviolet-and-visible-tuv-radiation-model)
explains the model family supplying the reference data; it does not certify
this newly implemented adaptive sampling algorithm.

## Limits that remain

The result establishes small measured sensitivities in this 20-second case under
the declared refinement ladders. It does not establish a rigorous error bound,
asymptotic convergence, uncertainty of missing spectral lines, a stationary
atmosphere or observational agreement. `asymptotic_convergence_established` and
`observational_validation` remain `false`; `scientific_gate_passed` remains `null`.
Vertical, angular and macro-time errors, unresolved O2 Schumann–Runge lines,
climatological inputs and missing chemistry remain separate questions.
