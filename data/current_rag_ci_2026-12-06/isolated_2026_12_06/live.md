# KEUM registry selection evaluation

Mode: **live**; status: **evaluated**; candidate source: **lexical**.

This benchmark tests selection of registry descriptions. It does not validate scientific claims or page-level source attribution.

Cases: 60 (40 answerable; 20 requiring abstention).
Annotation: `None`. Registry text drift: `False`.

| Metric | Value |
| --- | ---: |
| Retrieval recall in returned pool | 1.000 |
| Recall in bounded visible context | 1.000 |
| LLM selection precision | 0.715 |
| LLM selection recall | 0.783 |
| LLM selection F1 | 0.734 |
| LLM selection exact match | 0.650 |
| End-to-end exact match, all cases | 0.750 |
| Deterministic policy corrections | 6 |
| Invalid output rate among responses | 0.000 |
| Unavailable rate among attempts | 0.000 |
| Correct model abstention rate | 0.500 |
| False model abstention rate | 0.000 |
| Deterministic fallback rate | 0.000 |
| Rendered registry citation coverage | 1.000 |

Fallback results do not contribute to any LLM quality metric. Policy corrections affect the pipeline metric only; all selection and abstention gates still use the raw model output. An offline run has no LLM score.

## Cases

| Case | Expected IDs | Raw selected IDs | Returned IDs | Selector status | Policy correction | Exact raw selection |
| --- | --- | --- | --- | --- | --- | ---: |
| isolated-20261206-001 | concept:428 | concept:428, concept:427 | concept:428, concept:427 | accepted | none | 0.000 |
| isolated-20261206-002 | concept:465 | concept:465 | concept:465 | accepted | none | 1.000 |
| isolated-20261206-003 | concept:471 | concept:471 | concept:471 | accepted | none | 1.000 |
| isolated-20261206-004 | concept:165 | concept:165 | concept:165 | accepted | none | 1.000 |
| isolated-20261206-005 | concept:501 | concept:501, concept:502 | concept:501, concept:502 | accepted | none | 0.000 |
| isolated-20261206-006 | concept:517 | concept:517, concept:504, concept:512, concept:521, concept:525, concept:528, concept:546, concept:500 | concept:517, concept:504, concept:512, concept:521, concept:525, concept:528, concept:546, concept:500 | accepted | none | 0.000 |
| isolated-20261206-007 | concept:525 | concept:525 | concept:525 | accepted | none | 1.000 |
| isolated-20261206-008 | concept:533 | concept:533 | concept:533 | accepted | none | 1.000 |
| isolated-20261206-009 | concept:395 | concept:395 | concept:395 | accepted | none | 1.000 |
| isolated-20261206-010 | concept:354 | concept:354, concept:357 | concept:354, concept:357 | accepted | none | 0.000 |
| isolated-20261206-011 | concept:131 | concept:131 | concept:131 | accepted | none | 1.000 |
| isolated-20261206-012 | concept:327 | concept:327 | concept:327 | accepted | none | 1.000 |
| isolated-20261206-013 | concept:66 | concept:66 | concept:66 | accepted | none | 1.000 |
| isolated-20261206-014 | concept:266 | concept:266 | concept:266 | accepted | none | 1.000 |
| isolated-20261206-015 | concept:99 | concept:99 | concept:99 | accepted | none | 1.000 |
| isolated-20261206-016 | concept:111 | concept:111 | concept:111 | accepted | none | 1.000 |
| isolated-20261206-017 | concept:431 | concept:431 | concept:431 | accepted | none | 1.000 |
| isolated-20261206-018 | concept:464 | concept:464 | concept:464 | accepted | none | 1.000 |
| isolated-20261206-019 | concept:284 | concept:152 | concept:152 | accepted | none | 0.000 |
| isolated-20261206-020 | concept:383 | concept:383 | concept:383 | accepted | none | 1.000 |
| isolated-20261206-021 | concept:514 | concept:514, concept:513 | concept:514, concept:513 | accepted | none | 0.000 |
| isolated-20261206-022 | concept:519 | concept:519 | concept:519 | accepted | none | 1.000 |
| isolated-20261206-023 | concept:400 | concept:400, concept:396 | concept:400, concept:396 | accepted | none | 0.000 |
| isolated-20261206-024 | concept:536 | concept:536 | concept:536 | accepted | none | 1.000 |
| isolated-20261206-025 | concept:568 | concept:568 | concept:568 | accepted | none | 1.000 |
| isolated-20261206-026 | concept:358 | concept:358 | concept:358 | accepted | none | 1.000 |
| isolated-20261206-027 | concept:156 | concept:156 | concept:156 | accepted | none | 1.000 |
| isolated-20261206-028 | concept:365 | concept:365 | concept:365 | accepted | none | 1.000 |
| isolated-20261206-029 | concept:256 | concept:256 | concept:256 | accepted | none | 1.000 |
| isolated-20261206-030 | concept:35 | concept:35, concept:446 | concept:35, concept:446 | accepted | none | 0.000 |
| isolated-20261206-031 | concept:336 | concept:43 | concept:43 | accepted | none | 0.000 |
| isolated-20261206-032 | concept:285 | concept:285 | concept:285 | accepted | none | 1.000 |
| isolated-20261206-033 | concept:132, concept:134 | concept:132, concept:134 | concept:132, concept:134 | accepted | none | 1.000 |
| isolated-20261206-034 | concept:190, concept:191 | concept:190, concept:191 | concept:190, concept:191 | accepted | none | 1.000 |
| isolated-20261206-035 | concept:309, concept:310 | concept:311, concept:310 | concept:311, concept:310 | accepted | none | 0.000 |
| isolated-20261206-036 | concept:454, concept:455 | concept:454, concept:455 | concept:454, concept:455 | accepted | none | 1.000 |
| isolated-20261206-037 | concept:408, concept:409 | concept:408, concept:409 | concept:408, concept:409 | accepted | none | 1.000 |
| isolated-20261206-038 | concept:249, concept:250 | concept:249, concept:250 | concept:249, concept:250 | accepted | none | 1.000 |
| isolated-20261206-039 | concept:515, concept:526 | concept:515, concept:526 | concept:515, concept:526 | accepted | none | 1.000 |
| isolated-20261206-040 | concept:476, concept:441 | concept:26, concept:476, concept:181, concept:33 | concept:26, concept:476, concept:181, concept:33 | accepted | none | 0.000 |
| isolated-20261206-041 | abstain | none | none | abstained | none | 1.000 |
| isolated-20261206-042 | abstain | concept:443, concept:276 | none | accepted | missing_explicit_requested_fact | 0.000 |
| isolated-20261206-043 | abstain | none | none | abstained | none | 1.000 |
| isolated-20261206-044 | abstain | none | none | abstained | none | 1.000 |
| isolated-20261206-045 | abstain | concept:449 | none | accepted | missing_explicit_requested_fact | 0.000 |
| isolated-20261206-046 | abstain | concept:492 | concept:492 | accepted | none | 0.000 |
| isolated-20261206-047 | abstain | none | none | abstained | none | 1.000 |
| isolated-20261206-048 | abstain | concept:535, concept:534, concept:536 | none | accepted | missing_explicit_requested_fact | 0.000 |
| isolated-20261206-049 | abstain | none | none | abstained | none | 1.000 |
| isolated-20261206-050 | abstain | concept:571 | none | accepted | missing_explicit_dimensional_calibration | 0.000 |
| isolated-20261206-051 | abstain | none | none | abstained | none | 1.000 |
| isolated-20261206-052 | abstain | none | none | abstained | none | 1.000 |
| isolated-20261206-053 | abstain | none | none | abstained | none | 1.000 |
| isolated-20261206-054 | abstain | concept:267 | concept:267 | accepted | none | 0.000 |
| isolated-20261206-055 | abstain | concept:523 | none | accepted | missing_explicit_requested_fact | 0.000 |
| isolated-20261206-056 | abstain | none | none | abstained | none | 1.000 |
| isolated-20261206-057 | abstain | concept:576 | concept:576 | accepted | none | 0.000 |
| isolated-20261206-058 | abstain | none | none | abstained | none | 1.000 |
| isolated-20261206-059 | abstain | concept:327 | none | accepted | missing_explicit_requested_fact | 0.000 |
| isolated-20261206-060 | abstain | concept:475 | concept:475 | accepted | none | 0.000 |

## Metric definitions

Retrieval averages use answerable cases. LLM quality averages raw completed model selections before deterministic policy: invalid outputs count as zero, unavailable responses are reported separately. Exact-name scope completion and dimensional-calibration refusals never improve a raw model metric or its existing gate. They are logged separately and affect end-to-end quality only after a valid model response. End-to-end quality uses every case: positive retrieval misses and model/transport/budget failures score zero; an empty retrieved context can correctly abstain at the pipeline level but never counts as a model abstention. Fallback evidence never enters LLM or end-to-end quality. Offline mode has no end-to-end LLM score. Conditional quality requires all relevant IDs in visible context. Empty gold with nonempty context requires explicit model abstention for the LLM metric; policy abstention is a distinct pipeline result. Fixture metrics concern the fixed candidate pool, not retrieval performance. Replay scores recorded model responses with the current pipeline policy, retaining the source report and implementation digests; it is not a new inference or a rewrite of a historical report.

## Reproduction

Benchmark SHA-256: `8ff339e538ac8837b4e749f85f94c633740d6d883da1cd7178cfd24d80b26d0c`.
Registry text SHA-256: `b5165138408908d93e5af9be6c7b523dc44797ba90c1df371f929ddd13c43eb6`.

## Failed gates

- selection exact match = 0.6500, required min 0.7500
- correct abstention rate = 0.5000, required min 0.8500
- end-to-end exact match = 0.7500, required min 0.8500
