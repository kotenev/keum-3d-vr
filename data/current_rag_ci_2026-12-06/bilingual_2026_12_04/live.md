# KEUM registry selection evaluation

Mode: **live**; status: **budget_exhausted**; candidate source: **lexical**.

This benchmark tests selection of registry descriptions. It does not validate scientific claims or page-level source attribution.

Cases: 60 (40 answerable; 20 requiring abstention).
Annotation: `isolated_ai_authored_not_human_validated`. Registry text drift: `False`.

| Metric | Value |
| --- | ---: |
| Retrieval recall in returned pool | 1.000 |
| Recall in bounded visible context | 1.000 |
| LLM selection precision | 0.823 |
| LLM selection recall | 0.880 |
| LLM selection F1 | 0.838 |
| LLM selection exact match | 0.780 |
| End-to-end exact match, all cases | 0.683 |
| Deterministic policy corrections | 4 |
| Invalid output rate among responses | 0.000 |
| Unavailable rate among attempts | 0.038 |
| Correct model abstention rate | 0.722 |
| False model abstention rate | 0.000 |
| Deterministic fallback rate | 0.167 |
| Rendered registry citation coverage | 1.000 |

Fallback results do not contribute to any LLM quality metric. Policy corrections affect the pipeline metric only; all selection and abstention gates still use the raw model output. An offline run has no LLM score.

## Cases

| Case | Expected IDs | Raw selected IDs | Returned IDs | Selector status | Policy correction | Exact raw selection |
| --- | --- | --- | --- | --- | --- | ---: |
| isolated-ai-20261204-001 | concept:489 | none | concept:489 | unavailable | none | not measured |
| isolated-ai-20261204-002 | concept:564, concept:565 | concept:564, concept:565 | concept:564, concept:565 | accepted | none | 1.000 |
| isolated-ai-20261204-003 | concept:544 | concept:543, concept:544 | concept:543, concept:544 | accepted | none | 0.000 |
| isolated-ai-20261204-004 | concept:419 | concept:419 | concept:419 | accepted | none | 1.000 |
| isolated-ai-20261204-005 | abstain | none | none | abstained | none | 1.000 |
| isolated-ai-20261204-006 | concept:551, concept:552 | concept:551, concept:552 | concept:551, concept:552 | accepted | none | 1.000 |
| isolated-ai-20261204-007 | concept:351, concept:352 | concept:351, concept:352 | concept:351, concept:352 | accepted | none | 1.000 |
| isolated-ai-20261204-008 | abstain | none | none | abstained | none | 1.000 |
| isolated-ai-20261204-009 | abstain | concept:553 | none | accepted | missing_explicit_requested_fact | 0.000 |
| isolated-ai-20261204-010 | abstain | none | none | abstained | none | 1.000 |
| isolated-ai-20261204-011 | concept:466 | concept:466 | concept:466 | accepted | none | 1.000 |
| isolated-ai-20261204-012 | concept:401 | concept:401 | concept:401 | accepted | none | 1.000 |
| isolated-ai-20261204-013 | concept:424 | concept:424 | concept:424 | accepted | none | 1.000 |
| isolated-ai-20261204-014 | concept:560 | concept:560 | concept:560 | accepted | none | 1.000 |
| isolated-ai-20261204-015 | concept:440 | concept:440 | concept:440 | accepted | none | 1.000 |
| isolated-ai-20261204-016 | concept:567 | concept:567 | concept:567 | accepted | none | 1.000 |
| isolated-ai-20261204-017 | concept:473 | concept:473 | concept:473 | accepted | none | 1.000 |
| isolated-ai-20261204-018 | concept:553 | concept:553, concept:554 | concept:553, concept:554 | accepted | none | 0.000 |
| isolated-ai-20261204-019 | abstain | none | none | abstained | none | 1.000 |
| isolated-ai-20261204-020 | concept:430 | concept:430 | concept:430 | accepted | none | 1.000 |
| isolated-ai-20261204-021 | concept:366 | concept:366 | none | accepted | missing_explicit_requested_fact | 1.000 |
| isolated-ai-20261204-022 | concept:100 | concept:100 | concept:100 | accepted | none | 1.000 |
| isolated-ai-20261204-023 | abstain | none | none | abstained | none | 1.000 |
| isolated-ai-20261204-024 | concept:421 | concept:421 | concept:421 | accepted | none | 1.000 |
| isolated-ai-20261204-025 | abstain | none | none | abstained | none | 1.000 |
| isolated-ai-20261204-026 | abstain | concept:151 | none | accepted | missing_explicit_requested_fact | 0.000 |
| isolated-ai-20261204-027 | concept:512 | concept:512 | concept:512 | accepted | none | 1.000 |
| isolated-ai-20261204-028 | concept:520 | concept:520 | concept:520 | accepted | none | 1.000 |
| isolated-ai-20261204-029 | concept:437 | concept:437, concept:292 | concept:437, concept:292 | accepted | none | 0.000 |
| isolated-ai-20261204-030 | concept:541, concept:542 | concept:541, concept:542 | concept:541, concept:542 | accepted | none | 1.000 |
| isolated-ai-20261204-031 | abstain | concept:416 | none | accepted | missing_explicit_requested_fact | 0.000 |
| isolated-ai-20261204-032 | concept:537 | concept:537 | concept:537 | accepted | none | 1.000 |
| isolated-ai-20261204-033 | concept:56, concept:57 | concept:56, concept:57 | concept:56, concept:57 | accepted | none | 1.000 |
| isolated-ai-20261204-034 | concept:269 | concept:269 | concept:269 | accepted | none | 1.000 |
| isolated-ai-20261204-035 | abstain | none | none | abstained | none | 1.000 |
| isolated-ai-20261204-036 | concept:529 | concept:529 | concept:529 | accepted | none | 1.000 |
| isolated-ai-20261204-037 | abstain | none | none | abstained | none | 1.000 |
| isolated-ai-20261204-038 | abstain | none | none | abstained | none | 1.000 |
| isolated-ai-20261204-039 | concept:404, concept:407 | concept:404, concept:407 | concept:404, concept:407 | accepted | none | 1.000 |
| isolated-ai-20261204-040 | concept:463 | concept:463, concept:530, concept:528, concept:539, concept:527, concept:540, concept:461, concept:464 | concept:463, concept:530, concept:528, concept:539, concept:527, concept:540, concept:461, concept:464 | accepted | none | 0.000 |
| isolated-ai-20261204-041 | abstain | none | none | abstained | none | 1.000 |
| isolated-ai-20261204-042 | abstain | none | none | abstained | none | 1.000 |
| isolated-ai-20261204-043 | concept:425 | concept:422 | concept:422 | accepted | none | 0.000 |
| isolated-ai-20261204-044 | concept:487 | concept:487 | concept:487 | accepted | none | 1.000 |
| isolated-ai-20261204-045 | abstain | none | none | abstained | none | 1.000 |
| isolated-ai-20261204-046 | abstain | concept:149 | concept:149 | accepted | none | 0.000 |
| isolated-ai-20261204-047 | abstain | none | none | abstained | none | 1.000 |
| isolated-ai-20261204-048 | concept:507 | concept:507, concept:509 | concept:507, concept:509 | accepted | none | 0.000 |
| isolated-ai-20261204-049 | abstain | concept:466 | concept:466 | accepted | none | 0.000 |
| isolated-ai-20261204-050 | concept:68, concept:69 | concept:69, concept:68 | concept:69, concept:68 | accepted | none | 1.000 |
| isolated-ai-20261204-051 | concept:390, concept:391 | concept:390, concept:391 | concept:390, concept:391 | accepted | none | 1.000 |
| isolated-ai-20261204-052 | concept:482 | none | concept:482 | unavailable | none | not measured |
| isolated-ai-20261204-053 | concept:555 | none | concept:555 | budget_exhausted | none | not measured |
| isolated-ai-20261204-054 | abstain | none | concept:482 | budget_exhausted | none | not measured |
| isolated-ai-20261204-055 | concept:103 | none | concept:103 | budget_exhausted | none | not measured |
| isolated-ai-20261204-056 | concept:467 | none | concept:467 | budget_exhausted | none | not measured |
| isolated-ai-20261204-057 | concept:496 | none | concept:496 | budget_exhausted | none | not measured |
| isolated-ai-20261204-058 | concept:416 | none | concept:416 | budget_exhausted | none | not measured |
| isolated-ai-20261204-059 | concept:355 | none | concept:355 | budget_exhausted | none | not measured |
| isolated-ai-20261204-060 | abstain | none | concept:509 | budget_exhausted | none | not measured |

## Metric definitions

Retrieval averages use answerable cases. LLM quality averages raw completed model selections before deterministic policy: invalid outputs count as zero, unavailable responses are reported separately. Exact-name scope completion and dimensional-calibration refusals never improve a raw model metric or its existing gate. They are logged separately and affect end-to-end quality only after a valid model response. End-to-end quality uses every case: positive retrieval misses and model/transport/budget failures score zero; an empty retrieved context can correctly abstain at the pipeline level but never counts as a model abstention. Fallback evidence never enters LLM or end-to-end quality. Offline mode has no end-to-end LLM score. Conditional quality requires all relevant IDs in visible context. Empty gold with nonempty context requires explicit model abstention for the LLM metric; policy abstention is a distinct pipeline result. Fixture metrics concern the fixed candidate pool, not retrieval performance. Replay scores recorded model responses with the current pipeline policy, retaining the source report and implementation digests; it is not a new inference or a rewrite of a historical report.

## Reproduction

Benchmark SHA-256: `2af03430f674a0809048f1850237e425ce33ae585669b3839eeea5e8be6bf645`.
Registry text SHA-256: `b5165138408908d93e5af9be6c7b523dc44797ba90c1df371f929ddd13c43eb6`.

## Failed gates

- fallback rate = 0.1667, required max 0.0000
- unavailable rate = 0.0385, required max 0.0000
- correct abstention rate = 0.7222, required min 0.8500
- end-to-end exact match = 0.6833, required min 0.8500
