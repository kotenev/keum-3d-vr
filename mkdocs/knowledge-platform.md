# KEUM Knowledge Platform

Run `python3 concept_engine/knowledge_platform.py` to generate JSON, RDF/Turtle, Neo4j CSV and Cypher import files in `build/knowledge`. Open `knowledge-viewer.html` and select `graph.json` for interactive projected 3D viewing.

For semantic search install `pip install sentence-transformers` and run `python3 concept_engine/knowledge_platform.py --semantic --query 'Merkaba'`. For optional LLM synthesis set `KEUM_LLM_BASE_URL` (including API version path), `KEUM_LLM_MODEL`, and optionally `KEUM_LLM_API_KEY`, then add `--llm`. Context is sent to the configured endpoint; use a local endpoint for private data. Model downloads may require internet.

Neo4j: copy CSV files into the server import directory and execute `import.cypher` using Cypher Shell. RDF export represents nodes and reified relations; it is not a complete formal OWL reasoning ontology. `review.json` flags duplicate labels and explicit negation for editorial review, not proven contradictions. No causal links are inferred automatically. Browser, Neo4j and LLM integration require separate runtime verification.
