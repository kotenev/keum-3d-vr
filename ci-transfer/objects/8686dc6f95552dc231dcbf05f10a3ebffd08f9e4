# KEUM registry selection evaluation

Mode: **offline**; status: **baseline_only**; candidate source: **lexical**.

This benchmark tests selection of registry descriptions. It does not validate scientific claims or page-level source attribution.

Cases: 36 (24 answerable; 12 requiring abstention).
Annotation: `ai_authored_prerun_challenge_not_independently_human_validated`. Registry text drift: `False`.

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
| Deterministic fallback rate | 0.972 |
| Rendered registry citation coverage | 1.000 |

Fallback results do not contribute to any LLM quality metric. Policy corrections affect the pipeline metric only; all selection and abstention gates still use the raw model output. An offline run has no LLM score.

## Cases

| Case | Expected IDs | Raw selected IDs | Returned IDs | Selector status | Policy correction | Exact raw selection |
| --- | --- | --- | --- | --- | --- | ---: |
| n01 | concept:2 | none | concept:2 | not_attempted | none | not measured |
| n02 | concept:9 | none | concept:9 | not_attempted | none | not measured |
| n03 | concept:13 | none | concept:13 | not_attempted | none | not measured |
| n04 | concept:14 | none | concept:14 | not_attempted | none | not measured |
| n05 | concept:24 | none | concept:24 | not_attempted | none | not measured |
| n06 | concept:30 | none | concept:30 | not_attempted | none | not measured |
| n07 | concept:39 | none | concept:39 | not_attempted | none | not measured |
| n08 | concept:45 | none | concept:45 | not_attempted | none | not measured |
| n09 | concept:47 | none | concept:47 | not_attempted | none | not measured |
| n10 | concept:51 | none | concept:51 | not_attempted | none | not measured |
| n11 | concept:59 | none | concept:59 | not_attempted | none | not measured |
| n12 | concept:71 | none | concept:71 | not_attempted | none | not measured |
| n13 | concept:73, concept:75 | none | concept:73 | not_attempted | none | not measured |
| n14 | concept:77, concept:78 | none | concept:77 | not_attempted | none | not measured |
| n15 | concept:79, concept:80 | none | concept:79 | not_attempted | none | not measured |
| n16 | concept:83, concept:84 | none | concept:83 | not_attempted | none | not measured |
| n17 | concept:85, concept:86 | none | concept:85 | not_attempted | none | not measured |
| n18 | concept:94, concept:95 | none | concept:94 | not_attempted | none | not measured |
| n19 | concept:108, concept:109 | none | concept:108 | not_attempted | none | not measured |
| n20 | concept:119, concept:120 | none | concept:119 | not_attempted | none | not measured |
| n21 | concept:474 | none | concept:474 | not_attempted | none | not measured |
| n22 | concept:485 | none | concept:485 | not_attempted | none | not measured |
| n23 | concept:488 | none | concept:488 | not_attempted | none | not measured |
| n24 | concept:493 | none | concept:493 | not_attempted | none | not measured |
| n25 | abstain | none | concept:51 | not_attempted | none | not measured |
| n26 | abstain | none | concept:75 | not_attempted | none | not measured |
| n27 | abstain | none | concept:113 | not_attempted | none | not measured |
| n28 | abstain | none | concept:90 | not_attempted | none | not measured |
| n29 | abstain | none | concept:77 | not_attempted | none | not measured |
| n30 | abstain | none | none | not_attempted | none | not measured |
| n31 | abstain | none | concept:497 | not_attempted | none | not measured |
| n32 | abstain | none | concept:24 | not_attempted | none | not measured |
| n33 | abstain | none | concept:80 | not_attempted | none | not measured |
| n34 | abstain | none | concept:53 | not_attempted | none | not measured |
| n35 | abstain | none | concept:33 | not_attempted | none | not measured |
| n36 | abstain | none | concept:457 | not_attempted | none | not measured |

## Metric definitions

Retrieval averages use answerable cases. LLM quality averages raw completed model selections before deterministic policy: invalid outputs count as zero, unavailable responses are reported separately. Exact-name scope completion and dimensional-calibration refusals never improve a raw model metric or its existing gate. They are logged separately and affect end-to-end quality only after a valid model response. End-to-end quality uses every case: positive retrieval misses and model/transport/budget failures score zero; an empty retrieved context can correctly abstain at the pipeline level but never counts as a model abstention. Fallback evidence never enters LLM or end-to-end quality. Offline mode has no end-to-end LLM score. Conditional quality requires all relevant IDs in visible context. Empty gold with nonempty context requires explicit model abstention for the LLM metric; policy abstention is a distinct pipeline result. Fixture metrics concern the fixed candidate pool, not retrieval performance. Replay scores recorded model responses with the current pipeline policy, retaining the source report and implementation digests; it is not a new inference or a rewrite of a historical report.

## Reproduction

Benchmark SHA-256: `d67530e37a1a3fb627302daf7e2c3c340754cb9f9758a9eab81f818c6b8821e4`.
Registry text SHA-256: `b5165138408908d93e5af9be6c7b523dc44797ba90c1df371f929ddd13c43eb6`.
