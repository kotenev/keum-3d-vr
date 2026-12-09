# Numerical parity and runtime of the vectorized transfer solver

The pre-optimization source from commit `dea1faa` is preserved as
[`reference-radiation.py`](reference-radiation.py). Its SHA-256 is
`bf13e919e3c6fe39f8ac3dbf4798f59db2e99575ebf8ab88427dd34c2fbc0631`, matching
the 2.1 atmospheric source manifest. The new implementation evaluates the same
positive-ray shell intersections as arrays, assembles the same sparse block
system directly, and solves the local response and source in one factorization.
No angular, vertical, optical-depth, positivity or energy-balance condition was
relaxed. `_shell_length` remains an independently exercised scalar oracle.

## Actual comparison

The final [report](report-pinned.json) records five independently executed pairs
of calculations. Each pair uses the preserved old solver and the current solver,
including day, twilight, night, an internal source, and reflective ground. The
comparison threshold, fixed in the runner, is 2e-12 relative to each field maximum.
The five fields are actinic photons, direct/downward diffuse/upward diffuse flux
and absorbed energy. Zero fields have a zero difference by definition.

| Case | Old seconds | Current seconds | Observed ratio | Largest normalized difference |
|---|---:|---:|---:|---:|
| day_spherical | 0.423705 | 0.048710 | 8.698 | 4.002e-16 |
| twilight_spherical | 0.350181 | 0.052432 | 6.679 | 7.675e-16 |
| night_spherical | 0.234199 | 0.047134 | 4.969 | 0.000e+00 |
| plane_emission | 0.184976 | 0.039722 | 4.657 | 8.007e-16 |
| mixed_emission_reflection | 0.386628 | 0.049114 | 7.872 | 3.946e-16 |

Timings are observations from this local execution, not cross-machine guarantees.
The initial exploratory [timing report](report.json) is also retained; the final
report above identifies the runner with the pinned-reference check.
Numerical equality to the previous discretized solver is not an observational
validation or proof of its physical approximation. The separate DISORT comparison
remains the check against an independently implemented transfer code.

## Reproduce

From the repository root, use a fresh output path:

```bash
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m research_tools.atmosphere_v22_solver_parity \
  --output build/atmosphere-v22/solver-parity.json
python -m unittest labs.concave.advanced.test_radiation_vectorization -v
```
