# KEUM registry selection evaluation

Mode: **live**; status: **evaluated**; candidate source: **lexical**.

This benchmark tests selection of registry descriptions. It does not validate scientific claims or page-level source attribution.

Cases: 36 (24 answerable; 12 requiring abstention).
Annotation: `ai_authored_prerun_challenge_not_independently_human_validated`. Registry text drift: `False`.

| Metric | Value |
| --- | ---: |
| Retrieval recall in returned pool | 1.000 |
| Recall in bounded visible context | 1.000 |
| LLM selection precision | 0.857 |
| LLM selection recall | 0.857 |
| LLM selection F1 | 0.857 |
| LLM selection exact match | 0.857 |
| End-to-end exact match, all cases | 0.917 |
| Deterministic policy corrections | 2 |
| Invalid output rate among responses | 0.000 |
| Unavailable rate among attempts | 0.000 |
| Correct model abstention rate | 0.545 |
| False model abstention rate | 0.000 |
| Deterministic fallback rate | 0.000 |
| Rendered registry citation coverage | 1.000 |

Fallback results do not contribute to any LLM quality metric. Policy corrections affect the pipeline metric only; all selection and abstention gates still use the raw model output. An offline run has no LLM score.

## Cases

| Case | Expected IDs | Raw selected IDs | Returned IDs | Selector status | Policy correction | Exact raw selection |
| --- | --- | --- | --- | --- | --- | ---: |
| n01 | concept:2 | concept:2 | concept:2 | accepted | none | 1.000 |
| n02 | concept:9 | concept:9 | concept:9 | accepted | none | 1.000 |
| n03 | concept:13 | concept:13 | concept:13 | accepted | none | 1.000 |
| n04 | concept:14 | concept:14 | concept:14 | accepted | none | 1.000 |
| n05 | concept:24 | concept:24 | concept:24 | accepted | none | 1.000 |
| n06 | concept:30 | concept:30 | concept:30 | accepted | none | 1.000 |
| n07 | concept:39 | concept:39 | concept:39 | accepted | none | 1.000 |
| n08 | concept:45 | concept:45 | concept:45 | accepted | none | 1.000 |
| n09 | concept:47 | concept:47 | concept:47 | accepted | none | 1.000 |
| n10 | concept:51 | concept:51 | concept:51 | accepted | none | 1.000 |
| n11 | concept:59 | concept:59 | concept:59 | accepted | none | 1.000 |
| n12 | concept:71 | concept:71 | concept:71 | accepted | none | 1.000 |
| n13 | concept:73, concept:75 | concept:73, concept:75 | concept:73, concept:75 | accepted | none | 1.000 |
| n14 | concept:77, concept:78 | concept:77, concept:78 | concept:77, concept:78 | accepted | none | 1.000 |
| n15 | concept:79, concept:80 | concept:79, concept:80 | concept:79, concept:80 | accepted | none | 1.000 |
| n16 | concept:83, concept:84 | concept:83, concept:84 | concept:83, concept:84 | accepted | none | 1.000 |
| n17 | concept:85, concept:86 | concept:85, concept:86 | concept:85, concept:86 | accepted | none | 1.000 |
| n18 | concept:94, concept:95 | concept:94, concept:95 | concept:94, concept:95 | accepted | none | 1.000 |
| n19 | concept:108, concept:109 | concept:108, concept:109 | concept:108, concept:109 | accepted | none | 1.000 |
| n20 | concept:119, concept:120 | concept:119, concept:120 | concept:119, concept:120 | accepted | none | 1.000 |
| n21 | concept:474 | concept:474 | concept:474 | accepted | none | 1.000 |
| n22 | concept:485 | concept:485 | concept:485 | accepted | none | 1.000 |
| n23 | concept:488 | concept:488 | concept:488 | accepted | none | 1.000 |
| n24 | concept:493 | concept:493 | concept:493 | accepted | none | 1.000 |
| n25 | abstain | concept:51 | concept:51 | accepted | none | 0.000 |
| n26 | abstain | concept:75 | none | accepted | missing_explicit_dimensional_calibration | 0.000 |
| n27 | abstain | none | none | abstained | none | 1.000 |
| n28 | abstain | none | none | abstained | none | 1.000 |
| n29 | abstain | none | none | abstained | none | 1.000 |
| n30 | abstain | none | none | not_attempted | none | not measured |
| n31 | abstain | none | none | abstained | none | 1.000 |
| n32 | abstain | concept:537 | concept:537 | accepted | none | 0.000 |
| n33 | abstain | none | none | abstained | none | 1.000 |
| n34 | abstain | concept:53 | concept:53 | accepted | none | 0.000 |
| n35 | abstain | concept:33 | none | accepted | missing_explicit_requested_fact | 0.000 |
| n36 | abstain | none | none | abstained | none | 1.000 |

## Metric definitions

Retrieval averages use answerable cases. LLM quality averages raw completed model selections before deterministic policy: invalid outputs count as zero, unavailable responses are reported separately. Exact-name scope completion and dimensional-calibration refusals never improve a raw model metric or its existing gate. They are logged separately and affect end-to-end quality only after a valid model response. End-to-end quality uses every case: positive retrieval misses and model/transport/budget failures score zero; an empty retrieved context can correctly abstain at the pipeline level but never counts as a model abstention. Fallback evidence never enters LLM or end-to-end quality. Offline mode has no end-to-end LLM score. Conditional quality requires all relevant IDs in visible context. Empty gold with nonempty context requires explicit model abstention for the LLM metric; policy abstention is a distinct pipeline result. Fixture metrics concern the fixed candidate pool, not retrieval performance. Replay scores recorded model responses with the current pipeline policy, retaining the source report and implementation digests; it is not a new inference or a rewrite of a historical report.

## Reproduction

Benchmark SHA-256: `d67530e37a1a3fb627302daf7e2c3c340754cb9f9758a9eab81f818c6b8821e4`.
Registry text SHA-256: `b5165138408908d93e5af9be6c7b523dc44797ba90c1df371f929ddd13c43eb6`.

## Failed gates

- correct abstention rate = 0.5455, required min 0.7500
