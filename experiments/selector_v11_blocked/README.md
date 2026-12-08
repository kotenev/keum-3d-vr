# Separately preregistered KEUM v11 paired blocks

This is a new experiment with six complete paired blocks, each comprising the
five original cohorts in both arms. It preserves the original 60-slot
counterbalanced within-block orders, original questions/gold/contexts, runtime,
model, generation controls, evaluator timeouts and acceptance gates. A single
local Docker host must serve all ten attempts of a block. Different hosts may
serve different blocks, and up to six blocks may run concurrently.

The original same-host 60-attempt plan is unchanged and remains unfulfilled by
this experiment. Its original driver, source freeze and auditor are unchanged.
The wrapper imports that driver from the exact published candidate checkout and
calls its source, registration, runtime and individual-attempt checks. The new
block and series auditors apply the separately registered block host scope.

## Source and registration

The candidate is commit `2c006819d2adb93c87b1c84e4ff1c40c4566c1c9`, tree
`3db73cfa386279a8bec07f582da6627d51cac0be`. The v10 baseline is
`9cc4f8b27161720d45e0638bfa0546e776990767`. The orchestration branch keeps this
harness and workflow outside both tested checkouts. The candidate's 163 frozen
files retain their original bytes.

The manifest binds the plan, wrapper, tests, this README and workflow before
inference. The first workflow job records its actual immutable Git commit/tree,
workflow/run identity and every manifest hash, then uploads a shared registration
artifact. All six block jobs depend on that successful upload, receive identical
registration bytes and verify them before warmup. The Git commit's own hash is
recorded by the registration job; it is not placed inside its own source files.
Each block additionally records its host boot fingerprint, CPU, memory, image
metadata and Python identity. Every attempt rechecks source and harness hashes.

Only the first run number and first attempt of the new push-only workflow are
accepted. The exact branch, repository, workflow path, event and commit must
match. A rerun or second fresh workflow run is rejected before inference. There
is no automatic retry, replacement, resume or selected-best-run mechanism.

## Runtime and evidence

The runner is the available `ubuntu-latest` host class; actual image and hardware
are recorded for every block. Identical hardware between blocks is not claimed.
The job limit is 350 minutes. The driver soft timeout is the smaller of 320
minutes or the remaining job budget, measured from the first step, less a
ten-minute evidence reserve. This observed outer budget is recorded and bound
before inference; original suite budgets are not reduced. The reserve is a
planning allowance, not a guarantee against VM loss or a platform hard kill.
The process can retain an interrupted ledger and upload evidence. Startup health probes may
retry before inference; model selection and warmup requests have zero retries.
The exact Ollama OCI digest and installed model digest are checked against real
Docker/API observations before and after each attempt. A single identical,
unscored warmup precedes every attempt.

The full source preflight makes no model requests. It covers both arms and all
five original cohorts: 432 case observations. Live execution retains raw model
responses, unchanged evaluator output, commands, warmup requests/responses,
runtime observations, timestamps, logs, immutable attempt records and SHA256
manifests. Each slot is journaled before it starts. Quality failures remain in
the schedule and execution continues. A cancellation or control drift stops the
block as incomplete, retaining unexecuted slots. Hard VM loss cannot guarantee
artifact delivery; a missing artifact must be reported as missing/incomplete.

The series audit requires all six blocks and all 60 slots exactly once. It checks
the shared workflow run, original contracts and acceptance gates, complete pairs,
same host throughout each block, local Docker endpoint, installed model and
container identity, retained bytes and within-block order. It does not impose
cross-block chronology and does not call the original single-host auditor with
weakened inputs. Policy replay is a further audit, explicitly not claimed by this
harness.

## Registered analysis

Report each arm's original gates and primary counts unchanged: 216 pipeline
cases and 215 potentially model-eligible cases per arm/block. Report raw exact
rates both on validated completed responses and, as a separately labeled
conservative rate, on all registered model-eligible cases; missing/failed
responses cannot improve the latter denominator. The conservative pipeline
rate also retains all scheduled cases. Unvalidated attempts receive no verified
credit in these conservative counts.

Report all 30 within-block suite contrasts and six block-total contrasts, with
descriptive means and ranges only when all required reports are validated.
Missing reports or failed control checks make the corresponding primary
contrast and the complete-series mean not computable. A complete valid report
that fails an original quality gate still contributes its observed comparison;
its gate failure remains visible. The `primary_comparisons_complete` and
`all_validated_reports_present` fields distinguish these situations. No
significance test or causal effect of individual edits is claimed. Six blocks
do not establish precision or independence of individual queries.

Before inference, the plan additionally registers a descriptive sensitivity
analysis excluding `isolated-20261206-040`, whose historical question was flagged
as materially ambiguous by the blind gold review. The primary 216 cases,
historical gold and every acceptance gate stay unchanged. This secondary count
has 215 pipeline cases per arm/block and has no acceptance gate. Missing reports
make the corresponding secondary contrast and complete-series secondary mean
not computable; available observations and missingness remain visible. It does
not correct or silently replace the historical label.

The new prospective bilingual holdout is not evaluated. Independent human gold
review is still required; AI review is not human validation.

## Local commands

Use the separately checked out source revisions. The default mode is offline:

```bash
python experiments/selector_v11_blocked/driver.py \
  --baseline /absolute/baseline --candidate /absolute/candidate \
  --harness /absolute/controller --block 1 --preflight-only \
  --out /absolute/new-preflight-directory
```

Only the preregistered GitHub workflow can use `--execute`. To audit retained
artifacts after downloading all six original ZIPs, preserve their bytes and
metadata first, extract them safely, and supply their `execution/` directories:

```bash
python experiments/selector_v11_blocked/driver.py \
  --baseline /absolute/baseline --candidate /absolute/candidate \
  --harness /absolute/controller --out /absolute/new-series-audit \
  --audit-blocks /evidence/1/execution /evidence/2/execution \
    /evidence/3/execution /evidence/4/execution /evidence/5/execution /evidence/6/execution
```

Directories are exclusive-create. Failure evidence is never overwritten. The
original raw CI metadata must also be archived and cross-checked against the
registration's run/commit/job identities; locally retained attestations alone
cannot authenticate that no unrecorded external experiments occurred.
