# Counterfactual v11.1 policy on all six original candidate blocks

**All 30 reports reproduced: raw quality remains 1260/1290; pipeline quality changes from 1290/1296 to 1292/1296. Four error occurrences remain, all one exposed question (`isolated-20261206-002`) in blocks 2–5.** The two corrected occurrences are `isolated-ai-20261204-050` in blocks 1 and 6. There are zero new pipeline regressions and all 30 original report gates pass.

This package applies the already frozen v11.1 policy to all retained first-v11 candidate responses from GitHub Actions run 48053434229. It is a posthoc deterministic counterfactual, with no new model inference. The 1296 observations repeat the same 216 exposed cases six times. They are not 1296 independent questions or an independently validated holdout. The source/gold assessment was informed by the reported residual and is an AI-assisted technical review, not a blinded human review.

## Results

| Original block | Cases | Raw exact/completed, unchanged | Original pipeline exact | Counterfactual pipeline exact | Original gates |
| --- | ---: | ---: | ---: | ---: | --- |
| 1 | 216 | 210/215 | 215 | 216 | passed |
| 2 | 216 | 210/215 | 215 | 215 | passed |
| 3 | 216 | 210/215 | 215 | 215 | passed |
| 4 | 216 | 210/215 | 215 | 215 | passed |
| 5 | 216 | 210/215 | 215 | 215 | passed |
| 6 | 216 | 210/215 | 215 | 216 | passed |
| **Total** | **1296** | **1260/1290** | **1290** | **1292** | **all passed** |

The original repeated-study outcomes remain in their original ZIPs and in `original-completion-audit.json`. The separate sensitivity view excluding the previously flagged `isolated-20261206-040` is 1284→1286/1290; it introduces no changed gate or gold. No causal prompt effect, future model improvement, significance test, or completion of the original same-host experiment is established here.

## Exact provenance and replay

The executed policy comes from clean Git commit `5a5f6669fe5ba3d8bc3863e3b6b0cf1716715359`, tree `a8a466297a249f16a8ab294445ce05328e5c1175`. Both the original v11.1 source verifier before/after replay and a final Git status check pass. Its freeze SHA256 is `b543184e4e1c38e692b48fcaaf6ff2109b5ed5db5edc0bdde2b055a575a2e36e`. The analysis script SHA256 is `69a3fecaa4323e526ad7f45c4b121e234bd1845126b1f2f191236fe785ee5e0e`.

`input-plan.json` enumerates exactly five suites in each of six blocks, with all 30 report member names and hashes. The six original GitHub ZIP byte hashes, lengths, and artifact IDs are pinned in both the plan and analysis script. The script reads each original report directly from its ZIP. It loads evaluator and policy modules only from the exact clean source checkout, records their paths/hashes, and disables socket and process operations during all source checks and replay.

Every query, gold set, raw response, raw selected ID list, selector status, retrieval/visible ID list, context hash, retrieval/context configuration, benchmark bytes, registry bytes, and per-report gate threshold is checked. All raw aggregate metrics except replay latency must stay identical. Request-analysis hints may change because this is an explicit counterfactual policy replay, never an exact audit of first-v11 policy behavior. Every report and all case comparisons are saved. `verification-receipt.json` independently recounts the persisted gzip reports after the replay process exits.

To reproduce, use a separate **clean checkout** at the exact v11.1 source commit and run from the repository root. The output directory must be new:

```sh
python -I -B data/selector_completion_2026-12-11/v11_1_counterfactual/replay.py \
  --source /path/to/clean-v11-1-checkout \
  --evidence-root "$PWD" \
  --plan data/selector_completion_2026-12-11/v11_1_counterfactual/input-plan.json \
  --out-dir build/selector-completion/counterfactual-rerun-01
```

The executable argument template and code/input hashes are also in `reproduction.json`.

## Retained visual-motif residual

The question asks for the central symbol with an eye inside a triangle. Expected `concept:465` is already first in the visible retrieval window. Its description says “Центральный треугольник с изображением глаза.” In blocks 2–5 the raw model selects `concept:416`, whose own text mentions nested circle, triangle, and square, with no eye. Blocks 1 and 6 select the expected record correctly. The frozen v11.1 policy has no recognized named-record or visual-conjunction scope for this query, so these four unsupported partial matches remain unchanged.

Only `concept:465` combines the eye and triangle among the eight visible records; the same Russian-stem scan finds no other combination in the 581-card catalog. This is supporting catalog analysis, not a general semantic proof. The source description says *with a depiction of an eye*, not literally *inside*. The benchmark annotation interprets the relation as containment. The present analysis preserves that original gold and does not upgrade it into independent image/source validation.

`residual-queue.json` retains the four exact occurrences, raw outputs, original/replayed report hashes, and concrete future work. A general guard deserves design and adversarial validation: it should require each requested visual component and relation to be supported affirmatively in the same visible record. It must handle negation, reversed relations, disjunction, missing context, multiple plausible matches, and unknown modifiers. Separate cards must not supply pieces of a supposed single motif, and “with” must not silently become “inside.”

An automatic replacement requires one uniquely supported record under a general parser; case IDs, catalog IDs, full benchmark strings, and retrieval rank must not drive it. An abstention remains wrong against this positive gold. A future version needs adversarial Russian/English examples across unrelated motif families, unchanged historical replays, and an independently reviewed unexposed evaluation for any generalization claim. This package implements no production guard and claims no perfect performance from either 216 or 1296 observations.

## Files

- `replay-01/summary.json`: full aggregate, per-report controls, fixes, and retained residuals.
- `replay-01/reports/*.json.gz`: all 30 complete counterfactual evaluator reports.
- `replay-01/case-comparisons.json.gz`: all 1296 original/counterfactual comparisons.
- `case-002-assessment.json`: six original observations, visible record text, source hashes, and prospective rule conditions.
- `residual-queue.json`: one open semantic failure with four retained occurrences.
- `replay.py`, `input-plan.json`, `reproduction.json`: executable analysis and pinned inputs.
- `verification-receipt.json` and `package-manifest.json`: persisted-output recount and package byte inventory.
