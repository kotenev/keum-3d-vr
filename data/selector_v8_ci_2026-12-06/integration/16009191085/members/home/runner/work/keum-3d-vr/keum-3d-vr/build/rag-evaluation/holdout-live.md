# KEUM registry selection evaluation

Mode: **live**; status: **evaluated**; candidate source: **lexical**.

This benchmark tests selection of registry descriptions. It does not validate scientific claims or page-level source attribution.

Cases: 28 (20 answerable; 8 requiring abstention).
Annotation: `ai_authored_frozen_holdout_not_independently_human_validated`. Registry text drift: `False`.

| Metric | Value |
| --- | ---: |
| Retrieval recall in returned pool | 1.000 |
| Recall in bounded visible context | 1.000 |
| LLM selection precision | 0.821 |
| LLM selection recall | 0.821 |
| LLM selection F1 | 0.821 |
| LLM selection exact match | 0.821 |
| End-to-end exact match, all cases | 0.929 |
| Deterministic policy corrections | 3 |
| Invalid output rate among responses | 0.000 |
| Unavailable rate among attempts | 0.000 |
| Correct model abstention rate | 0.375 |
| False model abstention rate | 0.000 |
| Deterministic fallback rate | 0.000 |
| Rendered registry citation coverage | 1.000 |

Fallback results do not contribute to any LLM quality metric. Policy corrections affect the pipeline metric only; all selection and abstention gates still use the raw model output. An offline run has no LLM score.

## Cases

| Case | Expected IDs | Raw selected IDs | Returned IDs | Selector status | Policy correction | Exact raw selection |
| --- | --- | --- | --- | --- | --- | ---: |
| h01 | concept:12 | concept:12 | concept:12 | accepted | none | 1.000 |
| h02 | concept:31 | concept:31 | concept:31 | accepted | none | 1.000 |
| h03 | concept:52 | concept:52 | concept:52 | accepted | none | 1.000 |
| h04 | concept:72 | concept:72 | concept:72 | accepted | none | 1.000 |
| h05 | concept:81 | concept:81 | concept:81 | accepted | none | 1.000 |
| h06 | concept:230 | concept:230 | concept:230 | accepted | none | 1.000 |
| h07 | concept:128 | concept:128 | concept:128 | accepted | none | 1.000 |
| h08 | concept:141 | concept:141 | concept:141 | accepted | none | 1.000 |
| h09 | concept:435 | concept:435 | concept:435 | accepted | none | 1.000 |
| h10 | concept:205 | concept:205 | concept:205 | accepted | none | 1.000 |
| h11 | concept:360 | concept:360 | concept:360 | accepted | none | 1.000 |
| h12 | concept:459 | concept:459 | concept:459 | accepted | none | 1.000 |
| h13 | concept:382 | concept:382 | concept:382 | accepted | none | 1.000 |
| h14 | concept:325 | concept:325 | concept:325 | accepted | none | 1.000 |
| h15 | concept:500 | concept:500 | concept:500 | accepted | none | 1.000 |
| h16 | concept:483 | concept:483 | concept:483 | accepted | none | 1.000 |
| h17 | concept:434, concept:435 | concept:434, concept:435 | concept:434, concept:435 | accepted | none | 1.000 |
| h18 | concept:445, concept:446 | concept:445, concept:446 | concept:445, concept:446 | accepted | none | 1.000 |
| h19 | concept:439 | concept:439 | concept:439 | accepted | none | 1.000 |
| h20 | concept:462 | concept:462 | concept:462 | accepted | none | 1.000 |
| h21 | abstain | concept:52 | concept:52 | accepted | none | 0.000 |
| h22 | abstain | none | none | abstained | none | 1.000 |
| h23 | abstain | none | none | abstained | none | 1.000 |
| h24 | abstain | concept:128 | none | accepted | missing_explicit_requested_fact | 0.000 |
| h25 | abstain | concept:500 | none | accepted | missing_explicit_requested_fact | 0.000 |
| h26 | abstain | concept:434 | none | accepted | missing_explicit_dimensional_calibration | 0.000 |
| h27 | abstain | none | none | abstained | none | 1.000 |
| h28 | abstain | concept:483 | concept:483 | accepted | none | 0.000 |

## Metric definitions

Retrieval averages use answerable cases. LLM quality averages raw completed model selections before deterministic policy: invalid outputs count as zero, unavailable responses are reported separately. Exact-name scope completion and dimensional-calibration refusals never improve a raw model metric or its existing gate. They are logged separately and affect end-to-end quality only after a valid model response. End-to-end quality uses every case: positive retrieval misses and model/transport/budget failures score zero; an empty retrieved context can correctly abstain at the pipeline level but never counts as a model abstention. Fallback evidence never enters LLM or end-to-end quality. Offline mode has no end-to-end LLM score. Conditional quality requires all relevant IDs in visible context. Empty gold with nonempty context requires explicit model abstention for the LLM metric; policy abstention is a distinct pipeline result. Fixture metrics concern the fixed candidate pool, not retrieval performance. Replay scores recorded model responses with the current pipeline policy, retaining the source report and implementation digests; it is not a new inference or a rewrite of a historical report.

## Reproduction

Benchmark SHA-256: `cf382c0ed15bdf1e1aa7f692a620510d1fee77fbbb55ba329d04acc5f22f86da`.
Registry text SHA-256: `b5165138408908d93e5af9be6c7b523dc44797ba90c1df371f929ddd13c43eb6`.

## Failed gates

- correct abstention rate = 0.3750, required min 0.7500
