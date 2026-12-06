# First frozen RAG evaluation — original failure preserved

The first execution of the new isolated-author suite **failed its original
quality gates**. Archive integrity and exact recorded-response replay pass;
neither result changes that original model failure.

| Measure | Observed first-run result | Predeclared gate |
| --- | ---: | ---: |
| Completed valid model responses | 60/60 | No unavailable responses |
| Raw exact selection | 45/60 = 75% | At least 75% |
| Pipeline exact selection | 46/60 = 76.67% | At least 85% — **failed** |
| Correct abstentions | 13/20 = 65% | At least 85% — **failed** |
| False abstentions | 4/40 = 10% | At most 10% |
| Positive cases with complete visible context | 37/40 = 92.5% | Reported independently |
| Invalid / unavailable / fallback | 0 / 0 / 0 | Existing gates preserved |

The 15 raw errors consist of six single-target cases, two multi-target cases
and seven abstention cases. Three positive errors lack complete retrieved
context; five positive errors occur despite complete context. One deterministic
policy correction produces the distinct pipeline count of 46 rather than 45.
No question, gold label, threshold, original response or source implementation
was edited to improve this result.

## Exact provenance

- [Original run 47672911019](https://github.com/kotenev/keum-3d-vr/actions/runs/47672911019), attempt 1, workflow run number 1.
- Original workflow and sole `frozen-evaluation` job conclusion: `failure`.
- [Original artifact 15997124804](https://github.com/kotenev/keum-3d-vr/actions/runs/47672911019/artifacts/15997124804), 94,477 bytes, 17 files.
- Artifact SHA-256: `4c85421b06e8d8814ef6c072292e63780471779e12cef1d60018375cc62e16ec`.
- Suite-publication commit: `4dc86a960936f488761af7cdb80501e15675bfce`.
- Evaluated pre-authoring implementation: `552de37a0c26fb2d666c5a82ea12a2b01dc13461`.
- Inference interval: 2026-12-06 **16:26:25–16:35:58 UTC** (19:26:25–19:35:58 Europe/Moscow).
- Model: `qwen2.5:3b`, observed digest `357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b`.

The complete original GitHub ZIP is preserved as `artifact.zip`. Size, SHA-256,
every member CRC and all sealed input/output hashes were checked. `live.json`,
`summary.json` and `observed-model-metadata.json` are exact member copies for
review. The complete decoded GitHub job log is retained in `github-job.log.gz`.
Source metadata and the snapshot manifest retain the first-run identity and
failure. A later successful or unsuccessful exposed rerun cannot replace it.

## Reproduce the original result without new inference

```bash
git worktree add --detach build/first-rag-baseline 552de37a0c26fb2d666c5a82ea12a2b01dc13461
python -m validation.frozen_rag_archive verify \
  --package data/isolated_rag_first_run_2026-12-06 \
  --baseline build/first-rag-baseline \
  --output build/first-isolated-replay/report.json
python -m unittest validation.test_frozen_rag_archive -v
```

The verifier creates a fresh safe `git archive` snapshot of the immutable
baseline and runs that version's own complete recorded-response checks. Ignored
or untracked Python files in the caller's checkout never enter the replay. The
caller checkout is not modified. The subprocess uses an isolated interpreter;
network socket operations and further child processes are denied. Exact source,
canonical input, model, seal, gold, query/context, per-case score and aggregate
bindings are rechecked. This is a replay of captured responses, not a new model
evaluation.

The default command exits 0 when archive integrity and faithful replay pass;
its JSON still records `original_gate_status="failed"` and the two failures.
Add `--require-original-gates` to make the original quality failure produce
exit code 1. This separates preservation of valid evidence from model quality
without suppressing either result.

The original AI-author isolation is an operator attestation, not independently
verified human review. The first suite was run against the implementation frozen
before authoring. Once the results and questions are inspected, later use is an
exposed regression. This evaluation measures registry evidence selection, not
scientific truth of KEUM, free-form factual accuracy, or page-level attribution.
