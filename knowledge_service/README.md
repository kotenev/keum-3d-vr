# KEUM deployment
Set NEO4J_PASSWORD to a strong local password and run:
```bash
docker compose -f compose.knowledge.yml up -d --build
docker compose -f compose.knowledge.yml exec ollama ollama pull qwen2.5:3b
curl -X POST http://localhost:8000/index
curl -X POST http://localhost:8000/neo4j/import
curl 'http://localhost:8000/search?q=Merkaba&semantic=true'
```
The Compose default is `qwen2.5:3b`, matching the model configuration evaluated in CI. Set `KEUM_LLM_MODEL` explicitly to use another model and evaluate that configuration separately; the CI score does not transfer automatically to it.

API docs: http://localhost:8000/docs. Ports bind to localhost; optional protection for mutations and LLM requests is described below. Model download requires network and resources. Neo4j import is additive; removed records are not automatically pruned. Qdrant collections are versioned by content/model name, not model revision. Run ontology validation with PYTHONPATH=concept_engine python knowledge_service/validate_ontology.py after installing requirements. SHACL validates structure, not scientific truth. Explicit approved normalized claims can be checked with claims.contradictions; empty registry means no reviewed claims, not consistency.

## Research evidence and claim audits

`python -m knowledge_service.research --statement-id MATH-GRAPH-DIFFUSION` returns a registered statement with its assumptions, proof steps, limitations and read-source locators after validating exact file bindings. An optional standalone read-only service starts with `uvicorn knowledge_service.research_api:app --host 127.0.0.1 --port 8001`; its routes are `/research` and `/research/{statement_id}`. It does not load the LLM/vector stack or modify the RAG selector. The separate quote-grammar v2 release and exposed regression are documented in [the RAG update](../mkdocs/rag-regression-update-2026-12-04.md). See [research access](../mkdocs/research-access.md).

`python -m knowledge_service.claims --output build/research/claim-opposition-audit.json` audits the canonical claim ledger. It distinguishes same-source attribution oppositions from disagreements between different sources, rejects every record with a duplicated ID and requires the scientific appraisal scope to match the assertion scope. See [claim oppositions](../mkdocs/claim-oppositions.md).

## Readiness and optional protection

`GET /ready` checks connectivity to graph data, Neo4j, Qdrant and the Ollama API; it does not guarantee a downloaded model or a populated vector index. Set `KEUM_API_TOKEN` before starting Compose to require `Authorization: Bearer <token>` for mutations and LLM requests. Read-only endpoints remain public to local clients. Do not expose this stack to the Internet without a properly configured authenticated reverse proxy and TLS. The token is optional for local development.
