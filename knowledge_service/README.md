# KEUM deployment
Set NEO4J_PASSWORD to a strong local password and run:
```bash
docker compose -f compose.knowledge.yml up -d --build
docker compose -f compose.knowledge.yml exec ollama ollama pull qwen2.5:7b
curl -X POST http://localhost:8000/index
curl -X POST http://localhost:8000/neo4j/import
curl 'http://localhost:8000/search?q=Merkaba&semantic=true'
```
API docs: http://localhost:8000/docs. Ports bind to localhost; no application authentication is implemented, so do not expose publicly. Model download requires network and resources. Neo4j import is additive; removed records are not automatically pruned. Qdrant collections are versioned by content/model name, not model revision. Run ontology validation with PYTHONPATH=concept_engine python knowledge_service/validate_ontology.py after installing requirements. SHACL validates structure, not scientific truth. Explicit approved normalized claims can be checked with claims.contradictions; empty registry means no reviewed claims, not consistency.