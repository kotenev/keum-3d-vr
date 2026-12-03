import os, hashlib, json, secrets, urllib.request
from functools import lru_cache
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.responses import FileResponse
from knowledge_graph import build, retrieve, preserve_named_results
from knowledge_platform import review_candidates
from grounded_answer import grounded_answer, select_evidence
from qdrant_client import QdrantClient, models
from sentence_transformers import SentenceTransformer
from neo4j import GraphDatabase

app=FastAPI(title="KEUM Knowledge API")
@app.middleware("http")
async def protect_mutations(request: Request, call_next):
    token=os.getenv("KEUM_API_TOKEN")
    protected=request.method not in ("GET","HEAD","OPTIONS") or request.query_params.get("llm","").lower() in ("true","1","yes","on")
    if token and protected:
        supplied=request.headers.get("Authorization","")
        if not secrets.compare_digest(supplied.encode(),("Bearer "+token).encode()):
            return JSONResponse({"detail":"Unauthorized"},status_code=401)
    return await call_next(request)
@app.get("/ready")
def ready():
    checks={}
    try: checks["graph"]=bool(graph()["nodes"])
    except Exception: checks["graph"]=False
    try: client().get_collections(); checks["qdrant"]=True
    except Exception: checks["qdrant"]=False
    try:
        with GraphDatabase.driver(os.getenv("NEO4J_URI","bolt://localhost:7687"),auth=("neo4j",os.environ["NEO4J_PASSWORD"]),connection_timeout=5) as d: d.verify_connectivity()
        checks["neo4j"]=True
    except Exception: checks["neo4j"]=False
    try:
        base=os.getenv("KEUM_LLM_BASE_URL","http://localhost:11434/v1").rstrip("/")
        with urllib.request.urlopen(base+"/models",timeout=5) as res: checks["llm_api"]=res.status==200
    except Exception: checks["llm_api"]=False
    return JSONResponse({"ready":all(checks.values()),"checks":checks},status_code=200 if all(checks.values()) else 503)

@lru_cache
def graph(): return build()
@lru_cache
def encoder(): return SentenceTransformer(os.getenv("KEUM_EMBEDDING_MODEL","sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"))
def client(): return QdrantClient(url=os.getenv("QDRANT_URL","http://localhost:6333"))
def collection():
    data=json.dumps(graph()["nodes"],sort_keys=True,ensure_ascii=False)+os.getenv("KEUM_EMBEDDING_MODEL","sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
    return "keum_"+hashlib.sha256(data.encode()).hexdigest()[:20]
@app.get("/health")
def health(): return {"status":"ok","scope":"API process only"}
@app.get("/graph")
def get_graph(): return graph()
@app.get("/viewer")
def viewer(): return FileResponse("knowledge-viewer.html")
@app.get("/review")
def review(): return review_candidates(graph())
@app.post("/index")
def index():
    c=client(); name=collection()
    ns=[n for n in graph()["nodes"] if n["kind"]=="concept"]
    v=encoder().encode([n["label"]+" "+n.get("description","") for n in ns],normalize_embeddings=True)
    if not c.collection_exists(name): c.create_collection(name, vectors_config=models.VectorParams(size=len(v[0]),distance=models.Distance.COSINE))
    c.upsert(name,points=[models.PointStruct(id=int(n["id"].split(":")[1]),vector=x.tolist(),payload={"node_id":n["id"]}) for n,x in zip(ns,v)],wait=True)
    return {"collection":name,"indexed":len(ns)}
@app.post("/neo4j/import")
def neo_import():
    g=graph()
    with GraphDatabase.driver(os.getenv("NEO4J_URI","bolt://localhost:7687"),auth=("neo4j",os.environ["NEO4J_PASSWORD"])) as d:
        d.execute_query("CREATE CONSTRAINT keum_id IF NOT EXISTS FOR (n:KEUM) REQUIRE n.id IS UNIQUE")
        d.execute_query("UNWIND $rows AS row MERGE (n:KEUM {id:row.id}) SET n.kind=row.kind,n.label=row.label",rows=g["nodes"])
        d.execute_query("UNWIND $rows AS row MATCH (a:KEUM {id:row.source}),(b:KEUM {id:row.target}) MERGE (a)-[r:KEUM_LINK {kind:row.kind}]->(b) SET r.status=row.status",rows=g["edges"])
    return {"nodes":len(g["nodes"]),"edges":len(g["edges"])}
@app.get("/search")
def search(q:str=Query(min_length=1,max_length=500),semantic:bool=False,llm:bool=False,k:int=Query(8,ge=1,le=20)):
    g=graph()
    if not semantic: result=retrieve(g,q,k)
    else:
        c=client(); name=collection()
        if not c.collection_exists(name): raise HTTPException(409,"Run POST /index first")
        hits=c.query_points(name,query=encoder().encode(q,normalize_embeddings=True).tolist(),limit=k).points
        lookup={n["id"]:n for n in g["nodes"]}
        result={"query":q,"results":[{"score":h.score,"concept":lookup[h.payload["node_id"]],"neighbors":[{"edge":e,"node":lookup[e["target"] if e["source"]==h.payload["node_id"] else e["source"]]} for e in g["edges"] if h.payload["node_id"] in (e["source"],e["target"])]} for h in hits]}
        result=preserve_named_results(g,result,k)
    if llm:
        result.update(grounded_answer(result,select_evidence))
    return result

@app.get("/xr")
def xr(): return FileResponse("knowledge-xr.html")
@app.get("/claims/conflicts")
def conflicts():
    from knowledge_service.claims import audit_claims
    from pathlib import Path
    root=Path(__file__).resolve().parents[1]
    rows=json.loads((root/"data/knowledge_claims.json").read_text(encoding="utf-8"))["claims"]
    evidence=json.loads((root/"data/page_attributions.json").read_text(encoding="utf-8"))["reviews"]
    catalog=json.loads((root/"data/catalog.json").read_text(encoding="utf-8"))
    refs=json.loads((root/"data/references.json").read_text(encoding="utf-8"))
    return audit_claims(rows,evidence,catalog,refs)
