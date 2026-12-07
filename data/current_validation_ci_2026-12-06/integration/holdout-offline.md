# KEUM registry selection evaluation

Mode: **offline**; status: **baseline_only**; candidate source: **lexical**.

This benchmark tests selection of registry descriptions. It does not validate scientific claims or page-level source attribution.

Cases: 28 (20 answerable; 8 requiring abstention).
Annotation: `ai_authored_frozen_holdout_not_independently_human_validated`. Registry text drift: `False`.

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
| Deterministic fallback rate | 1.000 |
| Rendered registry citation coverage | 1.000 |

Fallback results do not contribute to any LLM quality metric. Policy corrections affect the pipeline metric only; all selection and abstention gates still use the raw model output. An offline run has no LLM score.

## Cases

| Case | Expected IDs | Raw selected IDs | Returned IDs | Selector status | Policy correction | Exact raw selection |
| --- | --- | --- | --- | --- | --- | ---: |
| h01 | concept:12 | none | concept:12 | not_attempted | none | not measured |
| h02 | concept:31 | none | concept:31 | not_attempted | none | not measured |
| h03 | concept:52 | none | concept:52 | not_attempted | none | not measured |
| h04 | concept:72 | none | concept:72 | not_attempted | none | not measured |
| h05 | concept:81 | none | concept:81 | not_attempted | none | not measured |
| h06 | concept:230 | none | concept:230 | not_attempted | none | not measured |
| h07 | concept:128 | none | concept:128 | not_attempted | none | not measured |
| h08 | concept:141 | none | concept:141 | not_attempted | none | not measured |
| h09 | concept:435 | none | concept:435 | not_attempted | none | not measured |
| h10 | concept:205 | none | concept:205 | not_attempted | none | not measured |
| h11 | concept:360 | none | concept:360 | not_attempted | none | not measured |
| h12 | concept:459 | none | concept:459 | not_attempted | none | not measured |
| h13 | concept:382 | none | concept:382 | not_attempted | none | not measured |
| h14 | concept:325 | none | concept:325 | not_attempted | none | not measured |
| h15 | concept:500 | none | concept:500 | not_attempted | none | not measured |
| h16 | concept:483 | none | concept:483 | not_attempted | none | not measured |
| h17 | concept:434, concept:435 | none | concept:434 | not_attempted | none | not measured |
| h18 | concept:445, concept:446 | none | concept:445 | not_attempted | none | not measured |
| h19 | concept:439 | none | concept:439 | not_attempted | none | not measured |
| h20 | concept:462 | none | concept:462 | not_attempted | none | not measured |
| h21 | abstain | none | concept:52 | not_attempted | none | not measured |
| h22 | abstain | none | concept:141 | not_attempted | none | not measured |
| h23 | abstain | none | concept:230 | not_attempted | none | not measured |
| h24 | abstain | none | concept:128 | not_attempted | none | not measured |
| h25 | abstain | none | concept:500 | not_attempted | none | not measured |
| h26 | abstain | none | concept:434 | not_attempted | none | not measured |
| h27 | abstain | none | concept:459 | not_attempted | none | not measured |
| h28 | abstain | none | concept:483 | not_attempted | none | not measured |

## Metric definitions

Retrieval averages use answerable cases. LLM quality averages raw completed model selections before deterministic policy: invalid outputs count as zero, unavailable responses are reported separately. Exact-name scope completion and dimensional-calibration refusals never improve a raw model metric or its existing gate. They are logged separately and affect end-to-end quality only after a valid model response. End-to-end quality uses every case: positive retrieval misses and model/transport/budget failures score zero; an empty retrieved context can correctly abstain at the pipeline level but never counts as a model abstention. Fallback evidence never enters LLM or end-to-end quality. Offline mode has no end-to-end LLM score. Conditional quality requires all relevant IDs in visible context. Empty gold with nonempty context requires explicit model abstention for the LLM metric; policy abstention is a distinct pipeline result. Fixture metrics concern the fixed candidate pool, not retrieval performance. Replay scores recorded model responses with the current pipeline policy, retaining the source report and implementation digests; it is not a new inference or a rewrite of a historical report.

## Reproduction

Benchmark SHA-256: `cf382c0ed15bdf1e1aa7f692a620510d1fee77fbbb55ba329d04acc5f22f86da`.
Registry text SHA-256: `b5165138408908d93e5af9be6c7b523dc44797ba90c1df371f929ddd13c43eb6`.
