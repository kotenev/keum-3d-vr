# V11: prospective bilingual holdout draft

**Status: authored and statically checked; no retrieval, selector call or score is recorded for this set.**

The benchmark is `data/rag_selection_holdout_v11_2026-12-08.json`. It contains
60 questions: 30 Russian/English semantic pairs, with 30 single-record,
10 multiple-record and 20 required-abstention cases. The unit of independent
resampling is the semantic pair, not each translation. The descriptions are
registry text; matching a record does not verify its scientific claims.

## What the set covers

- Exact and nested titles, including a complete title that contains another
  record's title and a title containing numbers.
- A requested subject distinguished from a note heading, surrounding subject,
  or explicitly excluded neighboring record.
- Two-record comparisons and comparison context.
- Available qualitative descriptions, a literal printed page and a literal
  illustration filename.
- Missing measurements, formulas, experiments, procedures, causal mechanisms,
  datasets, DOI metadata, original-source quotations and numerical relations.
- Four deliberately disputed questions in two bilingual pairs. Their proposed
  interpretation and plausible alternatives are recorded for adjudication.

All 58 annotation candidate concepts are disjoint from the 479 candidate
concepts in the five historical suites (216 questions). Normalized question
strings also have no overlap. This is a limited, reproducible novelty check;
it does not establish semantic or statistical independence from development.
`candidate_ids` are examples for annotation, not a preselected live answer
context. The preregistered primary retrieval is the entire registry, lexical,
`k=8`.

## Proposed gold and independent review

Gold in this file is **an AI author's proposal**. No human reviewer has signed
it. A separate AI collaborator authored the questions, but its inherited
conversation contained the residual-error report and a partial selector source
excerpt. The author read no further selector implementation and did not run
retrieval or inference for these cases. `author_exposure` and the manifest's
exposure ledger disclose these limits. This is not a claim of blinded external
evaluation.

`annotation-packet.json` omits proposed gold, rationales and alternative answers
so that reviewers can receive a separate packet. It contains questions and the
58 relevant annotation candidate records. Reviewers must consult the complete
frozen `data/catalog.json` if the packet is insufficient. Pair identifiers are
retained to assess translation equivalence. With a public repository, access
separation is a procedural obligation, not a technical secrecy guarantee.

Before inference:

1. Two reviewers independently choose relevant IDs or abstention, identify the
   exact supporting text, and assess both languages without seeing model
   answers or proposed gold.
2. An adjudicator resolves disagreement. Pairs `v11-holdout-10` and
   `v11-holdout-20` need an explicit scope decision or rewritten successor
   questions. Do not silently drop them or choose an interpretation after
   observing selector answers.
3. Save a reviewed successor benchmark with a new version, review evidence,
   reviewer identities, hashes and a link to this unchanged draft. The review
   protocol determines whether reviewers qualify as independent; the file
   itself cannot certify their independence.
4. Freeze that reviewed benchmark, implementation, registry, prompts, model
   digest, runtime, generation parameters and the complete repetition plan.
   Record order, stopping rule, all planned attempts and first-use time before
   any selector execution.

The draft is marked
`blocked_pending_independent_gold_review_and_implementation_freeze`. A plain
legacy evaluator does not enforce this metadata; use the v11 controlled
experiment/review protocol, not a direct evaluator invocation, for a release
claim. Static tests do not count as first inference exposure.

## Acceptance and repeat experiments

The new diagnostic thresholds are copied unchanged from
`data/isolated_rag_2026-12-06/protocol.json`:

| Metric | Threshold |
| --- | ---: |
| Raw selection exact match | ≥ 0.75 |
| Pipeline end-to-end exact match | ≥ 0.85 |
| Invalid output rate | ≤ 0.02 |
| Unavailable response rate | 0 |
| Fallback rate | 0 |
| Correct abstention rate | ≥ 0.85 |
| False abstention rate | ≤ 0.10 |

Every historical suite keeps its own original gates. These additional
thresholds neither replace them nor lower them. Raw responses and policy
outputs must be reported separately. An empty visible context without a model
call is not a completed raw-model answer.

Every attempt, including infrastructure and quality failures, must be saved in
a fresh output directory with exact inputs and hashes. Never retry until a
passing run can be selected. Paired RU/EN questions require pair-level summaries
and, when intervals or bootstrap statistics are reported, pair-level sampling.
A baseline/candidate difference from one pair of runs does not establish a
causal effect; use the separately preregistered repeated, counterbalanced
experiment.

After an implementer inspects any selector outputs from this set, subsequent
runs are exposed regression evidence. Any new claimed blind holdout requires
fresh independent authoring and access separation. Publishing proposed gold
already limits secrecy, even while the draft remains unrun.

## Integrity and static checks

`authoring-manifest.json` pins the benchmark's file and canonical-content
hashes, the annotation packet, the current registry-text hash, all five source
benchmarks and the threshold source. Historical files are read-only inputs.
`validation/test_selector_v11_holdout.py` checks the hashes, bilingual pairing,
source annotations, distribution, disjointness, unresolved-review state and
absence of proposed gold in the reviewer packet. It calls no selector or
retrieval function.

```bash
python -m unittest validation.test_selector_v11_holdout -v
```
