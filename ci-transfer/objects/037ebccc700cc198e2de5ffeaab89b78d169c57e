# KEUM registry selection evaluation

Mode: **offline**; status: **baseline_only**; candidate source: **lexical**.

This benchmark tests selection of registry descriptions. It does not validate scientific claims or page-level source attribution.

Cases: 32 (24 answerable; 8 requiring abstention).
Annotation: `reviewed_development_fixture_not_independently_human_validated`. Registry text drift: `False`.

| Metric | Value |
| --- | ---: |
| Retrieval recall in returned pool | 1.000 |
| Recall in bounded visible context | 1.000 |
| LLM selection precision | not measured |
| LLM selection recall | not measured |
| LLM selection F1 | not measured |
| LLM selection exact match | not measured |
| End-to-end exact match, all cases | not measured |
| Deterministic policy corrections | 0 |
| Invalid output rate among responses | not measured |
| Unavailable rate among attempts | not measured |
| Correct model abstention rate | not measured |
| False model abstention rate | not measured |
| Deterministic fallback rate | 0.969 |
| Rendered registry citation coverage | 1.000 |

Fallback results do not contribute to any LLM quality metric. Policy corrections affect the pipeline metric only; all selection and abstention gates still use the raw model output. An offline run has no LLM score.

## Cases

| Case | Expected IDs | Raw selected IDs | Returned IDs | Selector status | Policy correction | Exact raw selection |
| --- | --- | --- | --- | --- | --- | ---: |
| q01 | concept:41 | none | concept:41 | not_attempted | none | not measured |
| q02 | concept:21 | none | concept:21 | not_attempted | none | not measured |
| q03 | concept:106, concept:107 | none | concept:106 | not_attempted | none | not measured |
| q04 | concept:3 | none | concept:3 | not_attempted | none | not measured |
| q05 | concept:4 | none | concept:4 | not_attempted | none | not measured |
| q06 | concept:6 | none | concept:6 | not_attempted | none | not measured |
| q07 | concept:62 | none | concept:62 | not_attempted | none | not measured |
| q08 | concept:123 | none | concept:123 | not_attempted | none | not measured |
| q09 | concept:136 | none | concept:136 | not_attempted | none | not measured |
| q10 | concept:164 | none | concept:164 | not_attempted | none | not measured |
| q11 | concept:201 | none | concept:201 | not_attempted | none | not measured |
| q12 | concept:242 | none | concept:242 | not_attempted | none | not measured |
| q13 | concept:259 | none | concept:259 | not_attempted | none | not measured |
| q14 | concept:301 | none | concept:301 | not_attempted | none | not measured |
| q15 | concept:321 | none | concept:321 | not_attempted | none | not measured |
| q16 | concept:413 | none | concept:413 | not_attempted | none | not measured |
| q17 | concept:418 | none | concept:418 | not_attempted | none | not measured |
| q18 | concept:479 | none | concept:479 | not_attempted | none | not measured |
| q19 | concept:570 | none | concept:570 | not_attempted | none | not measured |
| q20 | concept:570 | none | concept:570 | not_attempted | none | not measured |
| q21 | concept:574, concept:575 | none | concept:574 | not_attempted | none | not measured |
| q22 | concept:578, concept:579 | none | concept:578 | not_attempted | none | not measured |
| q23 | concept:479, concept:480 | none | concept:479 | not_attempted | none | not measured |
| q24 | concept:576 | none | concept:576 | not_attempted | none | not measured |
| q25 | abstain | none | concept:581 | not_attempted | none | not measured |
| q26 | abstain | none | concept:41 | not_attempted | none | not measured |
| q27 | abstain | none | concept:21 | not_attempted | none | not measured |
| q28 | abstain | none | concept:136 | not_attempted | none | not measured |
| q29 | abstain | none | concept:374 | not_attempted | none | not measured |
| q30 | abstain | none | none | not_attempted | none | not measured |
| q31 | abstain | none | concept:41 | not_attempted | none | not measured |
| q32 | abstain | none | concept:477 | not_attempted | none | not measured |

## Metric definitions

Retrieval averages use answerable cases. LLM quality averages raw completed model selections before deterministic policy: invalid outputs count as zero, unavailable responses are reported separately. Exact-name scope completion and dimensional-calibration refusals never improve a raw model metric or its existing gate. They are logged separately and affect end-to-end quality only after a valid model response. End-to-end quality uses every case: positive retrieval misses and model/transport/budget failures score zero; an empty retrieved context can correctly abstain at the pipeline level but never counts as a model abstention. Fallback evidence never enters LLM or end-to-end quality. Offline mode has no end-to-end LLM score. Conditional quality requires all relevant IDs in visible context. Empty gold with nonempty context requires explicit model abstention for the LLM metric; policy abstention is a distinct pipeline result. Fixture metrics concern the fixed candidate pool, not retrieval performance. Replay scores recorded model responses with the current pipeline policy, retaining the source report and implementation digests; it is not a new inference or a rewrite of a historical report.

## Reproduction

Benchmark SHA-256: `ed8c6745a718d3def8b4761aff026e598c979fb6733b3af1c72270a8e8ee3014`.
Registry text SHA-256: `b5165138408908d93e5af9be6c7b523dc44797ba90c1df371f929ddd13c43eb6`.
