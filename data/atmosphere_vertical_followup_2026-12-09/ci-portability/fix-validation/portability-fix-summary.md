# Test-only portability repair validation

Repair source: `research_tools/test_atmosphere_spectral_diagnostics.py`. SHA-256: `25050d1b4a9981a6c8c521ed8d462565f6d79aa553753d4d1ca6455acf20dd84`.

This repair edited only that test file. Root documentation changes are separate. All 86 explicitly listed source/data/report inputs in `portability-fix-inputs.json` retained their pre-test hashes; the executed physics binding is unchanged. This statement covers those enumerated inputs, not an assertion that the entire concurrent worktree is unchanged.

## Actual runs

| Run | Tests | Result | unittest seconds |
| --- | ---: | --- | ---: |
| default | 21 | PASS | 1.118 |
| Haswell | 21 | PASS | 1.074 |
| Nehalem | 21 | PASS | 1.088 |
| research-default | 247 | PASS | 18.305 |

## Exact commands

From the repository root with its Python environment:

```sh
env -u OPENBLAS_CORETYPE python -m unittest research_tools.test_atmosphere_spectral_diagnostics -v
env OPENBLAS_CORETYPE=Haswell python -m unittest research_tools.test_atmosphere_spectral_diagnostics -v
env OPENBLAS_CORETYPE=Nehalem python -m unittest research_tools.test_atmosphere_spectral_diagnostics -v
env -u OPENBLAS_CORETYPE python -m unittest discover -s research_tools -t . -v
```

The full research suite was run once after the fix. Exact interpreter paths, environment overrides, times and log hashes are in the four per-run JSON files and `portability-fix-summary.json`. The corresponding logs are `portability-fix-{default,Haswell,Nehalem,research-default}.log`.

## Comparison contract

The comparison remains exact except baseline/refined operands of the five nonnegative aggregate metrics. Their allowed difference uses binary64 unit roundoff and source-array operation counts: gamma=k*u/(1-k*u), bound=2*gamma/(1-gamma)*max(abs(actual),abs(retained)). There is no absolute tolerance floor. Both reports must independently contain the exact difference and exact normalized percentage computed from their own operands. This handles cancellation of nearby ozone columns without weakening the scientific gates.

Five new test groups accept a few ULP in aggregate operands and reject larger, internally consistent primitive changes; tiny/zero metric alterations; one-ULP forged derived fields in either or both reports; and changed metadata, flags, layers or tiny photolysis rates. Existing tamper, archive/hash, closure and provenance checks remain in place.

The original CI failure is preserved separately. This record describes local verification of a test-only fix, not a successful remote CI rerun.

## Actual interpreter and runtime observation

The commands above ran through `/opt/codex/runtimes/codex-primary-runtime/dependencies/python/bin/python`, resolving to its `python3.12`. After these runs, the same recorded interpreter and environment overrides reported Python **3.12.16**, NumPy **2.3.5**, SciPy **1.17.0**, and NumPy OpenBLAS **0.3.30** (pthreads). The observed core types were **SkylakeX** by default, **Haswell**, and **Nehalem** respectively. This is post-run runtime interrogation; it did not rerun tests. Full paths and library details are in `portability-fix-runtime-observed.json`.

The earlier interpreter `/workspace/scratch/8a4a10d5804e/keum-v22-venv/bin/python` currently resolves to the same executable and imports the exact same NumPy and SciPy package paths. Its venv prefix differs, so the recorded command path has been retained without relabeling these runs as venv executions. No equivalence to the complete remote CI binary/environment is claimed.
