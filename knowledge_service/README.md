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

API docs: http://localhost:8000/docs. Ports bind to localhost; no application authentication is implemented, so do not expose publicly. Model download requires network and resources. Neo4j import is additive; removed records are not automatically pruned. Qdrant collections are versioned by content/model name, not model revision. Run ontology validation with PYTHONPATH=concept_engine python knowledge_service/validate_ontology.py after installing requirements. SHACL validates structure, not scientific truth. Explicit approved normalized claims can be checked with claims.contradictions; empty registry means no reviewed claims, not consistency.

## Readiness and optional protection

`GET /ready` checks connectivity to graph data, Neo4j, Qdrant and the Ollama API; it does not guarantee a downloaded model or a populated vector index. Set `KEUM_API_TOKEN` before starting Compose to require `Authorization: Bearer <token>` for mutations and LLM requests. Read-only endpoints remain public to local clients. Do not expose this stack to the Internet without a properly configured authenticated reverse proxy and TLS. The token is optional for local development.
