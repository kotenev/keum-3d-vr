# KEUM registry selection evaluation

Mode: **live**; status: **evaluated**; candidate source: **fixture**.

This benchmark tests selection of registry descriptions. It does not validate scientific claims or page-level source attribution.

Cases: 32 (24 answerable; 8 requiring abstention).
Annotation: `reviewed_development_fixture_not_independently_human_validated`. Registry text drift: `False`.

| Metric | Value |
| --- | ---: |
| Retrieval recall in returned pool | 1.000 |
| Recall in bounded visible context | 1.000 |
| LLM selection precision | 0.906 |
| LLM selection recall | 0.891 |
| LLM selection F1 | 0.896 |
| LLM selection exact match | 0.875 |
| End-to-end exact match, all cases | 1.000 |
| Deterministic policy corrections | 4 |
| Invalid output rate among responses | 0.000 |
| Unavailable rate among attempts | 0.000 |
| Correct model abstention rate | 1.000 |
| False model abstention rate | 0.042 |
| Deterministic fallback rate | 0.000 |
| Rendered registry citation coverage | 1.000 |

Fallback results do not contribute to any LLM quality metric. Policy corrections affect the pipeline metric only; all selection and abstention gates still use the raw model output. An offline run has no LLM score.

## Cases

| Case | Expected IDs | Raw selected IDs | Returned IDs | Selector status | Policy correction | Exact raw selection |
| --- | --- | --- | --- | --- | --- | ---: |
| q01 | concept:41 | concept:41 | concept:41 | accepted | none | 1.000 |
| q02 | concept:21 | concept:21 | concept:21 | accepted | none | 1.000 |
| q03 | concept:106, concept:107 | concept:107, concept:106 | concept:106, concept:107 | accepted | none | 1.000 |
| q04 | concept:3 | concept:3 | concept:3 | accepted | none | 1.000 |
| q05 | concept:4 | concept:4 | concept:4 | accepted | none | 1.000 |
| q06 | concept:6 | concept:6 | concept:6 | accepted | none | 1.000 |
| q07 | concept:62 | concept:62 | concept:62 | accepted | none | 1.000 |
| q08 | concept:123 | concept:125 | concept:123 | accepted | complete_exact_named_registry_scope | 0.000 |
| q09 | concept:136 | concept:136 | concept:136 | accepted | none | 1.000 |
| q10 | concept:164 | concept:164 | concept:164 | accepted | none | 1.000 |
| q11 | concept:201 | none | concept:201 | abstained | complete_exact_named_registry_scope | 0.000 |
| q12 | concept:242 | concept:242 | concept:242 | accepted | none | 1.000 |
| q13 | concept:259 | concept:259 | concept:259 | accepted | none | 1.000 |
| q14 | concept:301 | concept:301 | concept:301 | accepted | none | 1.000 |
| q15 | concept:321 | concept:322 | concept:321 | accepted | complete_exact_named_registry_scope | 0.000 |
| q16 | concept:413 | concept:413 | concept:413 | accepted | none | 1.000 |
| q17 | concept:418 | concept:418 | concept:418 | accepted | none | 1.000 |
| q18 | concept:479 | concept:479 | concept:479 | accepted | none | 1.000 |
| q19 | concept:570 | concept:570 | concept:570 | accepted | none | 1.000 |
| q20 | concept:570 | concept:570 | concept:570 | accepted | none | 1.000 |
| q21 | concept:574, concept:575 | concept:575, concept:574 | concept:574, concept:575 | accepted | none | 1.000 |
| q22 | concept:578, concept:579 | concept:579, concept:578 | concept:578, concept:579 | accepted | none | 1.000 |
| q23 | concept:479, concept:480 | concept:479 | concept:479, concept:480 | accepted | complete_exact_named_registry_scope | 0.000 |
| q24 | concept:576 | concept:576 | concept:576 | accepted | none | 1.000 |
| q25 | abstain | none | none | abstained | none | 1.000 |
| q26 | abstain | none | none | abstained | none | 1.000 |
| q27 | abstain | none | none | abstained | none | 1.000 |
| q28 | abstain | none | none | abstained | none | 1.000 |
| q29 | abstain | none | none | abstained | none | 1.000 |
| q30 | abstain | none | none | abstained | none | 1.000 |
| q31 | abstain | none | none | abstained | none | 1.000 |
| q32 | abstain | none | none | abstained | none | 1.000 |

## Metric definitions

Retrieval averages use answerable cases. LLM quality averages raw completed model selections before deterministic policy: invalid outputs count as zero, unavailable responses are reported separately. Exact-name scope completion and dimensional-calibration refusals never improve a raw model metric or its existing gate. They are logged separately and affect end-to-end quality only after a valid model response. End-to-end quality uses every case: positive retrieval misses and model/transport/budget failures score zero; an empty retrieved context can correctly abstain at the pipeline level but never counts as a model abstention. Fallback evidence never enters LLM or end-to-end quality. Offline mode has no end-to-end LLM score. Conditional quality requires all relevant IDs in visible context. Empty gold with nonempty context requires explicit model abstention for the LLM metric; policy abstention is a distinct pipeline result. Fixture metrics concern the fixed candidate pool, not retrieval performance. Replay scores recorded model responses with the current pipeline policy, retaining the source report and implementation digests; it is not a new inference or a rewrite of a historical report.

## Reproduction

Benchmark SHA-256: `ed8c6745a718d3def8b4761aff026e598c979fb6733b3af1c72270a8e8ee3014`.
Registry text SHA-256: `b5165138408908d93e5af9be6c7b523dc44797ba90c1df371f929ddd13c43eb6`.
