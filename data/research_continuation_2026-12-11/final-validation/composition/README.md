# Composition verification

The current scope and runner unit tests are retained in tests.log. The final verification uses a unique output path and is recorded in preflight.json.

The first verification command refused to replace a pre-existing build report (FileExistsError). initial-verify.log and initial-run-summary.json preserve that command failure. initial-preflight.json is the pre-existing report copied from the build directory, not the result of the failed command. No source or acceptance criterion was changed; the successful rerun uses the same verifier.
