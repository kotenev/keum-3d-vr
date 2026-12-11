# Component verification

Eight non-unit-test checks from the `atmosphere-components` job in
`.github/workflows/research-evidence-2026-12-11.yml` completed with exit code 0.
Exact commands, UTC timestamps, durations, stdout/stderr paths and SHA-256 values
are recorded in `run-summary.json`. No physical simulation or new observation
download was run. The separate 140-test run in the parent directory was not
repeated.

| Check | Result | What the gate establishes |
| --- | --- | --- |
| `storage-restoration` | Passed | Three parts reproduce the 18,316,489-byte advection archive; existing bytes were unchanged. |
| `carbon` | Passed | Saved fields reproduce the carbon-chamber report and its seven declared coupling/engineering checks. |
| `transport` | Passed | Saved fields reproduce the transport report and its ten declared component checks across 16 experiments. |
| `observations` | Passed | The retained four ozonesonde comparisons and their provenance reproduce. |
| `native-coordinate-headers` | Passed | Retained native-file header prefixes reproduce the recorded altitude/pressure interpretation. They are not complete native-resolution observation files. |
| `coordinate-operator` | Passed | The coordinate-transformed diagnostics for the same four retained profiles reproduce. |
| `coordinate-figures` | Passed | Figure files and their links to report data verify. |
| `published-coordinate-figure` | Passed | The documentation PNG is byte-identical to the verified figure. |

The carbon and transport commands additionally fail if their declared component
engineering checks fail. These are bounded checks of the documented synthetic
chamber and transport problems. Their successful exit does not establish full
atmospheric photochemistry, joint atmospheric convergence, external radiative
transport validation or agreement with atmospheric observations.

Observation verification explicitly returns `observational_validation=false`.
The coordinate operator additionally returns `geodetic_datum_established=false`.
The four profile L1 discrepancies are approximately 25.37%, 27.99%, 52.23% and
81.61%; reproducing these values is not an observational acceptance claim.

All eight stderr logs are empty. No implementation or frozen scientific source
was changed during these checks.
