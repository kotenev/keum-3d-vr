# Original PR4 integration, selector v2

Run [47316411809](https://github.com/kotenev/keum-3d-vr/actions/runs/47316411809), head `4b4389732b5b58b96129e3790097dc92a8409ac8`, completed on 2026-12-04. Artifact `15835080426` had 840,798 bytes and ZIP SHA-256 `e92c0d1b3d6ddb1e1181dcc87d26fadc787ef3fea0952cdfc8a40d66f421a0bc`.

The gzip files preserve the exact uncompressed bytes of the original full live reports, raw/pipeline views, offline reports and graph. `provenance.json` records both stored and uncompressed SHA-256 values and the original ZIP member paths. Original workflow outcomes, model metadata and preflight are copied without reserialization. `job.log.gz` preserves the separately retrieved Actions job log; `actions-observation.json` is the recorded API status observation. `artifact-audit.json` is the independent audit, not an original CI result.

| Suite | Raw exact | Original v2 pipeline exact | Actual step |
| --- | ---: | ---: | --- |
| Fixture | 32/32 | 32/32 | success |
| Exposed former holdout | 26/28 | 27/28 | success |
| Exposed challenge | 33/36 | 36/36 | success |

All existing gates passed in this run. `h15` was the sole pipeline error. The raw failures were `h15`, `h26`, `n21`, `n23`, `n26`; deterministic policy corrections are not raw-model successes. Logs confirmed 478 concept-engine tests, 23 knowledge-service tests and SHACL conformance. The audit replayed all 96 captured cases with the original v2 implementation, comparing 16 fields per case. Reproducing that historical replay requires the matching implementation at the head commit and this archived graph; current v3 policy is a different computation.

The neighboring `2026-12-04-v3-recorded-counterfactual/` contains the separate calculation that applies v3 policy to these same recorded raw responses. It changes no file in this directory and makes no new model request. Both sets are exposed AI-authored regression evidence, not independent human validation, scientific verification or new biological observations.
