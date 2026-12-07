"""Local registry API with explicit derived-state and model readiness."""
import json
import os
from pathlib import Path
import secrets
from functools import lru_cache
import urllib.request

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse

from knowledge_service import managed_graph
from knowledge_service.runtime_state import (
    DEFAULT_LLM_DIGEST, DEFAULT_LLM_MODEL, GraphCache, audit_model, audit_points,
    embedding_identity, index_spec, project_scope,
)

ROOT = Path(__file__).resolve().parents[1]
app = FastAPI(title="KEUM Knowledge API")


@app.middleware("http")
async def protect_mutations(request: Request, call_next):
    token = os.getenv("KEUM_API_TOKEN")
    protected = request.method not in ("GET", "HEAD", "OPTIONS") or request.query_params.get("llm", "").lower() in ("true", "1", "yes", "on")
    if token and protected:
        supplied = request.headers.get("Authorization", "")
        if not secrets.compare_digest(supplied.encode(), ("Bearer " + token).encode()):
            return JSONResponse({"detail": "Unauthorized"}, status_code=401)
    return await call_next(request)


@lru_cache(maxsize=1)
def graph_cache():
    from knowledge_graph import build
    return GraphCache(build, ROOT, ttl=float(os.getenv("KEUM_GRAPH_CACHE_TTL", "5")))


def graph(force=False):
    return graph_cache().snapshot(force=force)["graph"]


@lru_cache(maxsize=2)
def encoder(model, revision):
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(model, revision=revision)


def client():
    from qdrant_client import QdrantClient
    return QdrantClient(url=os.getenv("QDRANT_URL", "http://localhost:6333"), timeout=10)


def neo_driver():
    from neo4j import GraphDatabase
    return GraphDatabase.driver(os.getenv("NEO4J_URI", "bolt://localhost:7687"),
                                auth=("neo4j", os.environ["NEO4J_PASSWORD"]), connection_timeout=5)


def current_spec(g=None):
    return index_spec(graph(force=True) if g is None else g, embedding_identity(), project_scope())


def collection():
    return current_spec()["collection"]


def vector_audit(c, spec):
    name = spec["collection"]
    if not c.collection_exists(name):
        return {"status": "current_collection_missing", "current": False, "collection": name,
                "expected_count": len(spec["expected_points"]), "index_sha256": spec["index_sha256"]}
    info = c.get_collection(name)
    vectors = info.config.params.vectors
    dimension = getattr(vectors, "size", None)
    distance = getattr(vectors, "distance", None)
    distance = getattr(distance, "value", distance)
    points, offset, seen_offsets = [], None, set()
    while True:
        page, next_offset = c.scroll(collection_name=name, offset=offset, limit=256, with_payload=True, with_vectors=False)
        points.extend({"id": row.id, "payload": row.payload} for row in page)
        if len(points) > max(10000, 2 * len(spec["expected_points"])):
            raise ValueError("Unexpectedly large current index; audit aborted")
        if next_offset is None:
            break
        if next_offset in seen_offsets:
            raise ValueError("Repeated vector index cursor")
        seen_offsets.add(next_offset)
        offset = next_offset
    return audit_points(spec, points, dimension, distance)


def llm_audit():
    name = os.getenv("KEUM_LLM_MODEL", DEFAULT_LLM_MODEL)
    expected = os.getenv("KEUM_LLM_DIGEST", DEFAULT_LLM_DIGEST if name == DEFAULT_LLM_MODEL else "")
    base = os.getenv("KEUM_LLM_BASE_URL", "http://localhost:11434/v1").rstrip("/")
    if not base.endswith("/v1"):
        raise ValueError("Readiness requires a digest-capable Ollama endpoint ending in /v1")
    headers = {}
    if os.getenv("KEUM_LLM_API_KEY"):
        headers["Authorization"] = "Bearer " + os.environ["KEUM_LLM_API_KEY"]
    request = urllib.request.Request(base[:-3] + "/api/tags", headers=headers)
    with urllib.request.urlopen(request, timeout=5) as response:
        metadata = json.load(response)
    return audit_model(metadata, name, expected)


@app.get("/ready")
def ready():
    checks, details = {}, {}
    try:
        snapshot = graph_cache().snapshot(force=True)
        g = snapshot["graph"]
        checks["graph"] = bool(g["nodes"])
        details["graph"] = {key: value for key, value in snapshot.items() if key != "graph"}
    except Exception as exc:
        return JSONResponse({"schema": "keum.runtime-readiness.v2", "ready": False,
                             "checks": {"graph": False}, "details": {"graph": {"status": "unavailable", "error_type": type(exc).__name__}}}, status_code=503)
    try:
        c = client()
        c.get_collections()
        checks["qdrant"] = True
        details["index"] = vector_audit(c, current_spec(g))
        checks["current_index"] = details["index"]["current"]
    except Exception as exc:
        checks["current_index"] = False
        checks.setdefault("qdrant", False)
        details["index"] = {"status": "unavailable", "error_type": type(exc).__name__}
    try:
        identity = embedding_identity()
        dimension = encoder(identity["model"], identity["revision"]).get_sentence_embedding_dimension()
        checks["embedding_model"] = dimension == identity["dimension"]
        details["embedding_model"] = {**identity, "observed_dimension": dimension,
                                      "current": checks["embedding_model"]}
    except Exception as exc:
        checks["embedding_model"] = False
        details["embedding_model"] = {"status": "unavailable", "error_type": type(exc).__name__}
    try:
        with neo_driver() as driver:
            driver.verify_connectivity()
            checks["neo4j"] = True
            with driver.session(database=os.getenv("NEO4J_DATABASE", "neo4j")) as session:
                details["managed_graph"] = session.execute_read(managed_graph.audit, g, project_scope())
        checks["current_managed_graph"] = details["managed_graph"]["current"]
    except Exception as exc:
        checks["current_managed_graph"] = False
        checks.setdefault("neo4j", False)
        details["managed_graph"] = {"status": "unavailable", "error_type": type(exc).__name__}
    try:
        details["model"] = llm_audit()
        checks["llm_api"] = True
        checks["configured_model"] = details["model"]["current"]
    except Exception as exc:
        checks["llm_api"] = checks["configured_model"] = False
        details["model"] = {"status": "unavailable", "error_type": type(exc).__name__}
    ok = all(checks.values())
    return JSONResponse({"schema": "keum.runtime-readiness.v2", "ready": ok, "checks": checks, "details": details,
                         "scope": "Current derived-state and installed-model identity; not inference quality or scientific verification"}, status_code=200 if ok else 503)


@app.get("/health")
def health():
    return {"status": "ok", "scope": "API process only"}


@app.get("/graph")
def get_graph():
    return graph()


@app.get("/viewer")
def viewer():
    return FileResponse("knowledge-viewer.html")


@app.get("/review")
def review():
    from knowledge_platform import review_candidates
    return review_candidates(graph())


@app.get("/index/status")
def index_status():
    return vector_audit(client(), current_spec())


@app.post("/index")
def index():
    from qdrant_client import models
    g = graph(force=True)
    spec, c = current_spec(g), client()
    identity = spec["embedding"]
    rows = [row for row in g["nodes"] if row["kind"] == "concept"]
    vectors = encoder(identity["model"], identity["revision"]).encode(
        [row["label"] + " " + row.get("description", "") for row in rows], normalize_embeddings=True)
    if not rows or any(len(vector) != identity["dimension"] for vector in vectors):
        raise HTTPException(409, "Embedding dimension differs from the configured identity")
    if current_spec()["index_sha256"] != spec["index_sha256"]:
        raise HTTPException(409, "Registry changed while encoding; retry against the current snapshot")
    name = spec["collection"]
    if not c.collection_exists(name):
        c.create_collection(name, vectors_config=models.VectorParams(size=identity["dimension"], distance=models.Distance.COSINE))
    c.upsert(name, points=[models.PointStruct(id=int(row["id"].split(":")[1]), vector=vector.tolist(),
        payload=spec["expected_points"][int(row["id"].split(":")[1])]) for row, vector in zip(rows, vectors)], wait=True)
    audit = vector_audit(c, spec)
    if not audit["current"] or current_spec()["index_sha256"] != spec["index_sha256"]:
        raise HTTPException(409, {"message": "Index is incomplete, inconsistent or no longer current", "audit": audit})
    return {"collection": name, "indexed": len(rows), "index_sha256": spec["index_sha256"], "embedding": identity, "audit": audit}


@app.get("/neo4j/audit")
def neo_audit():
    with neo_driver() as driver, driver.session(database=os.getenv("NEO4J_DATABASE", "neo4j")) as session:
        return session.execute_read(managed_graph.audit, graph(force=True), project_scope())


@app.post("/neo4j/import")
def neo_import():
    g = graph(force=True)
    database = os.getenv("NEO4J_DATABASE", "neo4j")
    try:
        with neo_driver() as driver:
            managed_graph.ensure_constraints(driver, database)
            with driver.session(database=database) as session:
                result = session.execute_write(managed_graph.synchronize, g, project_scope())
    except managed_graph.ForeignRelationshipConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    return result


@app.get("/search")
def search(q: str = Query(min_length=1, max_length=500), semantic: bool = False,
           llm: bool = False, k: int = Query(8, ge=1, le=20)):
    from knowledge_graph import retrieve, preserve_named_results
    g = graph(force=semantic)
    if not semantic:
        result = retrieve(g, q, k)
    else:
        c, spec = client(), current_spec(g)
        checked = vector_audit(c, spec)
        if not checked["current"]:
            raise HTTPException(409, {"message": "Run POST /index for the current graph and embedding revision", "audit": checked})
        identity = spec["embedding"]
        hits = c.query_points(spec["collection"], query=encoder(identity["model"], identity["revision"]).encode(
            q, normalize_embeddings=True).tolist(), limit=k).points
        lookup = {row["id"]: row for row in g["nodes"]}
        for hit in hits:
            expected = spec["expected_points"].get(hit.id)
            if expected is None or any((hit.payload or {}).get(key) != value for key, value in expected.items()):
                raise HTTPException(409, "Search result differs from the current index binding")
        result = {"query": q, "index_sha256": spec["index_sha256"], "results": [{"score": hit.score,
            "concept": lookup[hit.payload["node_id"]], "neighbors": [{"edge": edge,
                "node": lookup[edge["target"] if edge["source"] == hit.payload["node_id"] else edge["source"]]}
                for edge in g["edges"] if hit.payload["node_id"] in (edge["source"], edge["target"])]} for hit in hits]}
        result = preserve_named_results(g, result, k)
    if llm:
        from grounded_answer import grounded_answer, select_evidence
        result.update(grounded_answer(result, select_evidence))
    return result


@app.get("/xr")
def xr():
    return FileResponse("knowledge-xr.html")


@app.get("/claims/conflicts")
def conflicts():
    from knowledge_service.claims import audit_claims
    def read(name):
        return json.loads((ROOT / "data" / name).read_bytes())
    return audit_claims(read("knowledge_claims.json")["claims"], read("page_attributions.json")["reviews"],
                        read("catalog.json"), read("references.json"))
