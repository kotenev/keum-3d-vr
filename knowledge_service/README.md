# KEUM deployment
Set NEO4J_PASSWORD to a strong local password and run:
```bash
docker compose -f compose.knowledge.yml up -d --build
docker compose -f compose.knowledge.yml exec ollama ollama pull qwen2.5:3b
curl -X POST http://localhost:8000/index
curl -X POST http://localhost:8000/neo4j/import
curl 'http://localhost:8000/search?q=Merkaba&semantic=true'
```
The Compose default is `qwen2.5:3b` with expected digest `357c53fb659c5076de1d65ccb0b397446227b71a42be9d1603d46168015c9e4b`, matching the recorded CI model. The embedding model is `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, pinned to immutable Hugging Face revision `e8f8c211226b894fcb81acc59f3b34ba3efd5f42`, dimension 384 and normalized cosine vectors. To change either model, explicitly update its matching `KEUM_LLM_DIGEST` or `KEUM_EMBEDDING_REVISION`/`KEUM_EMBEDDING_DIMENSION` and evaluate that configuration separately. A mutable tag with different bytes fails readiness. No score transfers automatically to a new model.

API docs: http://localhost:8000/docs. Ports bind to localhost; optional protection for mutations and LLM requests is described below. The first download requires network and resources; the pinned embedding revision can subsequently load from the persisted `model_cache` volume. Run ontology validation with `PYTHONPATH=concept_engine python knowledge_service/validate_ontology.py` after installing requirements. SHACL validates structure, not scientific truth. Explicit approved normalized claims can be checked with `claims.contradictions`; an empty registry means no reviewed claims.

## Current derived state and bounded refresh

The graph cache checks exact bytes of all five graph inputs at most every `KEUM_GRAPH_CACHE_TTL` seconds (default 5, allowed range greater than 0 through 300). `/ready`, indexing, semantic search and Neo4j audits force a source check. Graph construction rejects a source set that keeps changing during the read; it does not silently serve a stale snapshot as ready. This is a per-process cache, with a content digest shared through derived-state identities.

`POST /index` writes a content-addressed Qdrant collection bound to the entire normalized graph, scope, immutable embedding revision, dimensions, distance and normalization. `GET /index/status` audits the exact point IDs, expected payload hashes and vector configuration. Missing, extra, duplicate or wrong-bound points fail readiness and semantic search. An existing inconsistent collection is reported explicitly; old collections are retained for operator review. The audit checks logical index identity and completeness, not vector-value integrity or semantic retrieval quality.

`POST /neo4j/import` synchronizes only `:KEUMManaged` nodes and `:KEUM_LINK` relationships in `KEUM_GRAPH_SCOPE` (default `keum-3d-vr`). A managed transaction serializes writers, updates current records, removes stale owned records, repairs duplicate or wrongly bound owned relationships and checks convergence. `/neo4j/audit` reports missing, stale and changed owned records. Existing legacy `:KEUM` nodes remain untouched; migration or deletion of that unmanaged legacy namespace is an explicit operator task. No global or `DETACH DELETE` cleanup runs. A foreign relationship attached to a stale managed node blocks removal and rolls the transaction back; the operator must resolve that cross-namespace ownership conflict. Foreign nodes and relationships on retained managed nodes are preserved.

## Research evidence and claim audits

`python -m knowledge_service.research --statement-id MATH-GRAPH-DIFFUSION` returns a registered statement with its assumptions, proof steps, limitations and read-source locators after validating exact file bindings. An optional standalone read-only service starts with `uvicorn knowledge_service.research_api:app --host 127.0.0.1 --port 8001`; its routes are `/research` and `/research/{statement_id}`. It does not load the LLM/vector stack or modify the RAG selector. The separate quote-grammar v2 release and exposed regression are documented in [the RAG update](../mkdocs/rag-regression-update-2026-12-04.md). See [research access](../mkdocs/research-access.md).

`python -m knowledge_service.claims --output build/research/claim-opposition-audit.json` audits the canonical claim ledger. It distinguishes same-source attribution oppositions from disagreements between different sources, rejects every record with a duplicated ID and requires the scientific appraisal scope to match the assertion scope. See [claim oppositions](../mkdocs/claim-oppositions.md).

## Readiness and optional protection

`GET /health` checks API process liveness, so bootstrap can precede indexing and model download. `GET /ready` returns 200 only when graph sources are current, Qdrant has the complete exact current index, the pinned embedding model loads with the expected dimension, the managed Neo4j graph is current, and Ollama has exactly the configured model digest installed. It returns 503 with structured checks on missing or stale state. It does not claim inference quality, loaded GPU residency or scientific validity. Initialize the model, vector index and managed graph before requiring readiness.

Set `KEUM_API_TOKEN` before starting Compose to require `Authorization: Bearer <token>` for mutations and LLM requests. Read-only endpoints remain public to local clients. Do not expose this stack to the Internet without a properly configured authenticated reverse proxy and TLS. The token is optional for local development.

## Exposed regression and mandatory acceptance

The v3 selector adds a bounded bilingual grammar for explicitly requested attribution limitations already present in named registry descriptions. Unknown authorship, source identity and scientific proof remain separate questions. It preserves raw model abstentions and reports any deterministic completion in pipeline metrics only. The new implementation freeze is `data/rag_selection_policy_freeze_2026-12-04-attribution.json`; both older freezes, questions, gold IDs and gate thresholds remain historical inputs.

The integration workflow saves actual execution outcomes, full live reports, raw/pipeline views, model metadata and runtime audits before enforcing acceptance. `python -m knowledge_service.evaluation_acceptance` independently replays captured responses under the byte-bound current implementation, checks unchanged gates, canonical inputs and model identity, and writes `acceptance.json`. Its status is `accepted`, `diagnostic_failure` or `execution_failure`. `--strict` runs after artifact upload, verifies that the uploaded summary still matches the inputs and fails the job when acceptance is false. Diagnostic steps retain `continue-on-error` solely to preserve the remaining measurements; their failure cannot produce a successful accepted integration run.

The disposable CI Neo4j smoke checks a second idempotent sync, stale owned-data removal, rollback when a foreign relationship protects a stale node, and preservation of foreign records. Run it only on a disposable instance with `KEUM_SYNC_SMOKE_DISPOSABLE=1 python -m knowledge_service.smoke_managed_graph`.

## Intake for a future separately authored suite

No independent new holdout is supplied by this change. The three existing suites and new implementation unit tests are exposed regression data. `evaluate_selection.py --preregistered-gates` already enforces full-suite retrieval settings, exact registry text and fixed numeric thresholds, but cannot establish author independence or secrecy.

`python -m knowledge_service.blinded_suite freeze` adds a reusable pre-evaluation intake. A separate suite author must supply a new benchmark, a declaration and captured metadata for one chosen model. The declaration schema is `keum.blinded-suite-declaration.v1` with exactly these fields: `schema`, `suite_author`, `implementation_author`, `evaluation_operator`, `suite_authored_at`, `suite_sealed_at`, `implementer_had_seen_cases`, `evaluation_started`, `labels_review_status`. Named actors must be nonempty; the suite author and implementer must differ. The two Boolean fields must be false. Timestamps must include time zones, with implementation freeze before authoring, then sealing, then intake. Every benchmark gate is explicitly numeric and the registry snapshot must match exactly.

```bash
PYTHONPATH=concept_engine python -m knowledge_service.blinded_suite freeze \
  --benchmark data/new-sealed-suite.json \
  --declaration data/new-suite-declaration.json \
  --model-metadata build/new-suite-model.json \
  --out build/new-suite-intake.json
PYTHONPATH=concept_engine python -m knowledge_service.blinded_suite verify \
  --manifest build/new-suite-intake.json
```

The intake records exact benchmark, declaration, implementation freeze, canonical data and model metadata bindings, rejects known exposed questions, and refuses to overwrite an existing manifest. Re-run `verify` immediately before invoking the unchanged evaluator with `--preregistered-gates`, the same benchmark and model metadata. Keep raw model and pipeline scores separate and publish the declaration alongside any later result. Author identities and absence of prior exposure remain operator attestations: the tool explicitly reports `blinding_independently_verified:false` and `independent_human_validation:false`. Successful byte verification alone cannot certify a paraphrased exposed question as an independent test.
